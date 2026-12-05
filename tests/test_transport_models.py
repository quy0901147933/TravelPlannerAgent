import unittest

from pydantic import ValidationError

from travel_planner.transport_models import LocalFareEstimate, LocalFarePurchase, TransportResult


class TransportModelTests(unittest.TestCase):
    def test_local_fare_round_trips_with_tuples(self):
        purchase = LocalFarePurchase("day", "Day pass", 2, 460, ("https://example.com/day",))
        original = TransportResult(
            local_fare=LocalFareEstimate("estimated", 960, 40, (purchase,), assumption="Two rides.")
        )

        restored = TransportResult.model_validate_json(original.model_dump_json())

        self.assertEqual(restored, original)
        self.assertIsInstance(restored.local_fare.purchases, tuple)
        self.assertIsInstance(restored.local_fare.purchases[0].source_urls, tuple)

    def test_old_result_and_zero_total_are_distinct_from_unavailable(self):
        self.assertIsNone(TransportResult.model_validate_json("{}").local_fare)
        for status, total in (("calculated", 0), ("unavailable", None)):
            with self.subTest(status=status):
                result = TransportResult.model_validate({"local_fare": {"status": status, "total_cents": total}})
                self.assertEqual(result.local_fare.status, status)
                self.assertEqual(result.local_fare.total_cents, total)

    def test_rejects_inconsistent_or_negative_total(self):
        for status, total in (("unavailable", 500), ("calculated", None), ("estimated", -1)):
            with self.subTest(status=status, total=total):
                with self.assertRaises(ValueError):
                    LocalFareEstimate(status, total)
                with self.assertRaises(ValidationError):
                    TransportResult.model_validate(
                        {"local_fare": {"status": status, "total_cents": total}}
                    )
