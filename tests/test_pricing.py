from datetime import date, datetime
from decimal import Decimal
import unittest

from travel_planner.browser.validation import OfferFee, OfferQuote, OfferValidation
from travel_planner.pricing import NormalizedPrice, normalize_stay, normalize_ticket
from travel_planner.research_models import ResearchSource


SOURCE = ResearchSource(
    source_id="provider",
    url="https://example.test/offer",
    searched_at=datetime.fromisoformat("2026-12-22T13:00:00+00:00"),
)


def make_validation(
    *,
    amount: Decimal | int | str | None,
    unit: str | None,
    currency: str | None = "EUR",
    fees: tuple[OfferFee, ...] | None = (),
    availability: str = "available",
    checks: dict[str, str] | None = None,
) -> OfferValidation:
    quote = OfferQuote(
        source=SOURCE,
        amount=None if amount is None else Decimal(amount),
        currency=currency,
        unit=unit,
        fees=fees,
        availability=availability,
    )
    resolved = {
        "price": "verified" if amount is not None and currency and unit else "unverified",
        "fees": (
            "verified"
            if fees is not None and all(fee.included or fee.is_priced for fee in fees)
            else "unverified"
        ),
        "availability": "unverified" if availability == "unverified" else "verified",
    }
    if checks:
        resolved.update(checks)
    return OfferValidation(checks=resolved, quote=quote)


class NormalizeTicketTests(unittest.TestCase):
    def test_eurostar_per_adult_round_trip_for_two(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_adult"),
            make_validation(amount="39", unit="per_adult"),
            adults=2,
        )
        self.assertEqual(
            result,
            NormalizedPrice(Decimal("176"), "EUR", "verified", "verified"),
        )

    def test_blablacar_per_party_round_trip_is_not_multiplied(self):
        result = normalize_ticket(
            make_validation(amount="59.98", unit="per_party"),
            make_validation(amount="84.98", unit="per_party"),
            adults=2,
        )
        self.assertEqual(result.amount, Decimal("144.96"))
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.currency, "EUR")

    def test_missing_inbound_has_no_verified_total(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_adult"),
            None,
            adults=2,
        )
        self.assertIsNone(result.amount)
        self.assertEqual(result.status, "unverified")
        self.assertIn("inbound", result.reason)

    def test_zero_price_is_kept_and_missing_price_is_not(self):
        zero = normalize_ticket(
            make_validation(amount=0, unit="per_party"),
            make_validation(amount="10.00", unit="per_party"),
            adults=2,
        )
        missing = normalize_ticket(
            make_validation(amount=None, unit="per_party"),
            make_validation(amount="10.00", unit="per_party"),
            adults=2,
        )
        self.assertEqual(zero.amount, Decimal("10.00"))
        self.assertEqual(zero.status, "verified")
        self.assertIsNone(missing.amount)
        self.assertEqual(missing.status, "unverified")

    def test_currency_mismatch_has_no_verified_total(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_adult", currency="EUR"),
            make_validation(amount="39", unit="per_adult", currency="GBP"),
            adults=2,
        )
        self.assertIsNone(result.amount)
        self.assertEqual(result.status, "unverified")
        self.assertIn("Currency", result.reason)

    def test_sold_out_has_no_verified_total(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_adult", availability="sold_out"),
            make_validation(amount="39", unit="per_adult"),
            adults=2,
        )
        self.assertIsNone(result.amount)
        self.assertEqual(result.status, "unverified")
        self.assertIn("sold out", result.reason)

    def test_verified_price_keeps_amount_when_fees_are_unverified(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_adult", fees=None),
            make_validation(amount="39", unit="per_adult", fees=None),
            adults=2,
        )
        self.assertEqual(result.amount, Decimal("176"))
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.fees_status, "unverified")

    def test_price_mismatch_is_preserved(self):
        result = normalize_ticket(
            make_validation(
                amount="49", unit="per_adult", checks={"price": "mismatch"},
            ),
            make_validation(amount="39", unit="per_adult"),
            adults=2,
        )
        self.assertIsNone(result.amount)
        self.assertEqual(result.status, "mismatch")

    def test_price_check_is_independent_of_other_verified_fields(self):
        result = normalize_ticket(
            make_validation(
                amount="49",
                unit="per_adult",
                fees=None,
                checks={"origin_station": "verified", "price": "verified", "fees": "unverified"},
            ),
            make_validation(amount="39", unit="per_adult", fees=None),
            adults=2,
        )
        self.assertEqual(result.amount, Decimal("176"))
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.fees_status, "unverified")

    def test_unsupported_ticket_unit_has_no_verified_total(self):
        result = normalize_ticket(
            make_validation(amount="49", unit="per_stay"),
            make_validation(amount="39", unit="per_adult"),
            adults=2,
        )
        self.assertIsNone(result.amount)
        self.assertIn("unit", result.reason)

    def test_each_option_is_normalized_independently(self):
        first = normalize_ticket(
            make_validation(amount="49", unit="per_adult"),
            make_validation(amount="39", unit="per_adult"),
            adults=2,
        )
        second = normalize_ticket(
            make_validation(amount="59.98", unit="per_party"),
            make_validation(amount="84.98", unit="per_party"),
            adults=2,
        )
        self.assertEqual(first.amount, Decimal("176"))
        self.assertEqual(second.amount, Decimal("144.96"))


class NormalizeStayTests(unittest.TestCase):
    check_in = date(2027, 1, 15)
    check_out = date(2027, 1, 17)

    def test_accor_whole_stay_keeps_party_total(self):
        result = normalize_stay(
            stay=make_validation(amount="313.57", unit="per_stay"),
            nightly=None,
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertEqual(result.amount, Decimal("313.57"))
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.currency, "EUR")

    def test_two_nights_with_different_prices_are_summed_then_multiplied(self):
        result = normalize_stay(
            stay=None,
            nightly={
                date(2027, 1, 15): make_validation(amount="100.00", unit="per_room_night"),
                date(2027, 1, 16): make_validation(amount="120.50", unit="per_room_night"),
            },
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=2,
        )
        self.assertEqual(result.amount, Decimal("441.00"))
        self.assertEqual(result.status, "verified")

    def test_missing_night_has_no_verified_total(self):
        result = normalize_stay(
            stay=None,
            nightly={
                date(2027, 1, 15): make_validation(amount="100.00", unit="per_room_night"),
            },
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertIsNone(result.amount)
        self.assertEqual(result.status, "unverified")
        self.assertIn("2027-01-16", result.reason)

    def test_zero_nightly_price_is_kept(self):
        result = normalize_stay(
            stay=None,
            nightly={
                date(2027, 1, 15): make_validation(amount=0, unit="per_room_night"),
                date(2027, 1, 16): make_validation(amount="80.00", unit="per_room_night"),
            },
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertEqual(result.amount, Decimal("80.00"))
        self.assertEqual(result.status, "verified")

    def test_sold_out_stay_has_no_verified_total(self):
        result = normalize_stay(
            stay=make_validation(amount="313.57", unit="per_stay", availability="sold_out"),
            nightly=None,
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertIsNone(result.amount)
        self.assertIn("sold out", result.reason)

    def test_unverified_fees_do_not_clear_verified_stay_amount(self):
        result = normalize_stay(
            stay=make_validation(amount="313.57", unit="per_stay", fees=None),
            nightly=None,
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertEqual(result.amount, Decimal("313.57"))
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.fees_status, "unverified")

    def test_included_fees_are_not_added_again(self):
        included = (OfferFee(name="Taxes and fees", included=True),)
        result = normalize_stay(
            stay=make_validation(amount="313.57", unit="per_stay", fees=included),
            nightly=None,
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertEqual(result.amount, Decimal("313.57"))
        self.assertEqual(result.fees_status, "verified")

    def test_both_stay_methods_are_rejected(self):
        result = normalize_stay(
            stay=make_validation(amount="313.57", unit="per_stay"),
            nightly={
                date(2027, 1, 15): make_validation(amount="100.00", unit="per_room_night"),
            },
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertIsNone(result.amount)
        self.assertIn("one method", result.reason)

    def test_duplicate_nights_are_rejected(self):
        class DuplicateNights(dict):
            def __iter__(self):
                yield date(2027, 1, 15)
                yield date(2027, 1, 15)
                yield date(2027, 1, 16)

        nightly = DuplicateNights(
            {
                date(2027, 1, 15): make_validation(amount="100.00", unit="per_room_night"),
                date(2027, 1, 16): make_validation(amount="120.00", unit="per_room_night"),
            }
        )
        result = normalize_stay(
            stay=None,
            nightly=nightly,
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertIsNone(result.amount)
        self.assertIn("Duplicate", result.reason)

    def test_stay_currency_mismatch_across_nights(self):
        result = normalize_stay(
            stay=None,
            nightly={
                date(2027, 1, 15): make_validation(
                    amount="100.00", unit="per_room_night", currency="EUR",
                ),
                date(2027, 1, 16): make_validation(
                    amount="120.00", unit="per_room_night", currency="USD",
                ),
            },
            check_in=self.check_in,
            check_out=self.check_out,
            rooms=1,
        )
        self.assertIsNone(result.amount)
        self.assertIn("Currency", result.reason)


if __name__ == "__main__":
    unittest.main()


class TestSavedOffers(unittest.TestCase):
    def test_saved_round_trip_and_handoff(self):
        from travel_planner.state import TripOffer
        from travel_planner.pricing import normalize_offer

        offer = TripOffer(offer_id="rail", provider="eurostar", status="verified", items=[
            dict(scope=scope, details={"adults": 2},
                 validation=make_validation(amount=price, unit="per_adult", fees=None))
            for scope, price in (("inbound", "39"), ("outbound", "49"))
        ])
        restored = TripOffer.model_validate_json(offer.model_dump_json())
        result = normalize_offer(restored, adults=2)
        self.assertEqual(result.amount, Decimal("176"))
        self.assertEqual(result.fees_status, "unverified")
        self.assertIsNone(normalize_offer(restored, adults=3).amount)
        blocked = offer.model_copy(update={"status": "handoff", "items": offer.items[:1]})
        self.assertIsNone(normalize_offer(blocked, adults=2).amount)

    def test_saved_stay(self):
        from travel_planner.state import TripOffer
        from travel_planner.pricing import normalize_offer

        offer = TripOffer(offer_id="hotel", provider="accor", status="verified", items=[
            dict(scope="stay", details=dict(guests=2, rooms=1, check_in="2027-01-15", check_out="2027-01-17"),
                 validation=make_validation(amount="313.57", unit="per_stay"))
        ])
        self.assertEqual(normalize_offer(offer, adults=2).amount, Decimal("313.57"))
        self.assertIsNone(normalize_offer(offer, adults=2, rooms=2).amount)
