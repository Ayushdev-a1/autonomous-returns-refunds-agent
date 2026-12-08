import unittest
from datetime import date
from decimal import Decimal

from backend.app.returns.policy import (
    Eligibility,
    ItemCondition,
    ReturnCase,
    ReturnPolicy,
    ReturnReason,
    evaluate_return,
)


class ReturnPolicyTests(unittest.TestCase):
    def case(self, **overrides):
        values = {
            "purchased_on": date(2026, 1, 1),
            "requested_on": date(2026, 1, 15),
            "reason": ReturnReason.UNWANTED,
            "condition": ItemCondition.UNOPENED,
            "item_subtotal": Decimal("100.00"),
            "tax": Decimal("8.25"),
            "original_shipping": Decimal("5.00"),
        }
        values.update(overrides)
        return ReturnCase(**values)

    def test_eligible_case_calculates_refund_without_shipping(self):
        decision = evaluate_return(self.case(), ReturnPolicy())
        self.assertEqual(decision.eligibility, Eligibility.APPROVE)
        self.assertEqual(decision.refund_amount, Decimal("108.25"))

    def test_outside_window_rejects_without_refund(self):
        decision = evaluate_return(
            self.case(requested_on=date(2026, 2, 1)), ReturnPolicy(return_window_days=30)
        )
        self.assertEqual(decision.eligibility, Eligibility.REJECT)
        self.assertEqual(decision.refund_amount, Decimal("0.00"))

    def test_high_amount_requires_review(self):
        decision = evaluate_return(
            self.case(item_subtotal=Decimal("600.00")),
            ReturnPolicy(review_amount_threshold=Decimal("500.00")),
        )
        self.assertEqual(decision.eligibility, Eligibility.REVIEW)
        self.assertTrue(decision.requires_human_review)

    def test_shipping_can_be_included_by_policy(self):
        decision = evaluate_return(self.case(), ReturnPolicy(refund_shipping=True))
        self.assertEqual(decision.refund_amount, Decimal("113.25"))

    def test_future_purchase_date_is_invalid(self):
        with self.assertRaises(ValueError):
            self.case(purchased_on=date(2026, 1, 16))


if __name__ == "__main__":
    unittest.main()
