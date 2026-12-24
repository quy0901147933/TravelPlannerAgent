from datetime import date, datetime, time
from decimal import Decimal
import unittest

from travel_planner.browser.validation import (
    OfferFee,
    OfferQuote,
    StayDetails,
    TicketDetails,
    validate_stay,
    validate_ticket,
)
from travel_planner.research_models import ResearchSource


class BrowserValidationTests(unittest.TestCase):
    def setUp(self):
        self.quote = OfferQuote(
            source=ResearchSource(
                source_id="provider",
                url="https://example.test/offer",
                searched_at=datetime.fromisoformat("2026-12-22T13:00:00+00:00"),
            ),
            amount=Decimal("70.00"),
            currency="EUR",
            unit="whole_party",
            fees=(),
            availability="available",
        )
        self.ticket = TicketDetails(
            carrier="Eurostar",
            departure=date(2027, 1, 7),
            origin_station="Bruxelles Midi",
            destination_station="Paris Gare du Nord",
            departure_time=time(10, 30),
            trip_id="9310",
            adults=2,
        )
        self.stay = StayDetails(
            name="Hôtel Exemple",
            address="15 rue des Lilas",
            check_in=date(2027, 1, 7),
            check_out=date(2027, 1, 9),
            guests=2,
            rooms=1,
        )

    def test_ticket_identity_and_quote_are_preserved(self):
        observed = self.ticket.model_copy(update={"origin_station": "  BRUXELLES   MIDI "})
        outcome = validate_ticket(self.ticket, observed, self.quote)
        self.assertEqual(outcome.status, "verified")
        self.assertEqual(outcome.quote, self.quote)

    def test_wrong_date_passengers_direction_or_trip_fails(self):
        cases = {
            "departure": {"departure": date(2027, 1, 8)},
            "adults": {"adults": 1},
            "origin_station": {
                "origin_station": self.ticket.destination_station,
                "destination_station": self.ticket.origin_station,
            },
            "trip": {"trip_id": "9311"},
        }
        for field, update in cases.items():
            with self.subTest(field=field):
                observed = self.ticket.model_copy(update=update)
                outcome = validate_ticket(self.ticket, observed, self.quote)
                self.assertEqual(outcome.checks[field], "mismatch")
                self.assertEqual(outcome.status, "mismatch")

    def test_trip_can_match_using_only_the_time(self):
        observed = self.ticket.model_copy(update={"trip_id": None})
        self.assertEqual(validate_ticket(self.ticket, observed, self.quote).status, "verified")
        observed = observed.model_copy(update={"departure_time": None})
        self.assertEqual(
            validate_ticket(self.ticket, observed, self.quote).checks["trip"], "unverified",
        )

    def test_stay_flags_wrong_occupancy_and_missing_address(self):
        observed = self.stay.model_copy(update={"guests": 3, "rooms": 2, "address": None})
        result = validate_stay(self.stay, observed, self.quote)
        self.assertEqual(result.status, "mismatch")
        self.assertEqual(result.checks["address"], "unverified")
        self.assertEqual(result.checks["guests"], "mismatch")
        self.assertEqual(result.checks["rooms"], "mismatch")

    def test_missing_fee_does_not_invalidate_other_verified_fields(self):
        for fees in (None, (OfferFee(name="city tax", included=False),)):
            with self.subTest(fees=fees):
                quote = self.quote.model_copy(update={"unit": "whole_stay", "fees": fees})
                result = validate_stay(self.stay, self.stay, quote)
                self.assertEqual(result.status, "unverified")
                self.assertEqual(result.checks["fees"], "unverified")
                self.assertEqual(result.checks["price"], "verified")
                self.assertEqual(result.checks["check_out"], "verified")

    def test_free_price_sold_out_and_explicit_fee_are_known_values(self):
        fee = OfferFee(name="city tax", included=False, amount=0, currency="EUR", unit="whole_stay")
        quote = self.quote.model_copy(update={"amount": Decimal(0), "fees": (fee,), "availability": "sold_out"})
        result = validate_stay(self.stay, self.stay, quote)
        self.assertEqual(result.status, "verified")
        self.assertEqual(result.quote.availability, "sold_out")
