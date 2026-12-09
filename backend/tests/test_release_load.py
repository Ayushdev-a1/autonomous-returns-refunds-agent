"""Bounded authenticated read-path load profile on isolated PostgreSQL."""

from concurrent.futures import ThreadPoolExecutor
from math import ceil
from time import perf_counter

from conftest import login


def test_authenticated_order_read_load(client, qa_tenants):
    headers = login(client, qa_tenants.primary, "customer")

    def fetch_orders(_):
        started = perf_counter()
        response = client.get("/orders?limit=100", headers=headers)
        elapsed_ms = (perf_counter() - started) * 1000
        return response, elapsed_ms

    started = perf_counter()
    with ThreadPoolExecutor(max_workers=8) as workers:
        results = list(workers.map(fetch_orders, range(100)))
    elapsed_s = perf_counter() - started

    responses = [response for response, _ in results]
    latencies = sorted(latency for _, latency in results)
    assert all(response.status_code == 200 for response in responses)
    assert all(
        all(order["order_id"] != "customer-other" for order in response.json())
        for response in responses
    )
    errors = sum(response.status_code >= 400 for response in responses)
    p50_ms = latencies[ceil(0.50 * len(latencies)) - 1]
    p95_ms = latencies[ceil(0.95 * len(latencies)) - 1]
    throughput = len(responses) / elapsed_s
    print(
        "LOAD_PROFILE endpoint=GET /orders requests=100 concurrency=8 "
        f"success={len(responses) - errors} errors={errors} "
        f"error_rate={errors / len(responses):.3f} throughput_req_s={throughput:.2f} "
        f"p50_ms={p50_ms:.2f} p95_ms={p95_ms:.2f}"
    )
