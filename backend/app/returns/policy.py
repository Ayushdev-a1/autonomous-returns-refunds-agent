"""Pure, provider-independent return eligibility and refund calculation rules."""

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum


class ReturnReason(StrEnum):
    UNWANTED = "unwanted"
    DAMAGED = "damaged"
    WRONG_ITEM = "wrong_item"
    OTHER = "other"


class ItemCondition(StrEnum):
    UNOPENED = "unopened"
    OPENED = "opened"
    DAMAGED = "damaged"


class Eligibility(StrEnum):
    APPROVE = "approve"
    REVIEW = "review"
    REJECT = "reject"


@dataclass(frozen=True)
class ReturnPolicy:
    return_window_days: int = 30
    refund_shipping: bool = False
    review_amount_threshold: Decimal = Decimal("500.00")
    review_damaged_claims: bool = True

    def __post_init__(self) -> None:
        if self.return_window_days < 0:
            raise ValueError("return_window_days cannot be negative")
        if self.review_amount_threshold < 0:
            raise ValueError("review_amount_threshold cannot be negative")


@dataclass(frozen=True)
class ReturnCase:
    purchased_on: date
    requested_on: date
    reason: ReturnReason
    condition: ItemCondition
    item_subtotal: Decimal
    tax: Decimal = Decimal("0.00")
    original_shipping: Decimal = Decimal("0.00")

    def __post_init__(self) -> None:
        for field_name in ("item_subtotal", "tax", "original_shipping"):
            value = getattr(self, field_name)
            if value < 0:
                raise ValueError(f"{field_name} cannot be negative")
        if self.requested_on < self.purchased_on:
            raise ValueError("requested_on cannot be before purchased_on")


@dataclass(frozen=True)
class PolicyDecision:
    eligibility: Eligibility
    refund_amount: Decimal
    reason_code: str
    requires_human_review: bool


def evaluate_return(case: ReturnCase, policy: ReturnPolicy) -> PolicyDecision:
    """Evaluate a case without side effects; callers remain responsible for authorization."""
    age_days = (case.requested_on - case.purchased_on).days
    if age_days > policy.return_window_days:
        return PolicyDecision(Eligibility.REJECT, Decimal("0.00"), "outside_return_window", False)
    if policy.review_damaged_claims and case.reason in (
        ReturnReason.DAMAGED,
        ReturnReason.WRONG_ITEM,
    ):
        return PolicyDecision(Eligibility.REVIEW, Decimal("0.00"), "claim_requires_review", True)
    if case.condition is ItemCondition.DAMAGED:
        return PolicyDecision(
            Eligibility.REVIEW, Decimal("0.00"), "condition_requires_review", True
        )

    shipping = case.original_shipping if policy.refund_shipping else Decimal("0.00")
    amount = (case.item_subtotal + case.tax + shipping).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    if amount > policy.review_amount_threshold:
        return PolicyDecision(Eligibility.REVIEW, amount, "amount_requires_review", True)
    return PolicyDecision(Eligibility.APPROVE, amount, "within_policy", False)
