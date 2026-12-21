import unittest
from datetime import date, datetime

from travel_planner.agents.local_fares import LocalRide, estimate_local_fares


class LocalFareTests(unittest.TestCase):
    def test_default_estimate_includes_support_only_once_per_person(self):
        result = estimate_local_fares("paris", date(2026, 12, 5), date(2026, 12, 7), 2)

        self.assertEqual(result.status, "estimated")
        self.assertIn("2 lượt", result.assumption)
        self.assertEqual(result.total_cents, 12 * 255 + 400)
        self.assertEqual(result.support_fee_cents, 400)
        self.assertEqual(result.purchases[0].quantity, 12)
        self.assertTrue(result.purchases[0].source_urls)

    def test_actual_rides_charge_metro_but_skip_walking(self):
        day = date(2026, 12, 5)
        rides = [
            LocalRide(datetime(2026, 12, 5, 9), "metro", ("1",)),
            LocalRide(datetime(2026, 12, 5, 10), "walk"),
            LocalRide(datetime(2026, 12, 5, 11), "bus", ("1",)),
        ]
        result = estimate_local_fares("Paris", day, day, 2, rides=rides)

        self.assertEqual(result.status, "calculated")
        self.assertIsNone(result.assumption)
        self.assertEqual(result.total_cents, 2 * (255 + 205 + 200))
        self.assertEqual(estimate_local_fares("Paris", day, day, 2, rides=[]).total_cents, 0)

    def test_paris_pass_respects_sunday_and_monday(self):
        rides = [
            LocalRide(datetime(2026, 12, day, hour), "metro", ("1",))
            for day in (6, 7) for hour in range(8, 22)
        ]
        result = estimate_local_fares("Paris", date(2026, 12, 6), date(2026, 12, 7), 1, rides=rides)

        self.assertEqual(result.total_cents, 2 * 1230 + 200)
        self.assertEqual([(p.fare_id, p.quantity) for p in result.purchases], [("navigo_day", 2)])

    def test_lyon_uses_rolling_pass_and_checks_zones(self):
        day = date(2026, 12, 6)
        rides = [
            LocalRide(datetime(2026, 12, 6, hour), "metro", ("1", "2"))
            for hour in range(8, 16)
        ]
        result = estimate_local_fares("Lyon", day, day, 1, rides=rides)
        self.assertEqual(result.total_cents, 710 + 20)
        self.assertEqual(result.purchases[0].fare_id, "pass_24h")

        outside = LocalRide(datetime(2026, 12, 6, 9), "bus", ("3",))
        result = estimate_local_fares("Lyon", day, day, 1, rides=[outside])
        self.assertEqual(result.status, "unavailable")

    def test_strasbourg_compares_shared_and_individual_tickets(self):
        day = date(2026, 12, 6)
        rides = [
            LocalRide(datetime(2026, 12, 6, hour), "tram", ("eurometropole_de_strasbourg",))
            for hour in (8, 10, 12, 14)
        ]
        trio = estimate_local_fares("Strasbourg", day, day, 3, rides=rides)
        duo = estimate_local_fares("Strasbourg", day, day, 2, rides=rides)

        self.assertEqual(trio.total_cents, 1020 + 20)
        self.assertEqual(trio.purchases[0].fare_id, "trio_24h")
        self.assertEqual(duo.total_cents, 2 * (460 + 20))
        self.assertEqual(duo.purchases[0].fare_id, "solo_24h")

    def test_paris_future_tariff_has_no_total(self):
        result = estimate_local_fares("Paris", date(2027, 1, 2), date(2027, 1, 4), 2)
        self.assertEqual(result.status, "unavailable")
        self.assertIsNone(result.total_cents)
        self.assertIsNotNone(result.assumption)
        self.assertIsNotNone(result.reason)
