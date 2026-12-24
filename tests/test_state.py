import json
import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from pydantic import ValidationError

from travel_planner.models import TravelPreferences
from travel_planner.research_models import (
    AttractionCandidate,
    DiningCandidate,
    PriceInfo,
    ResearchResult,
    ResearchSource,
    StayCandidate,
)
from travel_planner.state import StateUpdate, TripState, apply_update
from travel_planner.transport_models import (
    GTFSSource,
    LocalFareEstimate,
    LocalFarePurchase,
    ScheduledTrip,
    TransportCandidate,
    TransportDuration,
    TransportResult,
    UnverifiedTransportPrice,
)


def make_preferences(*, days_from_today: int = 30) -> TravelPreferences:
    return TravelPreferences(
        duration_days=3,
        origin_city="Brussels",
        destination_city="Paris",
        departure_day=date.today() + timedelta(days=days_from_today),
        num_adults=2,
        additional_preferences="Museums and quiet cafes",
        total_budget_eur=800,
    )


def make_research_source(
    source_id: str = "src-1",
    url: str = "https://example.com/offer",
) -> ResearchSource:
    return ResearchSource(
        source_id=source_id,
        url=url,
        searched_at=datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc),
    )


def make_gtfs_source() -> GTFSSource:
    return GTFSSource(
        url="https://example.com/gtfs/eurostar.zip",
        downloaded_at=datetime(2026, 12, 6, 8, 30, tzinfo=timezone.utc),
        sha256="a" * 64,
    )


def round_trip(state: TripState) -> TripState:
    return TripState.model_validate_json(state.model_dump_json())


class TripStateTests(unittest.TestCase):
    def test_new_trip_state_defaults_and_json_round_trip(self):
        prefs = make_preferences()
        state = TripState(preferences=prefs)
        other = TripState(preferences=prefs)

        self.assertIsNone(state.research)
        self.assertIsNone(state.transport)
        self.assertEqual(state.searches_used, 0)
        self.assertEqual(state.errors, {})
        self.assertIsNot(state.errors, other.errors)

        raw = state.model_dump_json()
        self.assertEqual(TripState.model_validate_json(raw), state)
        self.assertEqual(TripState.from_saved_json(raw), state)

    def test_transport_without_local_fare_is_distinct_from_not_run(self):
        state = TripState(preferences=make_preferences(), transport=TransportResult())

        restored = round_trip(state)

        self.assertEqual(restored, state)
        self.assertIsNotNone(restored.transport)
        self.assertIsNone(restored.transport.local_fare)

    def test_local_fare_unavailable_round_trip_preserves_reason(self):
        reason = "No tariff configured for 2027 dates."
        state = TripState(
            preferences=make_preferences(),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="unavailable",
                    total_cents=None,
                    reason=reason,
                )
            ),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        self.assertEqual(restored.transport.local_fare.status, "unavailable")
        self.assertIsNone(restored.transport.local_fare.total_cents)
        self.assertEqual(restored.transport.local_fare.reason, reason)

    def test_local_fare_estimated_round_trip_preserves_tuples_and_assumption(self):
        purchase = LocalFarePurchase(
            fare_id="paris-t-ticket",
            name="Metro-Train-RER Ticket",
            quantity=12,
            unit_price_cents=255,
            source_urls=("https://www.iledefrance-mobilites.fr/tarifs",),
        )
        assumption = "Assumes 2 rides per adult per day."
        state = TripState(
            preferences=make_preferences(),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="estimated",
                    total_cents=3460,
                    support_fee_cents=400,
                    purchases=(purchase,),
                    assumption=assumption,
                    currency="EUR",
                )
            ),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        fare = restored.transport.local_fare
        self.assertEqual(fare.status, "estimated")
        self.assertEqual(fare.total_cents, 3460)
        self.assertEqual(fare.support_fee_cents, 400)
        self.assertEqual(fare.assumption, assumption)
        self.assertIsInstance(fare.purchases, tuple)
        self.assertIsInstance(fare.purchases[0].source_urls, tuple)

    def test_local_fare_calculated_zero_is_distinct_from_unavailable(self):
        state = TripState(
            preferences=make_preferences(),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="calculated",
                    total_cents=0,
                    support_fee_cents=0,
                    purchases=(),
                )
            ),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        fare = restored.transport.local_fare
        self.assertEqual(fare.status, "calculated")
        self.assertIsNotNone(fare.total_cents)
        self.assertEqual(fare.total_cents, 0)
        self.assertIsInstance(fare.purchases, tuple)

    def test_intercity_unverified_trip_and_reference_prices_round_trip(self):
        prefs = make_preferences()
        gtfs_source = make_gtfs_source()
        web_source = make_research_source("ref-1", "https://example.com/bus-prices")

        outbound_trip = ScheduledTrip(
            operator="Eurostar",
            trip_id="ES-9310",
            trip_number="9310",
            service_date=prefs.departure_day,
            boarding_stop_id="BEBMI",
            boarding_stop_name="Brussels-Midi",
            alighting_stop_id="FRPNO",
            alighting_stop_name="Paris-Nord",
            departure_at=datetime(2027, 1, 2, 8, 13, tzinfo=timezone.utc),
            arrival_at=datetime(2027, 1, 2, 9, 35, tzinfo=timezone.utc),
        )
        inbound_trip = ScheduledTrip(
            operator="Eurostar",
            trip_id="ES-9345",
            trip_number="9345",
            service_date=prefs.return_date,
            boarding_stop_id="FRPNO",
            boarding_stop_name="Paris-Nord",
            alighting_stop_id="BEBMI",
            alighting_stop_name="Brussels-Midi",
            departure_at=datetime(2027, 1, 4, 17, 25, tzinfo=timezone.utc),
            arrival_at=datetime(2027, 1, 4, 18, 47, tzinfo=timezone.utc),
        )

        outbound_candidate = TransportCandidate(
            mode="train",
            origin="Brussels",
            destination="Paris",
            source=gtfs_source,
            duration=TransportDuration(status="scheduled", minutes=82),
            schedule=outbound_trip,
        )
        inbound_candidate = TransportCandidate(
            mode="train",
            origin="Paris",
            destination="Brussels",
            source=gtfs_source,
            duration=TransportDuration(status="scheduled", minutes=82),
            schedule=inbound_trip,
        )
        ref_price = PriceInfo(
            status="from_price",
            source=web_source,
            amount=Decimal("8.99"),
            currency="EUR",
            unit="per_person",
            evidence_quote="Brussels to Paris from €8.99",
        )

        state = TripState(
            preferences=prefs,
            transport=TransportResult(
                outbound=[outbound_candidate],
                inbound=[inbound_candidate],
                reference_prices={"outbound": [ref_price]},
                missing_reasons={"local": "Legacy candidate list unused."},
                search_errors={"inbound": "No verified fare quote returned."},
                price_notice="Reference route prices are indicative only.",
                gtfs_errors={"flx": "Feed expired."},
            ),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        self.assertIsInstance(restored.transport.outbound[0].price, UnverifiedTransportPrice)
        self.assertEqual(restored.transport.outbound[0].price.status, "unverified")
        self.assertIsInstance(restored.transport.inbound[0].price, UnverifiedTransportPrice)
        restored_ref = restored.transport.reference_prices["outbound"][0]
        self.assertIsInstance(restored_ref.amount, Decimal)
        self.assertEqual(restored_ref.amount, Decimal("8.99"))
        self.assertEqual(restored_ref.currency, "EUR")
        self.assertEqual(restored_ref.unit, "per_person")
        self.assertEqual(restored_ref.status, "from_price")
        self.assertEqual(restored_ref.evidence_quote, "Brussels to Paris from €8.99")

    def test_research_result_with_unverified_and_missing_data_round_trip(self):
        source = make_research_source("stay-1", "https://example.com/hotel")
        research = ResearchResult(
            stays=[
                StayCandidate(
                    name="Hotel Lumiere",
                    source=source,
                    area="Le Marais",
                    prices=[PriceInfo(status="unverified", source=source)],
                )
            ],
            attractions=[
                AttractionCandidate(
                    name="Louvre Museum",
                    source=source,
                    area="1st arrondissement",
                    opening_hours="09:00-18:00",
                )
            ],
            dining=[
                DiningCandidate(
                    name="Cafe de Flore",
                    source=source,
                    area="Saint-Germain",
                    cuisine="French",
                )
            ],
            missing_reasons={"dining": "No verified dining options found."},
            rejected_candidates=["Unverifiable bistro"],
        )
        state = TripState(preferences=make_preferences(), research=research)

        restored = round_trip(state)

        self.assertEqual(restored, state)
        self.assertEqual(restored.research.stays[0].prices[0].status, "unverified")
        self.assertEqual(
            restored.research.missing_reasons,
            {"dining": "No verified dining options found."},
        )
        self.assertEqual(restored.research.rejected_candidates, ["Unverifiable bistro"])

    def test_past_departure_handling_on_saved_json_vs_new_validation(self):
        with self.assertRaises(ValidationError):
            TravelPreferences(
                duration_days=3,
                origin_city="Brussels",
                destination_city="Paris",
                departure_day=date(2020, 1, 1),
                num_adults=2,
                total_budget_eur=800,
            )

        state = TripState(
            preferences=make_preferences(),
            research=ResearchResult(missing_reasons={"stays": "Pending check."}),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="unavailable",
                    total_cents=None,
                    reason="Historical date out of range.",
                )
            ),
            searches_used=2,
            errors={"transport": "cached"},
        )
        payload = json.loads(state.model_dump_json())
        payload["preferences"]["departure_day"] = "2020-01-01"
        past_json = json.dumps(payload)

        with self.assertRaises(ValidationError):
            TripState.model_validate_json(past_json)

        restored_str = TripState.from_saved_json(past_json)
        restored_bytes = TripState.from_saved_json(past_json.encode("utf-8"))

        self.assertEqual(restored_str, restored_bytes)
        self.assertEqual(restored_str.preferences.departure_day, date(2020, 1, 1))
        self.assertEqual(restored_str.research, state.research)
        self.assertEqual(restored_str.transport, state.transport)
        self.assertEqual(restored_str.searches_used, 2)

        bad_same_city = json.loads(past_json)
        bad_same_city["preferences"]["origin_city"] = "Paris"
        with self.assertRaises(ValidationError):
            TripState.from_saved_json(json.dumps(bad_same_city))

        bad_adults = json.loads(past_json)
        bad_adults["preferences"]["num_adults"] = 0
        with self.assertRaises(ValidationError):
            TripState.from_saved_json(json.dumps(bad_adults))

    def test_apply_update_immutability_merging_and_past_state_support(self):
        initial = TripState(preferences=make_preferences())

        noop = apply_update(initial, StateUpdate())
        self.assertEqual(noop, initial)
        self.assertIsNot(noop, initial)

        research = ResearchResult(missing_reasons={"attractions": "Few results."})
        after_research = apply_update(
            initial,
            StateUpdate(
                research=research,
                searches_used_delta=3,
                errors={"research": "partial"},
            ),
        )

        self.assertIsNone(initial.research)
        self.assertEqual(initial.searches_used, 0)
        self.assertEqual(initial.errors, {})
        self.assertEqual(after_research.research, research)
        self.assertIsNone(after_research.transport)
        self.assertEqual(after_research.searches_used, 3)
        self.assertEqual(after_research.errors, {"research": "partial"})

        first_transport = TransportResult(
            local_fare=LocalFareEstimate(status="calculated", total_cents=0)
        )
        after_transport = apply_update(
            after_research,
            StateUpdate(
                transport=first_transport,
                searches_used_delta=2,
                errors={"research": "updated", "transport": "timeout"},
            ),
        )

        self.assertEqual(after_research.errors, {"research": "partial"})
        self.assertIsNone(after_research.transport)
        self.assertEqual(after_transport.research, research)
        self.assertEqual(after_transport.transport, first_transport)
        self.assertEqual(after_transport.searches_used, 5)
        self.assertEqual(
            after_transport.errors,
            {"research": "updated", "transport": "timeout"},
        )

        replacement_transport = TransportResult(
            local_fare=LocalFareEstimate(
                status="unavailable",
                total_cents=None,
                reason="Recalculated without tariff.",
            )
        )
        after_rerun = apply_update(
            after_transport,
            StateUpdate(transport=replacement_transport, searches_used_delta=1),
        )
        self.assertEqual(after_rerun.transport, replacement_transport)
        self.assertEqual(after_rerun.searches_used, 6)

        past_payload = json.loads(after_research.model_dump_json())
        past_payload["preferences"]["departure_day"] = "2020-01-01"
        past_state = TripState.from_saved_json(json.dumps(past_payload))
        updated_past = apply_update(
            past_state,
            StateUpdate(transport=first_transport, searches_used_delta=1),
        )
        self.assertEqual(updated_past.preferences.departure_day, date(2020, 1, 1))
        self.assertEqual(updated_past.transport, first_transport)
        self.assertEqual(updated_past.searches_used, 4)

    def test_rejects_negative_counts_blank_errors_and_extra_fields(self):
        prefs = make_preferences()

        with self.assertRaises(ValidationError):
            TripState(preferences=prefs, searches_used=-1)

        with self.assertRaises(ValidationError):
            StateUpdate(searches_used_delta=-1)

        for bad_errors in ({"": "msg"}, {"   ": "msg"}, {"step": ""}, {"step": "   "}):
            with self.subTest(bad_errors=bad_errors):
                with self.assertRaises(ValidationError):
                    TripState(preferences=prefs, errors=bad_errors)
                with self.assertRaises(ValidationError):
                    StateUpdate(errors=bad_errors)

        with self.assertRaises(ValidationError):
            TripState(preferences=prefs, unknown_field=1)

        with self.assertRaises(ValidationError):
            StateUpdate(searches_used=1)

    def test_intercity_mixed_verified_and_unverified_candidates_round_trip(self):
        web_source = make_research_source("bus-1", "https://example.com/bus-offer")
        gtfs_source = make_gtfs_source()

        verified_candidate = TransportCandidate(
            mode="bus",
            origin="Brussels",
            destination="Paris",
            source=web_source,
            price=PriceInfo(
                status="exact_trip_match",
                source=web_source,
                amount=Decimal("19.50"),
                currency="EUR",
                unit="per_person",
                evidence_quote="Brussels to Paris bus €19.50",
            ),
            duration=TransportDuration(
                status="estimated",
                minutes=230,
                source=web_source,
                evidence_quote="3h50m",
            ),
        )
        unverified_candidate = TransportCandidate(
            mode="train",
            origin="Brussels",
            destination="Paris",
            source=gtfs_source,
            duration=TransportDuration(status="scheduled", minutes=82),
        )
        state = TripState(
            preferences=make_preferences(),
            transport=TransportResult(outbound=[verified_candidate, unverified_candidate]),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        first, second = restored.transport.outbound
        self.assertIsInstance(first.source, ResearchSource)
        self.assertIsInstance(first.price, PriceInfo)
        self.assertEqual(first.price.status, "exact_trip_match")
        self.assertIsInstance(first.price.amount, Decimal)
        self.assertEqual(first.price.amount, Decimal("19.50"))
        self.assertIsInstance(second.source, GTFSSource)
        self.assertIsInstance(second.price, UnverifiedTransportPrice)

    def test_local_fare_calculated_positive_with_multiple_purchases_and_urls(self):
        p1 = LocalFarePurchase(
            fare_id="paris-t-ticket",
            name="Metro-Train-RER Ticket",
            quantity=4,
            unit_price_cents=255,
            source_urls=(
                "https://www.iledefrance-mobilites.fr/tarifs",
                "https://www.ratp.fr/en/titres-et-tarifs",
            ),
        )
        p2 = LocalFarePurchase(
            fare_id="paris-day",
            name="Navigo Day Pass",
            quantity=2,
            unit_price_cents=1200,
            source_urls=("https://www.iledefrance-mobilites.fr/navigo-jour",),
        )
        state = TripState(
            preferences=make_preferences(),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="calculated",
                    total_cents=3820,
                    support_fee_cents=400,
                    purchases=(p1, p2),
                    currency="EUR",
                )
            ),
        )

        restored = round_trip(state)

        self.assertEqual(restored, state)
        fare = restored.transport.local_fare
        self.assertEqual(fare.status, "calculated")
        self.assertEqual(fare.total_cents, 3820)
        self.assertEqual(len(fare.purchases), 2)
        self.assertIsInstance(fare.purchases, tuple)
        self.assertIsInstance(fare.purchases[0].source_urls, tuple)
        self.assertEqual(len(fare.purchases[0].source_urls), 2)

    def test_json_mode_dict_round_trip_preserves_tuples_and_decimals(self):
        web_source = make_research_source("ref-dict", "https://example.com/route")
        purchase = LocalFarePurchase(
            fare_id="paris-t-ticket",
            name="Metro-Train-RER Ticket",
            quantity=6,
            unit_price_cents=255,
            source_urls=("https://www.iledefrance-mobilites.fr/tarifs",),
        )
        state = TripState(
            preferences=make_preferences(),
            research=ResearchResult(missing_reasons={"stays": "Pending"}),
            transport=TransportResult(
                local_fare=LocalFareEstimate(
                    status="estimated",
                    total_cents=1930,
                    support_fee_cents=400,
                    purchases=(purchase,),
                    assumption="Assumes 1 ride per adult per day.",
                ),
                reference_prices={
                    "outbound": [
                        PriceInfo(
                            status="from_price",
                            source=web_source,
                            amount=Decimal("8.99"),
                            currency="EUR",
                            unit="per_person",
                            evidence_quote="From €8.99",
                        )
                    ]
                },
            ),
        )

        dumped = state.model_dump(mode="json")
        self.assertIsInstance(dumped, dict)
        self.assertIsInstance(dumped["transport"]["local_fare"]["purchases"], list)

        restored = TripState.model_validate(dumped)
        self.assertEqual(restored, state)
        self.assertIsInstance(restored.transport.local_fare.purchases, tuple)
        self.assertIsInstance(restored.transport.local_fare.purchases[0].source_urls, tuple)
        self.assertIsInstance(restored.transport.reference_prices["outbound"][0].amount, Decimal)

        past_dict = json.loads(json.dumps(dumped))
        past_dict["preferences"]["departure_day"] = "2020-01-01"
        with self.assertRaises(ValidationError):
            TripState.model_validate(past_dict)
        restored_past = TripState.model_validate(
            past_dict, context={"allow_past_departure": True}
        )
        self.assertEqual(restored_past.preferences.departure_day, date(2020, 1, 1))
        self.assertEqual(restored_past.transport, state.transport)

    def test_from_saved_json_still_rejects_corrupted_nested_transport_data(self):
        base_payload = json.loads(TripState(preferences=make_preferences()).model_dump_json())
        base_payload["preferences"]["departure_day"] = "2020-01-01"

        bad_local_fare = json.loads(json.dumps(base_payload))
        bad_local_fare["transport"] = {
            "local_fare": {"status": "unavailable", "total_cents": 500}
        }
        with self.assertRaises(ValidationError):
            TripState.from_saved_json(json.dumps(bad_local_fare))

        bad_ref_price = json.loads(json.dumps(base_payload))
        bad_ref_price["transport"] = {
            "reference_prices": {
                "outbound": [
                    {
                        "status": "from_price",
                        "source": {
                            "source_id": "s1",
                            "url": "https://example.com",
                            "searched_at": "2026-12-06T12:00:00Z",
                        },
                        "amount": "8.99",
                        "currency": "EUR",
                        "unit": "per_person",
                    }
                ]
            }
        }
        with self.assertRaises(ValidationError):
            TripState.from_saved_json(json.dumps(bad_ref_price))

    def test_errors_whitespace_stripping_and_normalized_key_merge(self):
        state = TripState(
            preferences=make_preferences(),
            errors={"  transport  ": "  initial timeout  "},
        )
        self.assertEqual(state.errors, {"transport": "initial timeout"})

        update = StateUpdate(
            errors={" transport ": "  retried ok  ", "  research ": " partial "}
        )
        updated = apply_update(state, update)

        self.assertEqual(
            updated.errors,
            {"transport": "retried ok", "research": "partial"},
        )
        self.assertEqual(state.errors, {"transport": "initial timeout"})


if __name__ == "__main__":
    unittest.main()


class TestTripOffers(unittest.TestCase):
    def setUp(self):
        from travel_planner.state import TripOffer, OfferItem
        from travel_planner.browser.validation import TicketDetails, OfferValidation, OfferQuote

        self.state = TripState(preferences=make_preferences())
        self.item = OfferItem(
            scope="outbound", details=TicketDetails(trip_id="9300"),
            validation=OfferValidation(
                checks={"price": "verified", "fees": "unverified"},
                quote=OfferQuote(source=make_research_source(), amount=Decimal("0"),
                                 currency="EUR", unit="per_adult", availability="available"),
            ),
        )
        self.offer = TripOffer(offer_id="a", provider="eurostar", items=[self.item], status="verified")

    def test_old_json_zero_and_missing(self):
        data = self.state.model_dump(mode="json")
        del data["offers"]
        self.assertEqual(TripState.from_saved_json(json.dumps(data)).offers, [])
        record = self.offer.model_dump(mode="json")
        record["status"] = "partial"
        record["items"][0]["validation"]["quote"]["amount"] = None
        record["items"][0]["validation"]["checks"]["price"] = "unverified"
        record["offer_id"] = "b"
        updated = apply_update(self.state, StateUpdate(offers=[self.offer, record]))
        restored = TripState.from_saved_json(updated.model_dump_json())
        self.assertEqual(restored, updated)
        self.assertEqual(restored.offers[0].items[0].validation.quote.amount, Decimal(0))
        self.assertIsNone(restored.offers[1].items[0].validation.quote.amount)
        self.assertEqual(apply_update(restored, StateUpdate()).offers, restored.offers)

    def test_handoff_preserves_other_choices(self):
        from travel_planner.browser.reopen import classify_reopen
        other = self.offer.model_copy(update={"offer_id": "bus", "provider": "blablacar"})
        state = apply_update(self.state, StateUpdate(offers=[self.offer, other]))
        decision = classify_reopen(target="ticket", clean_match="unknown", tab_matches=True, tab_open=True)
        blocked = other.model_copy(update={"status": "handoff", "reason": "HTTP_403", "reopen": decision})
        result = apply_update(state, StateUpdate(offers=[blocked]))
        self.assertEqual(result.offers, [self.offer, blocked])
        self.assertEqual(state.offers[1].status, "verified")
        self.assertEqual(TripState.from_saved_json(result.model_dump_json()), result)

    def test_invalid_records(self):
        with self.assertRaises(ValidationError):
            StateUpdate(offers=[self.offer, self.offer])
        for patch in ({"cookie": "private"}, {"provider": "accor"}, {"items": [self.item, self.item]}):
            with self.assertRaises(ValidationError):
                StateUpdate(offers=[{**self.offer.model_dump(), **patch}])
        for url in ("https://example.com/a?token=x", "https://u:p@example.com/"):
            data = self.offer.model_dump()
            data["items"][0]["validation"]["quote"]["source"]["url"] = url
            with self.assertRaises(ValidationError):
                StateUpdate(offers=[data])

    def test_browser_source_and_nightly_rates(self):
        from travel_planner.state import OfferItem, TripOffer
        from travel_planner.browser.validation import StayDetails, OfferValidation

        raw = self.item.validation.model_dump()
        raw["quote"]["source"]["url"] = "https://example.com/search?session=abc#private"
        raw["quote"]["unit"] = "per_room_night"
        validation = OfferValidation(**raw)
        first = date(2027, 1, 15)
        stay = StayDetails(check_in=first, check_out=first + timedelta(days=2))
        def room(night):
            return OfferItem.from_browser(scope="stay", details=stay, validation=validation, night=night)

        offer = TripOffer(offer_id="room", provider="accor", status="verified",
                          items=[room(first), room(first + timedelta(days=1))])
        self.assertNotIn("session", offer.model_dump_json())
        self.assertIn("session", str(validation.quote.source.url))
        with self.assertRaises(ValidationError):
            TripOffer(offer_id="room", provider="accor", status="partial", items=[room(first), room(first)])
        with self.assertRaises(ValidationError):
            room(stay.check_out)
