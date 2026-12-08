"""Browser-to-database acceptance. Run with ARR_BROWSER_E2E=1 and Playwright."""

import os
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

from backend.app.db import ROOT, tenant_transaction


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
        timeout = time.monotonic() + 45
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
def portal(test_database_url, tmp_path):
    api_port = loopback_port()
    web_port = loopback_port()
    api = f"http://127.0.0.1:{api_port}"
    web = f"http://127.0.0.1:{web_port}"
    api_env = {
        **os.environ,
        **dict.fromkeys(DATABASE_SETTINGS, test_database_url),
        "LLM_PROVIDER": "",
        "LLM_API_KEY": "",
        "LLM_BASE_URL": "",
        "LLM_MODEL": "",
    }
    web_env = {
        name: value
        for name, value in os.environ.items()
        if name in {"PATH", "HOME", "TMPDIR", "USER", "SHELL"}
    }
    web_env.update(ARR_API_ORIGIN=api, NEXT_TELEMETRY_DISABLED="1")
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
        "dev",
        "--",
        "--hostname",
        "127.0.0.1",
        "--port",
        str(web_port),
    ]
    with (
        service(api_command, ROOT, api_env, f"{api}/health", tmp_path / "uvicorn.log"),
        service(web_command, ROOT / "frontend", web_env, web, tmp_path / "next.log"),
    ):
        yield web


@pytest.mark.skipif(os.getenv("ARR_BROWSER_E2E") != "1", reason="Browser tests are opt-in")
def test_customer_approver_finance_browser_workflow(portal, isolated_tenant, test_database_url):
    from playwright.sync_api import expect, sync_playwright

    tenant = isolated_tenant

    def sign_in(page, username):
        page.goto(portal)
        page.get_by_label("Workspace", exact=True).fill(tenant)
        page.get_by_label("Username").fill(username)
        page.get_by_label("Password").fill(QA_PASSWORD)
        page.get_by_role("button", name="Sign in", exact=True).click()
        expect(page.get_by_role("button", name="Sign out")).to_be_visible()

    def open_return(page, return_id):
        page.get_by_role("button", name="Returns", exact=True).click()
        page.get_by_test_id(f"return-{return_id}").click()
        return page.get_by_test_id("return-detail")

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
            customer.get_by_label("Message").fill("What is the return policy?")
            customer.get_by_role("button", name="Send message").click()
            expect(customer.get_by_text("30 days of purchase", exact=False)).to_be_visible()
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
