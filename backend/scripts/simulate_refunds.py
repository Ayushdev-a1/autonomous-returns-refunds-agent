"""Settle due simulated refunds for a single tenant."""

import argparse
from collections import Counter

import psycopg
from sqlalchemy.exc import OperationalError

from backend.app.refund_worker import process_one
from backend.scripts.olist import parse_tenant


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", required=True, type=parse_tenant)
    parser.add_argument("--limit", type=int, default=25)
    args = parser.parse_args()
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be between 1 and 100")
    counts = Counter()
    try:
        for _ in range(args.limit):
            outcome = process_one(args.tenant)
            if outcome == "idle":
                break
            counts[outcome] += 1
    except (psycopg.Error, OperationalError, ValueError):
        parser.exit(1, "Simulated refund processing failed. Check the worker database role.\n")
    print(f"Succeeded: {counts['succeeded']}. Failed: {counts['failed']}.")


if __name__ == "__main__":
    main()
