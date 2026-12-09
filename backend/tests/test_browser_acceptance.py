"""Browser-to-database acceptance. Run with ARR_BROWSER_E2E=1 and Playwright."""

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from decimal import Decimal

import httpx
import pytest
from conftest import DATABASE_SETTINGS, QA_PASSWORD
from dotenv import dotenv_values

from backend.app.db import ROOT, tenant_transaction

LIVE_MODEL_SETTINGS = (
    "LLM_PROVIDER",
    "LLM_BASE_URL",
    "LLM_API_KEY",
    "LLM_MODEL",
    "LLM_AGENT_MODEL",
)
ACCEPTANCE_MODEL_ENV = {f"ARR_ACCEPTANCE_{name}" for name in LIVE_MODEL_SETTINGS}


def loopback_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@contextmanager
def service(command, cwd, env, health_url, log_path):
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            command,
            cwd=cwd,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    try:
        timeout = time.monotonic() + 90
        while process.poll() is None and time.monotonic() < timeout:
            try:
                if httpx.get(health_url, timeout=2).status_code == 200:
                    break
            except httpx.RequestError:
                pass
            time.sleep(0.25)
        else:
            pytest.fail(f"Service did not start. Read {log_path}")
        yield
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait()


@pytest.fixture
def portal(test_database_url, tmp_path, request):
    api_port = loopback_port()
    web_port = loopback_port()
    api = f"http://127.0.0.1:{api_port}"
    web = f"http://127.0.0.1:{web_port}"
    api_env = {
        **{
            name: value
            for name, value in os.environ.items()
            if name not in ACCEPTANCE_MODEL_ENV
        },
        **dict.fromkeys(DATABASE_SETTINGS, test_database_url),
        **dict.fromkeys(LIVE_MODEL_SETTINGS, ""),
        "NEON_AI_GATEWAY_MODEL": "",
    }
    mode = request.param
    if mode == "live_model":
        local = dotenv_values(ROOT / ".env")
        llm_settings = {
            name: os.environ.get(f"ARR_ACCEPTANCE_{name}")
            or local.get(name)
            or ""
            for name in LIVE_MODEL_SETTINGS
        }
        if llm_settings["LLM_PROVIDER"].casefold() != "freellmapi" or not all(
            llm_settings.values()
        ):
            pytest.fail(
                "Actual model acceptance requires the approved FreeLLMAPI gateway configuration "
                "in the private .env file.",
                pytrace=False,
            )
        if llm_settings["LLM_AGENT_MODEL"] != "auto:arr-planning-free":
            pytest.fail("Live acceptance requires the approved free-only planner chain.", pytrace=False)
        api_env.update(llm_settings)
    elif mode == "agent_fallback":
        # Keep the agent route enabled, but refuse the loopback request before it can
        # reach any external provider. This exercises the explicitly visible local fallback.
        api_env.update(
            LLM_PROVIDER="freellmapi",
            LLM_BASE_URL="http://127.0.0.1:1/v1",
            LLM_API_KEY="local-fallback-test-only",
            LLM_MODEL="auto:default",
            LLM_AGENT_MODEL="auto:arr-planning-free",
        )
    web_env = {
        name: value
        for name, value in os.environ.items()
        if name in {"PATH", "HOME", "TMPDIR", "USER", "SHELL"}
    }
    web_env.update(ARR_API_ORIGIN=api, NEXT_TELEMETRY_DISABLED="1")
    # Stage a private copy so Next builds for this isolated API origin without
    # sharing .next with a developer's running server or cloud-backed build cache.
    frontend_root = ROOT / "frontend"
    web_root = tmp_path / "frontend"
    shutil.copytree(
        frontend_root,
        web_root,
        ignore=shutil.ignore_patterns(
            "node_modules", ".next", ".git", ".env", ".env.*", "tsconfig.tsbuildinfo",
            "README.md", "AGENTS.md"
        ),
    )
    shutil.copytree(
        frontend_root / "node_modules",
        web_root / "node_modules",
        symlinks=True,
    )
    subprocess.run(
        ["npm", "run", "build"],
        cwd=web_root,
        env=web_env,
        check=True,
        timeout=180,
    )
    api_command = [
        sys.executable,
        "-m",
        "uvicorn",
        "backend.app.main:app",
        "--host",
        "127.0.0.1",
        "--port",
        str(api_port),
    ]
    web_command = [
        "npm",
        "run",
        "start",
        "--",
        "--hostname",
        "127.0.0.1",
        "--port",
        str(web_port),
    ]
    with (
        service(api_command, ROOT, api_env, f"{api}/health", tmp_path / "uvicorn.log"),
        service(web_command, web_root, web_env, web, tmp_path / "next.log"),
    ):
        yield web, request.param


@pytest.mark.skipif(os.getenv("ARR_BROWSER_E2E") != "1", reason="Browser tests are opt-in")
@pytest.mark.parametrize(
    "portal",
    [
        pytest.param("deterministic", id="deterministic"),
        pytest.param("agent_fallback", id="agent-deterministic-fallback"),
        pytest.param(
            "live_model",
            id="live-freellmapi",
            marks=pytest.mark.skipif(
                os.getenv("ARR_LIVE_MODEL_E2E") != "1",
                reason="FreeLLMAPI inference is opt-in",
            ),
        ),
    ],
    indirect=True,
)
def test_customer_approver_finance_browser_workflow(portal, isolated_tenant, test_database_url):
    from playwright.sync_api import expect, sync_playwright

    web, mode = portal
    agent_mode = mode in ("agent_fallback", "live_model")
    live_model = mode == "live_model"
    tenant = isolated_tenant

    def sign_in(page, username):
        page.goto(web)
        page.get_by_label("Workspace", exact=True).fill(tenant)
        page.get_by_label("Username").fill(username)
        page.get_by_label("Password").fill(QA_PASSWORD)
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.get_by_role("button", name="Sign out")).to_be_visible()

    def open_return(page, return_id):
        page.get_by_role("button", name="Returns", exact=True).click()
        page.get_by_test_id(f"return-{return_id}").click()
        return page.get_by_test_id("return-detail")

    def ask_assistant(page, message):
        page.get_by_label("Message").fill(message)
        endpoint = "/api/agent/tasks" if agent_mode else "/api/assistant"
        with page.expect_response(f"{web}{endpoint}", timeout=70_000) as pending:
            page.get_by_role("button", name="Send message").click()
        result = pending.value
        assert result.ok
        if agent_mode:
            task = result.json()
            assert task["status"] in {
                "completed", "awaiting_customer_confirmation", "awaiting_clarification"
            }
            return task
        return result.json()

    with sync_playwright() as playwright:
        channel = os.getenv("ARR_BROWSER_CHANNEL", "chrome")
        browser = playwright.chromium.launch(channel=channel or None)
        try:
            customer = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True)
            supervisor = browser.new_page()
            finance = browser.new_page()
            sign_in(customer, "customer")
            expect(customer.get_by_role("heading", name="Your orders")).to_be_visible()
            customer.get_by_test_id("order-customer-owned").click()
            expect(customer.get_by_test_id("order-customer-other")).to_have_count(0)
            customer.get_by_role("button", name="Support", exact=True).click()
            policy = ask_assistant(customer, "What is the return policy?")
            if agent_mode:
                assert policy["result"]["kind"] == "policy"
                assert [event["tool_name"] for event in policy["trace"]] == ["retrieve_policy"]
                expected_source = "live_llm" if live_model else "deterministic_fallback"
                assert policy["planner_metrics"]["execution_source"] == expected_source
                if not live_model:
                    expect(customer.get_by_test_id("planner-fallback")).to_be_visible()
            else:
                assert policy["classification_source"] == "deterministic"
            expect(customer.get_by_text("30 days of purchase", exact=False)).to_be_visible()
            if agent_mode:
                lookup = ask_assistant(customer, "Where is my package?")
                assert lookup["result"]["kind"] == "order"
                assert [event["tool_name"] for event in lookup["trace"]] == ["lookup_order"]
                assert lookup["planner_metrics"]["execution_source"] == expected_source
                expect(customer.get_by_test_id("agent-tool-lookup_order")).to_be_visible()
                assert lookup["result"]["order"] == {
                    "order_id": "customer-owned",
                    "status": "delivered",
                    "items": [
                        {"line_no": 1, "category": "qa-category"},
                        {"line_no": 2, "category": "qa-category"},
                    ],
                }
                expect(customer.get_by_text("Order status is delivered.")).to_be_visible()
                draft = ask_assistant(customer, "Can I send item 1 back? The item arrived damaged.")
                assert draft["result"]["kind"] == "draft"
                assert draft["planner_metrics"]["execution_source"] == expected_source
                assert [event["tool_name"] for event in draft["trace"]] == [
                    "lookup_order", "retrieve_policy", "evaluate_eligibility", "draft_return"
                ]
                expect(customer.get_by_test_id("agent-tool-draft_return")).to_be_visible()
                assert draft["result"]["draft"] == {
                    "order_id": "customer-owned",
                    "line_no": 1,
                    "reason": "damaged",
                    "condition": "damaged",
                }
                with tenant_transaction(tenant) as conn:
                    assert (
                        conn.execute(
                            "SELECT count(*) AS count FROM arr.returns WHERE tenant_id=%s",
                            (tenant,),
                        ).fetchone()["count"]
                        == 0
                    )
                customer.get_by_role("button", name="Review return draft").click()
                expect(customer.get_by_label("Reason")).to_have_value("damaged")
                expect(customer.get_by_label("Condition")).to_have_value("damaged")
            else:
                customer.get_by_role("button", name="Orders", exact=True).click()
                customer.get_by_test_id("request-line-1").click()
                customer.get_by_label("Reason").select_option("damaged")
                customer.get_by_label("Condition").select_option("damaged")
            customer.get_by_role("button", name="Submit return").click()
            customer_case = customer.get_by_test_id("return-detail")
            expect(customer_case.get_by_text("In review", exact=True)).to_be_visible()
            expect(customer.get_by_role("button", name="Approve return")).to_have_count(0)

            with tenant_transaction(tenant) as conn:
                created = conn.execute(
                    """SELECT id, requested_by, status FROM arr.returns
                       WHERE tenant_id=%s AND order_id='customer-owned'""",
                    (tenant,),
                ).fetchone()
            assert created["requested_by"] == "customer"
            assert created["status"] == "in_review"
            return_id = created["id"]

            sign_in(supervisor, "approver")
            supervisor_case = open_return(supervisor, return_id)
            expect(supervisor.get_by_role("heading", name="Approval dashboard")).to_be_visible()
            supervisor_case.get_by_label("Review note").fill("Verified damaged item in QA")
            supervisor_case.get_by_role("button", name="Approve return").click()
            expect(supervisor_case.get_by_test_id("audit-event-return.reviewed")).to_be_visible()
            expect(supervisor_case.get_by_text("Approved", exact=True)).to_be_visible()

            sign_in(finance, "finance")
            finance_case = open_return(finance, return_id)
            finance_case.get_by_role("button", name="Queue refund").click()
            expect(finance_case.get_by_test_id("refund-status")).to_have_text("Queued")
            expect(finance_case.get_by_test_id("audit-event-refund.requested")).to_be_visible()
            outcome = subprocess.run(
                [sys.executable, "-m", "backend.scripts.simulate_refunds", "--tenant", tenant],
                cwd=ROOT,
                env={
                    **os.environ,
                    **dict.fromkeys(DATABASE_SETTINGS, test_database_url),
                },
                text=True,
                capture_output=True,
                timeout=10,
                check=True,
            )
            assert "Succeeded: 1. Failed: 0." in outcome.stdout
            finance_case.get_by_role("button", name="Refresh status").click()
            expect(finance_case.get_by_test_id("refund-status")).to_have_text("Succeeded")
            expect(finance_case.get_by_test_id("audit-event-refund.succeeded")).to_be_visible()
            customer_case.get_by_role("button", name="Refresh status").click()
            expect(customer_case.get_by_test_id("refund-status")).to_have_text("Succeeded")
            expect(customer_case.get_by_role("heading", name="Audit history")).to_have_count(0)
        finally:
            browser.close()

    with tenant_transaction(tenant, runtime=False) as conn:
        settlement = conn.execute(
            """
            SELECT f.status, f.amount, s.amount AS settled, s.currency
            FROM arr.refund_transactions f JOIN arr.simulated_refund_receipts s
              ON (f.tenant_id, f.id)=(s.tenant_id, s.refund_id)
            WHERE f.tenant_id=%s AND f.return_id=%s
        """,
            (tenant, return_id),
        ).fetchall()
    assert settlement == [
        {
            "status": "succeeded",
            "amount": Decimal("100.00"),
            "settled": Decimal("100.00"),
            "currency": "BRL",
        }
    ]
