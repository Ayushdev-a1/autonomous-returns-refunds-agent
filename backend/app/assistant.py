"""Read-only support assistant with a bounded model classifier."""

import json
import re
from time import monotonic
from typing import Literal, Protocol

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from backend.app import commerce
from backend.app.auth import Session
from backend.app.db import Settings, settings
from backend.app.returns.policy import ItemCondition, ReturnPolicy, ReturnReason
from backend.app.workflows import WorkflowError

Intent = Literal["order", "return", "policy", "escalate"]
ORDER_ID_PATTERN = r"^[A-Za-z0-9_-]{1,128}$"
ORDER_REFERENCE = re.compile(
    r"\border(?:\s+id)?(?:\s*[:#]\s*|\s+)"
    r"([a-z0-9_-]*[0-9][a-z0-9_-]*)(?![a-z0-9_-])",
    re.IGNORECASE | re.ASCII,
)
LINE_REFERENCE = re.compile(r"\b(?:line|item)s?\s*[:#]?\s*([0-9]{1,9})\b", re.IGNORECASE)
LINE_LIST = re.compile(r"\s*(?:[,./–-]|\band\b|\bor\b)\s*[0-9]")
EMAIL_REFERENCE = re.compile(r"\S+@\S+")
NEGATED_REASON = re.compile(
    r"\b(?:not|never|isn't|wasn't|aren't|weren't|no)\s+(?:(?:the|at all)\s+)?"
    r"(?:damaged|broken|defective|faulty|damage|unwanted|"
    r"(?:wrong|incorrect)\s+(?:item|product|order))\b"
)
# Sending only support vocabulary keeps order IDs, names and arbitrary user text local.
MODEL_VOCABULARY = frozenset(
    [
        "a",
        "about",
        "an",
        "arrive",
        "arrived",
        "bought",
        "can",
        "cancel",
        "condition",
        "damaged",
        "defective",
        "delivery",
        "did",
        "explain",
        "get",
        "help",
        "how",
        "i",
        "incorrect",
        "is",
        "item",
        "late",
        "money",
        "my",
        "need",
        "never",
        "opened",
        "order",
        "package",
        "payment",
        "policy",
        "received",
        "reimbursement",
        "return",
        "returning",
        "refund",
        "refunding",
        "replacement",
        "request",
        "rules",
        "send",
        "shipping",
        "status",
        "still",
        "the",
        "this",
        "too",
        "track",
        "undamaged",
        "unopened",
        "unwanted",
        "was",
        "when",
        "where",
        "window",
        "would",
        "wrong",
        "you",
        "broken",
        "faulty",
        "box",
        "back",
        "delivered",
        "work",
        "eligible",
        "eligibility",
        "days",
        "exchange",
        "artigo",
        "atrasado",
        "condição",
        "danificado",
        "devolução",
        "dinheiro",
        "entrega",
        "estorno",
        "garantia",
        "pedido",
        "prazo",
        "produto",
        "quero",
        "recebido",
        "reembolso",
        "rastrear",
        "solicitação",
        "troca",
    ]
)


class AssistantInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=800, pattern=r"\S")
    order_id: str | None = Field(default=None, pattern=ORDER_ID_PATTERN)


class Classification(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Intent


class Classifier(Protocol):
    def classify(self, message: str) -> Intent: ...


class OpenAICompatibleClassifier:
    def __init__(self, config: Settings):
        self.config = config

    def classify(self, message: str) -> Intent:
        config = self.config
        base = httpx.URL(config.llm_base_url)
        local = base.host in ("localhost", "127.0.0.1", "::1")
        if base.scheme != "https" and not (local and base.scheme == "http"):
            raise ValueError("Invalid model gateway URL")
        if not base.host or base.username or base.password or base.query or base.fragment:
            raise ValueError("Invalid model gateway URL")
        timeout = min(config.llm_timeout, 5)
        deadline = monotonic() + timeout
        with (
            httpx.Client(timeout=timeout, trust_env=False) as client,
            client.stream(
                "POST",
                f"{str(base).rstrip('/')}/chat/completions",
                headers={
                    "Authorization": f"Bearer {config.llm_api_key}",
                    "Accept-Encoding": "identity",
                },
                json={
                    "model": config.llm_model,
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                'Classify support words. Respond only with JSON {"intent":"order"}, '
                                '"return", "policy", or "escalate". No tools or other fields.'
                            ),
                        },
                        {"role": "user", "content": message},
                    ],
                    "max_tokens": 64,
                },
            ) as reply,
        ):
            reply.raise_for_status()
            payload = bytearray()
            for chunk in reply.iter_raw():
                if monotonic() > deadline or len(payload) + len(chunk) > 16_384:
                    raise ValueError("Model response exceeded the time or size limit")
                payload.extend(chunk)
        content = json.loads(payload)["choices"][0]["message"]["content"]
        return Classification.model_validate_json(content).intent


def classifier() -> Classifier | None:
    config = settings()
    if config.llm_provider.casefold() == "freellmapi" and all(
        (config.llm_base_url, config.llm_model, config.llm_api_key)
    ):
        return OpenAICompatibleClassifier(config)
    return None


def extract_intent(words: set[str]) -> Intent:
    if words & {"policy", "rules", "window", "eligible", "eligibility", "prazo"}:
        return "policy"
    if words & {"return", "refund", "devolução", "reembolso", "estorno"}:
        return "return"
    if words & {"order", "status", "track", "delivery", "pedido", "rastrear"}:
        return "order"
    return "escalate"


def claims_from_message(text: str) -> tuple[ReturnReason | None, ItemCondition | None]:
    text = NEGATED_REASON.sub(" ", text)
    reasons = {
        reason
        for reason, pattern in (
            (ReturnReason.WRONG_ITEM, r"\b(wrong|incorrect)\s+(item|product|order)\b"),
            (ReturnReason.DAMAGED, r"\b(damaged|broken|defective|faulty)\b"),
            (ReturnReason.UNWANTED, r"\b(unwanted|changed my mind)\b"),
            (ReturnReason.OTHER, r"\bother reason\b"),
        )
        if re.search(pattern, text)
    }
    reason = next(iter(reasons)) if len(reasons) == 1 else None

    unopened = re.compile(r"\b(unopened|never opened|not opened|still sealed)\b")
    is_unopened = bool(unopened.search(text))
    is_opened = bool(re.search(r"\b(opened|used)\b", unopened.sub(" ", text)))
    condition = None
    if is_unopened and not is_opened:
        condition = ItemCondition.UNOPENED
    elif is_opened and not is_unopened:
        condition = ItemCondition.OPENED
    elif not is_opened and not is_unopened and re.search(r"\b(damaged|broken)\b", text):
        condition = ItemCondition.DAMAGED
    return reason, condition


def assist(session: Session, body: AssistantInput):
    message_without_email = EMAIL_REFERENCE.sub(" ", body.message)
    referenced_orders = {
        match.group(1) for match in ORDER_REFERENCE.finditer(message_without_email)
    }
    if body.order_id:
        referenced_orders.add(body.order_id)
    text = message_without_email.casefold()
    for order_id in referenced_orders:
        text = re.sub(rf"(?<![\w-]){re.escape(order_id.casefold())}(?![\w-])", " ", text)
    intent_text = re.sub(r"\S*\d\S*", " ", text)
    words = re.findall(r"[^\W\d_]+", intent_text)
    intent = extract_intent(set(words))
    model = classifier()
    vocabulary = " ".join(word for word in words if word in MODEL_VOCABULARY)
    # A model can classify unfamiliar phrasing; explicit intent and extracted facts stay local.
    if intent == "escalate" and model and vocabulary:
        try:
            candidate = model.classify(vocabulary)
            intent = Classification(intent=candidate).intent
        except (
            httpx.HTTPError,
            httpx.InvalidURL,
            ValidationError,
            KeyError,
            IndexError,
            TypeError,
            ValueError,
        ):
            pass

    if intent == "policy":
        days = ReturnPolicy().return_window_days
        return {
            "intent": "policy",
            "message": (
                f"Returns on delivered orders must be requested within {days} days of purchase. "
                "Damaged or incorrect items and high-value claims may require review. "
                "The refundable item amount excludes freight under the default policy."
            ),
        }
    if intent == "escalate":
        return {"intent": intent, "message": "Please describe your order or return question."}

    if not referenced_orders:
        return {"intent": "escalate", "message": "Select an order or provide its order ID."}
    if len(referenced_orders) > 1:
        return {"intent": "escalate", "message": "Specify one order to continue."}
    order_id = next(iter(referenced_orders))
    if not re.fullmatch(ORDER_ID_PATTERN, order_id):
        return {"intent": "escalate", "message": "Please provide a valid order ID."}
    try:
        order = commerce.order_detail(session, order_id)
    except WorkflowError:
        return {"intent": "escalate", "message": "That order is unavailable to your account."}
    public_order = {
        "order_id": order["order_id"],
        "status": order["status"],
        "items": [
            {"line_no": line["line_no"], "category": line["category"]} for line in order["items"]
        ],
    }
    if intent == "order":
        return {
            "intent": intent,
            "message": f"Order status is {order['status']}.",
            "order": public_order,
        }
    if session.principal.role not in ("agent", "customer"):
        return {"intent": "escalate", "message": "A customer or agent can prepare a return."}

    known_lines = {line["line_no"] for line in order["items"]}
    line_matches = list(LINE_REFERENCE.finditer(text))
    requested_lines = {int(match.group(1)) for match in line_matches}
    if not requested_lines and len(known_lines) == 1:
        requested_lines = known_lines
    has_line_list = any(LINE_LIST.match(text, match.end()) for match in line_matches)
    line_no = (
        next(iter(requested_lines)) if len(requested_lines) == 1 and not has_line_list else None
    )
    reason, condition = claims_from_message(text)
    if line_no not in known_lines or reason is None or condition is None:
        return {
            "intent": "escalate",
            "message": "Specify the order line, reason, and item condition to prepare a return.",
            "order": public_order,
        }
    return {
        "intent": "return",
        "message": "Review this draft and submit it for eligibility evaluation.",
        "order": public_order,
        "draft": {
            "order_id": order_id,
            "line_no": line_no,
            "reason": reason,
            "condition": condition,
        },
    }
