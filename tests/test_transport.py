import json
import unittest
from datetime import date, datetime
from decimal import Decimal
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from zipfile import ZipFile

from test_gtfs import BUS, FIXTURE_DIR, RAIL
from travel_planner.agents.gtfs import lookup_gtfs
from travel_planner.agents.local_fares import LocalRide
from travel_planner.agents.transport import find_transport, tavily_search
from travel_planner.transport_models import TransportResult


REFERENCE = "Train Bruxelles → Paris from 29 EUR/person."
EXACT = "Eurostar train #9301 Bruxelles-Midi platform 1 → Paris Nord on 2027-01-02 at 07:13 for 2 adults costs 70 EUR/person."
RETURN_REFERENCE = "Paris → Bruxelles dès 29 €."


def evidence(quote, source_id="src_1"):
    return {"source_id": source_id, "evidence_quote": quote}


def fare(quote=REFERENCE, *, amount=29, source_id="src_1", **details):
    return {
        **evidence(quote, source_id), "amount": amount, "max_amount": None,
        "currency": "EUR", "unit": "per_person", "operator": None,
        "travel_date": None, "departure_time": None, "trip_number": None,
        **details,
    }


def exact_fare(quote=EXACT, **details):
    defaults = {
        "amount": 70, "operator": "Eurostar", "travel_date": "2027-01-02",
        "departure_time": "07:13", "trip_number": "9301",
    }
    return fare(quote, **{**defaults, **details})


def search_result(name, *contents):
    return SimpleNamespace(model_dump_json=lambda: json.dumps({
        "query": name,
        "searched_at": "2026-12-05T10:00:00+00:00",
        "results": [
            {"title": name, "url": f"https://example.com/{name}/{index}", "content": content}
            for index, content in enumerate(contents)
        ],
    }))


class TransportTests(unittest.TestCase):
    def setUp(self):
        self.preferences = SimpleNamespace(
            origin_city="Bruxelles", destination_city="Paris",
            departure_day=date(2027, 1, 2), return_date=date(2027, 1, 4), num_adults=2,
        )
        self.client = Mock()
        self.create = self.client.chat.completions.create
        environment = patch.dict("os.environ", {"TAVILY_API_KEY": "fixture-key"})
        environment.start()
        self.addCleanup(environment.stop)
        search = patch.object(tavily_search, "search_travel_info")
        self.search = search.start()
        self.addCleanup(search.stop)
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        feed_dir = Path(directory.name)
        self.rail_zip = feed_dir / RAIL.filename
        self.bus_zip = feed_dir / BUS.filename
        with ZipFile(self.rail_zip, "w") as archive:
            for file in sorted(FIXTURE_DIR.glob("*.txt")):
                data = file.read_bytes()
                if file.name == "agency.txt":
                    data = data.replace(b"Fixture Transport", b"Eurostar")
                if file.name == "trips.txt":
                    lines = data.decode().splitlines()
                    data = "\n".join([lines[0] + ",trip_short_name", *[
                        line + (",9301" if line.endswith(",regular") else ",") for line in lines[1:]
                    ]])
                archive.writestr(file.name, data)
        self.read_gtfs = partial(lookup_gtfs, feed_dir=feed_dir, feeds=(BUS, RAIL))
        gtfs = patch("travel_planner.agents.transport.lookup_gtfs", side_effect=self.read_gtfs)
        self.lookup = gtfs.start()
        self.addCleanup(gtfs.stop)

    def stub_answer(self, *, outbound=(), inbound=(), content=None, tool_calls=None):
        payload = {"outbound": list(outbound), "inbound": list(inbound)}
        self.create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(
            role="assistant", tool_calls=tool_calls,
            content=json.dumps(payload) if content is None else content,
        ))])

    def run_transport(self, budget=2):
        return find_transport(self.client, self.preferences, max_searches=budget)

    def test_invalid_budget_skips_gtfs_and_web(self):
        for invalid in (-1, 3, 1.0, True, "2"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.run_transport(invalid)
        self.lookup.assert_not_called()
        self.search.assert_not_called()
        self.create.assert_not_called()

    def test_zero_budget_returns_gtfs_even_when_one_feed_is_missing(self):
        with patch.dict("os.environ", {}, clear=True):
            result = self.run_transport(0)
        self.assertEqual([item.schedule.trip_id for item in result.outbound],
                         ["overnight", "regular", "second-station", "added"])
        self.assertEqual([item.schedule.trip_id for item in result.inbound], ["reverse"])
        self.assertEqual(result.outbound[1].duration.minutes, 82)
        self.assertEqual(result.outbound[1].price.status, "unverified")
        self.assertIn("Thiếu file", result.gtfs_errors["bus"])
        self.assertEqual(set(result.missing_reasons), {"local"})
        self.assertEqual(result.local_fare.status, "unavailable")
        self.assertIsNone(result.local_fare.total_cents)
        self.assertEqual(result.missing_reasons["local"], result.local_fare.reason)
        self.assertEqual(result.search_errors, {})
        self.lookup.assert_called_once_with("Bruxelles", "Paris", date(2027, 1, 2), date(2027, 1, 4))
        self.search.assert_not_called()
        self.create.assert_not_called()

    def test_local_estimate_survives_without_web_and_round_trips_as_json(self):
        self.preferences.departure_day = date(2026, 12, 6)
        self.preferences.return_date = date(2026, 12, 7)
        with patch.dict("os.environ", {}, clear=True):
            result = self.run_transport(0)

        self.assertEqual(result.local_fare.status, "estimated")
        self.assertEqual(result.local_fare.total_cents, 8 * 255 + 400)
        self.assertIn("2 lượt", result.local_fare.assumption)
        self.assertTrue(result.local_fare.purchases[0].source_urls)
        self.assertNotIn("local", result.missing_reasons)
        self.assertEqual(TransportResult.model_validate_json(result.model_dump_json()), result)
        self.search.assert_not_called()
        self.create.assert_not_called()

    def test_explicit_local_rides_replace_the_default_estimate(self):
        self.preferences.departure_day = date(2026, 12, 6)
        self.preferences.return_date = date(2026, 12, 7)
        rides = [
            LocalRide(datetime(2026, 12, 6, 9), "metro", ("1",)),
            LocalRide(datetime(2026, 12, 6, 10), "walk"),
        ]
        result = find_transport(self.client, self.preferences, max_searches=0, local_rides=rides)
        no_rides = find_transport(self.client, self.preferences, max_searches=0, local_rides=[])

        self.assertEqual(result.local_fare.status, "calculated")
        self.assertEqual(result.local_fare.total_cents, 2 * (255 + 200))
        self.assertIsNone(result.local_fare.assumption)
        self.assertEqual(no_rides.local_fare.total_cents, 0)
        self.search.assert_not_called()
        self.create.assert_not_called()

    def test_missing_tariff_file_keeps_both_gtfs_directions(self):
        with patch("travel_planner.agents.transport.estimate_local_fares", side_effect=FileNotFoundError):
            result = self.run_transport(0)
        self.assertTrue(result.outbound and result.inbound)
        self.assertEqual(result.local_fare.status, "unavailable")
        self.assertIsNone(result.local_fare.total_cents)
        self.assertEqual(result.missing_reasons["local"], result.local_fare.reason)

    def test_two_queries_and_one_structured_extraction_without_tools(self):
        self.search.side_effect = [
            search_result("rail", REFERENCE, EXACT), search_result("return", RETURN_REFERENCE),
        ]
        self.stub_answer(
            outbound=[fare(), exact_fare(source_id="src_2")],
            inbound=[fare(RETURN_REFERENCE, source_id="src_3", unit="unspecified")],
        )
        result = self.run_transport()
        self.assertEqual(self.search.call_args_list, [
            call(query="Bruxelles → Paris le 2027-01-02, prix billet aller simple pour 2 adultes, Eurostar",
                 api_key="fixture-key", max_results=3),
            call(query="Paris → Bruxelles le 2027-01-04, prix billet aller simple pour 2 adultes, Eurostar",
                 api_key="fixture-key", max_results=3),
        ])
        self.create.assert_called_once()
        request = self.create.call_args.kwargs
        self.assertNotIn("tools", request)
        self.assertNotIn("tool_choice", request)
        schema = request["response_format"]["json_schema"]
        self.assertTrue(schema["strict"])
        self.assertIn("trip_number", schema["schema"]["properties"]["outbound"]["items"]["required"])
        self.assertEqual(set(schema["schema"]["properties"]), {"outbound", "inbound"})
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual([item["source_id"] for item in data["sources"]], ["src_1", "src_2", "src_3"])
        self.assertEqual([item["direction"] for item in data["sources"]], ["outbound", "outbound", "inbound"])
        self.assertFalse(result.local)
        self.assertEqual(result.reference_prices["outbound"][0].status, "from_price")
        return_price, = result.reference_prices["inbound"]
        self.assertEqual((return_price.status, return_price.unit), ("from_price", "unspecified"))
        self.assertEqual(str(return_price.source.url), "https://example.com/return/0")
        self.assertEqual(result.inbound[0].price.status, "unverified")
        self.assertEqual(result.price_notice, "Giá tham khảo, có thể thay đổi.")
        self.assertEqual(set(result.missing_reasons), {"local"})
        regular = result.outbound[1]
        self.assertEqual(regular.schedule.trip_number, "9301")
        self.assertEqual(regular.price.status, "exact_trip_match")
        self.assertEqual(regular.price.amount, Decimal(70))
        self.assertEqual(str(regular.price.source.url), "https://example.com/rail/1")
        self.assertEqual(str(regular.source.url), "https://example.com/rail")
        self.assertEqual(regular.duration.status, "scheduled")
        self.assertEqual(sum(item.price.status != "unverified" for item in result.outbound), 1)

    def test_one_search_keeps_reference_once_at_direction_level(self):
        self.search.return_value = search_result("rail", REFERENCE, REFERENCE)
        self.stub_answer(outbound=[fare(), fare(source_id="src_2")])
        result = self.run_transport(1)
        self.search.assert_called_once()
        self.create.assert_called_once()
        self.assertFalse(result.local)
        self.assertEqual(result.missing_reasons["local"], result.local_fare.reason)
        reference, = result.reference_prices["outbound"]
        self.assertEqual((reference.amount, reference.currency, reference.unit), (Decimal(29), "EUR", "per_person"))
        self.assertTrue(all(item.price.status == "unverified" for item in result.outbound))

    def test_departure_time_or_public_number_can_identify_a_trip(self):
        for quote, fields in (
            (EXACT.replace(" #9301", ""), {"trip_number": None}),
            (EXACT.replace(" at 07:13", ""), {"departure_time": None}),
            (EXACT.replace(" for 2 adults", ""), {}),
        ):
            with self.subTest(fields=fields):
                self.search.return_value = search_result("rail", quote)
                self.stub_answer(outbound=[exact_fare(quote, **fields)])
                result = self.run_transport(1)
                self.assertEqual(result.outbound[1].price.status, "exact_trip_match")
                self.assertEqual(result.outbound[1].price.unit, "per_person")

    def test_price_without_full_identity_stays_a_reference(self):
        cases = (
            (EXACT.replace(" #9301", "").replace(" at 07:13", ""),
             {"departure_time": None, "trip_number": None}),
            (EXACT.replace("Paris Nord", "Paris Bercy"), {}),
            (EXACT.replace(" at 07:13", " arriving at 07:13").replace(" #9301", ""),
             {"departure_time": None, "trip_number": None}),
            (EXACT.replace(" for 2 adults", " for 2 passengers"), {}),
            (EXACT.replace("at 07:13", "at 09:00"), {}),
            (EXACT.replace("Eurostar", "Another operator"), {"operator": "Another operator"}),
        )
        for quote, fields in cases:
            with self.subTest(quote=quote):
                self.search.return_value = search_result("rail", quote)
                self.stub_answer(outbound=[exact_fare(quote, **fields)])
                result = self.run_transport(1)
                self.assertTrue(all(item.price.status == "unverified" for item in result.outbound))
                self.assertEqual(result.reference_prices["outbound"][0].status, "estimated")

    def test_ambiguous_time_or_boarding_pair_does_not_get_exact_price(self):
        def duplicate_match(*args):
            result = self.read_gtfs(*args)
            original = result.outbound[1]
            duplicate = original.model_copy(deep=True)
            duplicate.schedule.trip_id = "another-trip"
            duplicate.schedule.trip_number = "9302"
            duplicate.schedule.alighting_stop_name = "Paris Bercy"
            result.outbound.append(duplicate)
            return result

        self.lookup.side_effect = duplicate_match
        quote = EXACT.replace(" #9301", "").replace("Paris Nord", "Paris")
        self.search.return_value = search_result("rail", quote)
        self.stub_answer(outbound=[exact_fare(quote, trip_number=None)])
        result = self.run_transport(1)
        self.assertTrue(all(item.price.status == "unverified" for item in result.outbound))
        self.assertTrue(result.reference_prices["outbound"])
        specific = EXACT.replace(" #9301", "")
        self.search.return_value = search_result("rail", specific)
        self.stub_answer(outbound=[exact_fare(specific, trip_number=None)])
        result = self.run_transport(1)
        self.assertEqual(result.outbound[1].price.status, "exact_trip_match")
        self.assertEqual(result.outbound[-1].price.status, "unverified")

    def test_wrong_direction_date_party_unit_source_or_round_trip_fare_is_rejected(self):
        quote_with_price = REFERENCE.replace("from 29", "costs 29")
        cases = (
            (REFERENCE.replace("Bruxelles → Paris", "Paris → Bruxelles"), {}),
            (EXACT.replace("2027-01-02", "2027-01-03"), {"amount": 70}),
            (EXACT.replace("for 2 adults", "for 3 adults"), {"amount": 70}),
            (EXACT.replace("for 2 adults", "for 2 adults and 1 child"), {"amount": 70}),
            (quote_with_price.replace("/person", ""), {}),
            (quote_with_price, {"unit": "per_group"}),
            (quote_with_price, {"source_id": "missing"}),
            (quote_with_price, {"amount": 39}),
            (REFERENCE.replace("from", "round-trip fare from"), {}),
        )
        for quote, fields in cases:
            with self.subTest(quote=quote, fields=fields):
                self.search.return_value = search_result("rail", quote)
                self.stub_answer(outbound=[fare(quote, **fields)])
                result = self.run_transport(1)
                self.assertEqual(result.reference_prices, {})
                self.assertTrue(all(item.price.status == "unverified" for item in result.outbound))
                self.assertIn("fare evidence could not be verified", result.rejected_candidates[0])

    def test_conflicting_exact_fares_keep_price_unverified(self):
        other = EXACT.replace("70 EUR", "80 EUR")
        self.search.return_value = search_result("rail", EXACT, other)
        self.stub_answer(outbound=[exact_fare(), exact_fare(other, amount=80, source_id="src_2")])
        result = self.run_transport(1)
        self.assertEqual(result.outbound[1].price.status, "unverified")
        self.assertIn("conflicting exact fares", result.rejected_candidates[0])

    def test_contiguous_metric_block_keeps_range_without_borrowing_across_entries(self):
        head = "Bus Bruxelles → Paris"
        block = head + "\nAverage Duration\n\n4h 5m\nEstimated price\n25–35 USD per ticket"
        broken = head + "\nBus Paris → Bruxelles\nEstimated price\n25–35 USD per ticket"
        for quote, valid in ((block, True), (broken, False)):
            with self.subTest(valid=valid):
                self.search.return_value = search_result("rail", quote)
                self.stub_answer(outbound=[fare(
                    quote, amount=25, max_amount=35, currency="USD", unit="per_ticket",
                )])
                result = self.run_transport(1)
                if valid:
                    self.assertEqual(result.reference_prices["outbound"][0].max_amount, Decimal(35))
                else:
                    self.assertFalse(result.reference_prices)

    def test_without_gtfs_web_can_supply_reference_but_never_a_scheduled_trip(self):
        self.lookup.side_effect = None
        self.lookup.return_value = TransportResult(missing_reasons={"outbound": "Chưa tra được lịch."})
        quote = EXACT.replace("Bruxelles-Midi platform 1", "Bruxelles")
        self.search.return_value = search_result("rail", quote)
        self.stub_answer(outbound=[exact_fare(quote)])
        result = self.run_transport(1)
        self.assertEqual(result.outbound, [])
        self.assertEqual(result.reference_prices["outbound"][0].status, "estimated")
        self.assertEqual(result.missing_reasons["outbound"], "Chưa tra được lịch.")

    def test_return_and_overnight_prices_use_the_boarding_date(self):
        night = "Eurostar train Bruxelles → Paris on 2027-01-02 at 00:15 for 2 adults costs 70 EUR/person."
        returning = "Eurostar train Paris - Bruxelles le 4 janvier 2027 à 09h00 pour 2 adultes, total 90 €."
        self.search.side_effect = [search_result("rail", night), search_result("return", returning)]
        self.stub_answer(
            outbound=[exact_fare(night, departure_time="00:15", trip_number=None)],
            inbound=[exact_fare(returning, source_id="src_2", amount=90, travel_date="2027-01-04",
                                departure_time="09:00", trip_number=None, unit="per_group")],
        )
        result = self.run_transport()
        self.assertEqual(result.outbound[0].schedule.service_date, date(2027, 1, 1))
        self.assertEqual(result.outbound[0].price.status, "exact_trip_match")
        self.assertEqual(result.inbound[0].price.amount, Decimal(90))
        self.assertEqual(result.inbound[0].price.unit, "per_group")
        self.assertEqual(result.inbound[0].price.status, "exact_trip_match")

    def test_return_checks_source_direction_and_actual_evidence(self):
        self.search.side_effect = [
            search_result("rail", RETURN_REFERENCE), search_result("return", REFERENCE),
        ]
        self.stub_answer(inbound=[
            fare(RETURN_REFERENCE, unit="unspecified"),
            fare(REFERENCE, source_id="src_2"),
        ])
        result = self.run_transport()
        self.assertFalse(result.reference_prices)
        self.assertIsNone(result.price_notice)
        self.assertEqual(len(result.rejected_candidates), 2)

    def test_scans_source_for_starting_fare_without_a_groq_candidate(self):
        self.search.side_effect = [
            search_result("rail", "Brussels to Paris by bus for as low as €8."),
            search_result("return", "# Bus Paris - Bruxelles à partir de 8,99 €"),
        ]
        self.stub_answer()
        result = self.run_transport()
        self.assertEqual(result.reference_prices["outbound"][0].amount, Decimal(8))
        returned, = result.reference_prices["inbound"]
        self.assertEqual((returned.amount, returned.unit), (Decimal("8.99"), "unspecified"))
        self.assertEqual(str(returned.source.url), "https://example.com/return/0")
        self.assertEqual(result.inbound[0].price.status, "unverified")

    def test_outbound_search_error_keeps_gtfs_and_successful_return_price(self):
        self.search.side_effect = [TimeoutError("fixture"), search_result("return", RETURN_REFERENCE)]
        self.stub_answer(inbound=[fare(RETURN_REFERENCE, unit="unspecified")])
        result = self.run_transport()
        self.assertTrue(result.outbound and result.inbound)
        self.assertFalse(result.local)
        self.assertEqual(result.reference_prices["inbound"][0].amount, Decimal(29))
        self.assertIn("TimeoutError", result.search_errors["outbound"])

    def test_return_search_failure_keeps_exact_fare_and_both_directions(self):
        baseline = self.run_transport(0)
        self.search.side_effect = [search_result("rail", EXACT), TimeoutError("fixture")]
        self.stub_answer(outbound=[exact_fare()])
        result = self.run_transport()
        self.assertEqual(self.search.call_count, 2)
        self.create.assert_called_once()
        self.assertEqual([item.schedule for item in result.outbound],
                         [item.schedule for item in baseline.outbound])
        self.assertEqual(result.inbound, baseline.inbound)
        self.assertEqual(result.outbound[1].price.status, "exact_trip_match")
        self.assertFalse(result.local)
        self.assertEqual(set(result.missing_reasons), {"local"})
        self.assertIn("TimeoutError", result.search_errors["inbound"])

    def test_exact_fare_keeps_operator_and_sources_separate_in_result_json(self):
        with ZipFile(self.rail_zip) as rail, ZipFile(self.bus_zip, "w") as bus:
            for name in rail.namelist():
                data = rail.read(name)
                if name == "agency.txt":
                    data = data.replace(b"Eurostar", b"BlaBlaCar Bus")
                bus.writestr(name, data)
        self.search.return_value = search_result("rail", EXACT, REFERENCE)
        self.stub_answer(outbound=[exact_fare(), fare(source_id="src_2")])
        result = self.run_transport(1)
        restored = TransportResult.model_validate_json(result.model_dump_json())
        self.assertEqual(restored, result)
        same_service_number = {
            item.schedule.operator: item for item in restored.outbound
            if item.schedule.trip_number == "9301"
        }
        self.assertEqual(set(same_service_number), {"Eurostar", "BlaBlaCar Bus"})
        self.assertEqual(same_service_number["BlaBlaCar Bus"].price.status, "unverified")
        eurostar = same_service_number["Eurostar"]
        self.assertEqual(eurostar.price.status, "exact_trip_match")
        self.assertEqual(str(eurostar.source.url), "https://example.com/rail")
        self.assertEqual(str(eurostar.price.source.url), "https://example.com/rail/0")
        self.assertEqual(restored.reference_prices["outbound"][0].status, "from_price")

    def test_missing_key_and_empty_sources_keep_gtfs_and_skip_groq(self):
        with patch.dict("os.environ", {}, clear=True):
            result = self.run_transport()
        self.assertTrue(result.outbound and result.inbound)
        self.assertIn("TAVILY_API_KEY", result.search_errors["intercity"])
        self.search.assert_not_called()
        self.search.return_value = search_result("empty")
        result = self.run_transport()
        self.assertTrue(result.outbound and result.inbound)
        self.assertEqual(set(result.missing_reasons), {"local"})
        self.assertEqual(self.search.call_count, 2)
        self.create.assert_not_called()

    def test_groq_errors_do_not_retry_or_discard_gtfs(self):
        self.search.return_value = search_result("rail", REFERENCE)
        for content, tool_calls, error in (
            ("bad JSON", None, None), ("{}", None, None),
            ("{}", ["unexpected"], None), (None, None, TimeoutError("fixture")),
        ):
            with self.subTest(content=content, error=error):
                self.create.reset_mock()
                self.create.side_effect = error
                self.stub_answer(content=content, tool_calls=tool_calls)
                result = self.run_transport()
                self.assertTrue(result.outbound and result.inbound)
                self.assertIn("groq", result.search_errors)
                self.assertEqual(result.reference_prices["outbound"][0].status, "from_price")
                self.create.assert_called_once()

    def groq_400(self):
        import groq
        import httpx
        request = httpx.Request("POST", "https://api.groq.com")
        return groq.BadRequestError(
            "bad", response=httpx.Response(400, request=request),
            body={"error": {"code": "json_validate_failed", "failed_generation": ""}},
        )

    def valid_reply(self):
        self.stub_answer(outbound=[fare()])
        return self.create.return_value

    def test_json_validate_failed_is_retried_once(self):
        self.search.return_value = search_result("rail", REFERENCE)
        self.create.side_effect = [self.groq_400(), self.valid_reply()]
        result = self.run_transport()
        self.assertEqual(self.create.call_count, 2)
        self.assertNotIn("groq", result.search_errors)
        self.assertEqual(result.reference_prices["outbound"][0].status, "from_price")

    def test_repeated_json_validate_failed_reports_code_and_keeps_gtfs(self):
        self.search.return_value = search_result("rail", REFERENCE)
        self.create.side_effect = [self.groq_400(), self.groq_400()]
        result = self.run_transport()
        self.assertEqual(self.create.call_count, 2)
        self.assertIn("json_validate_failed", result.search_errors["groq"])
        self.assertTrue(result.outbound and result.inbound)

    def test_request_is_deterministic_and_sources_are_compacted(self):
        self.search.return_value = search_result("rail", "  " + REFERENCE + "  \n\n\n   \nSecond line\n")
        self.stub_answer()
        self.run_transport(1)
        request = self.create.call_args.kwargs
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["reasoning_effort"], "low")
        self.assertEqual(request["max_completion_tokens"], 4096)
        data = json.loads(request["messages"][1]["content"])
        self.assertEqual(data["sources"][0]["content"], REFERENCE + "\nSecond line")
