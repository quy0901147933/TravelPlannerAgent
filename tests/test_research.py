import json
import unittest
from copy import deepcopy
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from travel_planner import workflow
from travel_planner.agents.research import research_trip


def answer_response(*, content=None, tool_calls=None):
    reply = SimpleNamespace(role="assistant", content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=reply)])


def search_request():
    function = {"name": "search_travel_info", "arguments": '{"query":"Paris stays"}'}
    request = {"id": "call_1", "type": "function", "function": function}
    tool_call = SimpleNamespace(
        id=request["id"], type=request["type"], function=SimpleNamespace(**function),
        model_dump=Mock(return_value=request),
    )
    return answer_response(tool_calls=[tool_call])


def search_payload(*results):
    return {"query": "Paris stays", "searched_at": "2026-12-01T10:00:00Z", "results": list(results)}


class ResearchTests(unittest.TestCase):
    def test_zero_or_invalid_budget_skips_api_calls(self):
        client = Mock()
        with patch.object(workflow, "search_travel_info") as search:
            result = research_trip(client, None, max_searches=0)
            for budget in (-1, 3, 1.0, True, "2"):
                with self.subTest(budget=budget), self.assertRaisesRegex(ValueError, "max_searches"):
                    research_trip(client, None, max_searches=budget)

        self.assertEqual((result.stays, result.attractions, result.dining), ([], [], []))
        self.assertEqual(set(result.missing_reasons), {"stays", "attractions", "dining"})
        self.assertTrue(all("budget exhausted" in reason for reason in result.missing_reasons.values()))
        client.chat.completions.create.assert_not_called()
        search.assert_not_called()

    def test_search_budget_and_history(self):
        preferences = Mock()
        preferences.model_dump_json.return_value = '{"destination_city":"Paris"}'
        for budget, searches in ((2, 0), (1, 1), (2, 2)):
            with self.subTest(budget=budget, searches=searches):
                client = Mock()
                requests = []

                def complete(**kwargs):
                    requests.append(deepcopy(kwargs))
                    turn = len(requests)
                    if turn <= searches:
                        arguments = {"query": f"query {turn}"}
                        if turn == 2:
                            arguments["max_results"] = 5
                        function = {"name": "search_travel_info", "arguments": json.dumps(arguments)}
                        tool_call = {"id": f"call_{turn}", "type": "function", "function": function}
                        reply = SimpleNamespace(role="assistant", content=None, tool_calls=[
                            SimpleNamespace(
                                id=tool_call["id"], type="function",
                                function=SimpleNamespace(**function),
                                model_dump=Mock(return_value=tool_call),
                            ),
                        ])
                    else:
                        stays = [{"name": "Hotel", "source_id": "src_1"}] if searches else []
                        reply = SimpleNamespace(
                            role="assistant", tool_calls=None,
                            content=json.dumps({"stays": stays, "attractions": [], "dining": []}),
                        )
                    return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

                client.chat.completions.create.side_effect = complete
                payload = {
                    "query": "Paris",
                    "searched_at": "2026-12-01T10:00:00Z",
                    "results": [{"title": "Hotel", "url": "https://example.com/hotel", "content": "Hotel"}],
                }
                with patch.object(workflow, "search_travel_info", return_value=payload) as search:
                    result = research_trip(client, preferences, max_searches=budget)

                self.assertEqual(len(requests), searches + 1)
                expected_calls = [call(query="query 1", max_results=3), call(query="query 2", max_results=5)]
                self.assertEqual(search.call_args_list, expected_calls[:searches])
                self.assertIn("categories still missing", requests[0]["messages"][0]["content"])
                self.assertEqual("tools" in requests[-1], searches < budget)
                tool_messages = [
                    message for message in requests[-1]["messages"] if message["role"] == "tool"
                ]
                if searches == budget:
                    self.assertEqual(tool_messages, [])
                    self.assertEqual(requests[-1]["response_format"], {"type": "json_object"})
                    evidence = json.loads(requests[-1]["messages"][-1]["content"])["search_results"]
                else:
                    evidence = [json.loads(message["content"]) for message in tool_messages]
                self.assertEqual(
                    [entry["results"][0]["source_id"] for entry in evidence],
                    [f"src_{turn}" for turn in range(1, searches + 1)],
                )
                self.assertEqual(len(result.stays), int(searches > 0))
                if searches:
                    self.assertEqual(str(result.stays[0].source.url), "https://example.com/hotel")

    def test_fenced_json_uses_tavily_metadata_and_rejects_unknown_source(self):
        client = Mock()
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        answer = json.dumps({
            "stays": [{
                "name": "Hotel", "source_id": "src_1",
                "url": "https://example.org/invented", "searched_at": "2000-01-01T00:00:00Z",
            }],
            "attractions": [{"name": "Museum", "source_id": "src_404"}],
            "dining": [],
        })

        def finish(_client, _messages, *, max_searches, send_turn, format_search_result, search=None):
            format_search_result({
                "query": "Paris", "searched_at": "2026-12-01T10:00:00Z",
                "results": [{"title": "Hotel", "url": "https://example.com/hotel", "content": "Hotel"}],
            })
            return f"```json\n{answer}\n```"

        with patch("travel_planner.agents.research.run_search_loop", side_effect=finish):
            result = research_trip(client, preferences)

        source = result.stays[0].source
        self.assertEqual(str(source.url), "https://example.com/hotel")
        self.assertEqual(source.searched_at.isoformat(), "2026-12-01T10:00:00+00:00")
        self.assertEqual(result.stays[0].prices[0].status, "unverified")
        self.assertEqual(result.attractions, [])
        self.assertIn("attractions", result.missing_reasons)
        self.assertEqual(result.rejected_candidates, ["attractions[1]: unknown source."])

    def test_invalid_json_or_structure_stops_without_another_turn(self):
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        for answer, error in (
            ("{", "invalid JSON"),
            ('{"stays":[],"attractions":[],"dining":[NaN]}', "invalid JSON"),
            ("Intro\n```json\n{}\n```", "invalid JSON"),
            ("[]", "JSON object"),
            ('{"stays":[],"attractions":[],"dining":"none"}', "dining array"),
        ):
            with self.subTest(answer=answer):
                client = Mock()
                create = client.chat.completions.create
                reply = SimpleNamespace(role="assistant", tool_calls=None, content=answer)
                create.return_value = SimpleNamespace(choices=[SimpleNamespace(message=reply)])
                with patch.object(workflow, "search_travel_info") as search:
                    with self.assertRaisesRegex(ValueError, error):
                        research_trip(client, preferences)
                create.assert_called_once()
                search.assert_not_called()

    def test_prices_are_classified_from_the_source_statement(self):
        dates = "from 2027-07-10 to 2027-07-12"
        exact = f"120 EUR per stay for 2 guests {dates}."
        cases = (
            ("exact", exact, exact, {}, "exact_trip_match"),
            ("French price", "120 € par séjour du 2027-07-10 au 2027-07-12 pour 2 personnes.",
             None, {}, "exact_trip_match"),
            ("rooms", f"120 EUR per stay {dates} for 2 rooms with 1 guest each.",
             None, {}, "exact_trip_match"),
            ("wrong configuration", f"120 EUR per stay {dates} for 2 rooms with 2 guests each.",
             None, {}, "unverified"),
            ("wrong dates", exact.replace("2027-07-12", "2027-07-13"), None, {}, "unverified"),
            ("wrong guests", exact.replace("2 guests", "3 guests"), None, {}, "unverified"),
            ("from", f"From {exact}", None, {}, "from_price"),
            ("cropped quote", f"From {exact}", exact, {}, "unverified"),
            ("estimate", f"About {exact}", None, {}, "estimated"),
            ("grounded range", exact.replace("120", "120–150"), None,
             {"max_amount": 150}, "estimated"),
            ("invented quote", "Hotel near the station.", exact, {}, "unverified"),
            ("missing quote", exact, None, {"evidence_quote": None}, "unverified"),
            ("missing currency", exact, None, {"currency": None}, "unverified"),
            ("missing unit", exact, None, {"unit": None}, "unverified"),
            ("currency absent from source", exact.replace(" EUR", ""), None, {}, "unverified"),
            ("unit absent from source", exact.replace(" per stay", ""), None, {}, "unverified"),
            ("wrong amount", exact.replace("120", "1200"), None, {}, "unverified"),
            ("wrong unit", exact.replace("per stay", "per night"), None, {}, "unverified"),
            ("unrelated dates",
             f"120 EUR per stay. Rooms for 2 guests {dates}.", None, {}, "unverified"),
            ("conflicting offers",
             f"120 EUR per stay for 2 guests from 2027-07-15 to 2027-07-17; "
             f"180 EUR per stay for 2 guests {dates}.", None, {}, "unverified"),
        )
        preferences = SimpleNamespace(
            departure_day=date(2027, 7, 10), duration_days=3, num_adults=2,
            model_dump_json=Mock(return_value='{"departure_day":"2027-07-10","duration_days":3,"num_adults":2}'),
        )
        for label, content, quote, fields, status in cases:
            with self.subTest(case=label):
                client = Mock()
                offer = {
                    "source_id": "src_1", "amount": 120, "currency": "EUR",
                    "unit": "per_stay", "evidence_quote": quote or content,
                    **fields,
                }
                answer = {
                    "stays": [{"name": "Hotel", "source_id": "src_1", "prices": [offer]}],
                    "attractions": [], "dining": [],
                }
                client.chat.completions.create.side_effect = [
                    search_request(), answer_response(content=json.dumps(answer)),
                ]
                payload = search_payload(
                    {"title": "Hotel", "url": "https://example.com/hotel", "content": content},
                )
                with patch.object(workflow, "search_travel_info", return_value=payload):
                    result = research_trip(client, preferences, max_searches=1)
                self.assertEqual(len(result.stays), 1)
                price, = result.stays[0].prices
                self.assertEqual(price.status, status)
                if status != "unverified":
                    self.assertEqual(price.amount, Decimal(120))
                    self.assertEqual(price.evidence_quote, content)

    def test_partial_result_keeps_each_offers_source_and_conditions(self):
        first = "Hotel: From 120 EUR per night for a prepaid stay."
        second = "Hotel: From 150 EUR per night with free cancellation."
        payload = search_payload(
            {"title": "Provider A", "url": "https://example.com/a", "content": first},
            {"title": "Provider B", "url": "https://example.com/b", "content": second},
            {"title": "Museum", "url": "https://example.com/museum", "content": "15 EUR per ticket."},
            {"title": "Restaurant", "url": "https://example.com/meal", "content": "About 25 EUR per meal."},
        )
        offers = [
            {"source_id": source_id, "amount": amount, "currency": "EUR",
             "unit": "per_night", "evidence_quote": quote}
            for source_id, amount, quote in (
                ("src_1", 120, first), ("src_2", 150, second), ("src_404", 50, first),
            )
        ]
        answer = {
            "stays": [
                {"name": "Hotel", "source_id": "src_1", "prices": offers},
                {"name": "Hidden Hotel", "source_id": "src_404"},
                {"name": " ", "source_id": "src_1"},
            ],
            "attractions": [{
                "name": "Museum", "source_id": "src_3",
                "prices": [{
                    "source_id": "src_3", "amount": 15, "currency": "EUR",
                    "unit": "per_ticket", "evidence_quote": "15 EUR per ticket.",
                }],
            }],
            "dining": [{
                "name": "Restaurant", "source_id": "src_4",
                "prices": [{
                    "source_id": "src_4", "amount": 25, "currency": "EUR",
                    "unit": "per_meal", "evidence_quote": "About 25 EUR per meal.",
                }],
            }],
        }
        client = Mock()
        client.chat.completions.create.side_effect = [
            search_request(), answer_response(content=json.dumps(answer)),
        ]
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        with patch.object(workflow, "search_travel_info", return_value=payload):
            result = research_trip(client, preferences, max_searches=1)

        self.assertEqual(len(result.stays), 1)
        self.assertEqual(
            result.rejected_candidates, ["stays[2]: unknown source.", "stays[3]: invalid candidate."],
        )
        self.assertEqual(
            [(str(price.source.url), price.status, price.conditions) for price in result.stays[0].prices],
            [
                ("https://example.com/a", "from_price", "for a prepaid stay"),
                ("https://example.com/b", "from_price", "with free cancellation"),
            ],
        )
        self.assertEqual(result.attractions[0].prices[0].status, "estimated")
        self.assertEqual(result.dining[0].prices[0].status, "estimated")

    def test_empty_search_returns_missing_reasons(self):
        client = Mock()
        client.chat.completions.create.side_effect = [
            search_request(), answer_response(content='{"stays":[],"attractions":[],"dining":[]}'),
        ]
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        with patch.object(workflow, "search_travel_info", return_value=search_payload()) as search:
            result = research_trip(client, preferences, max_searches=1)
        self.assertEqual(set(result.missing_reasons), {"stays", "attractions", "dining"})
        self.assertEqual(result.rejected_candidates, [])
        self.assertEqual(client.chat.completions.create.call_count, 2)
        search.assert_called_once()

    def test_provider_errors_stop_the_research_loop(self):
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        cases = (
            ("Groq timeout", [TimeoutError("Groq timed out")], search_payload(), TimeoutError, 1, 0),
            ("Tavily timeout", [search_request()], TimeoutError("Tavily timed out"), TimeoutError, 1, 1),
            ("bad Tavily output", [search_request()], {}, ValueError, 1, 1),
            ("tool_use_failed", [search_request(), RuntimeError("400 tool_use_failed")],
             search_payload(), RuntimeError, 2, 1),
        )
        for name, responses, payload, error, groq_calls, search_calls in cases:
            with self.subTest(case=name):
                client = Mock()
                create = client.chat.completions.create
                create.side_effect = responses
                with patch.object(workflow, "search_travel_info", side_effect=[payload]) as search:
                    with self.assertRaises(error):
                        research_trip(client, preferences, max_searches=1)
                self.assertEqual(create.call_count, groq_calls)
                self.assertEqual(search.call_count, search_calls)

    def test_traces_record_search_hosts_and_keep_unsupported_stay(self):
        secret = "SECRET_SNIPPET Relais Du Louvre"
        payload = {
            "query": "Paris hotels for 2 adults",
            "searched_at": "2026-12-25T00:00:00Z",
            "results": [
                {
                    "title": "Relais Du Louvre Hotel Paris",
                    "url": "https://bedandbreakfast-paris.com/relais-du-louvre-hotel-paris",
                    "content": secret,
                },
                {
                    "title": "ibis Paris Gare du Nord",
                    "url": "https://all.accor.com/hotel/1937/index.en.shtml",
                    "content": "Accor hotel page",
                },
                {
                    "title": "Accor home",
                    "url": "https://all.accor.com/",
                    "content": "Accor homepage",
                },
            ],
        }
        answer = {
            "stays": [{"name": "Relais Du Louvre Hotel Paris", "source_id": "src_1"}],
            "attractions": [],
            "dining": [],
        }
        client = Mock()
        client.chat.completions.create.side_effect = [
            search_request(), answer_response(content=json.dumps(answer)),
        ]
        preferences = Mock()
        preferences.model_dump_json.return_value = "{}"
        with patch.object(workflow, "search_travel_info", return_value=payload), self.assertLogs(
            "travel_planner.diagnostics", level="INFO"
        ) as logs:
            result = research_trip(client, preferences, max_searches=1)

        self.assertEqual(str(result.stays[0].source.url), payload["results"][0]["url"])
        events = [json.loads(record.msg) for record in logs.records]
        search, sources, selection = events
        self.assertEqual(search["stage"], "research.search")
        self.assertEqual(search["query"], "Paris hotels for 2 adults")
        self.assertEqual(search["max_results"], 3)
        self.assertEqual(search["result_count"], 3)
        self.assertEqual(sources["results"], [
            {"source_id": "src_1", "host": "bedandbreakfast-paris.com", "accor_eligible": False},
            {"source_id": "src_2", "host": "all.accor.com", "accor_eligible": True},
            {"source_id": "src_3", "host": "all.accor.com", "accor_eligible": False},
        ])
        self.assertEqual(selection["eligible_accor_count"], 1)
        self.assertEqual(selection["selected_accor_count"], 0)
        self.assertEqual(selection["reason"], "UNSUPPORTED_STAY_SOURCE")
        joined = "\n".join(record.msg for record in logs.records)
        self.assertNotIn(secret, joined)
        self.assertNotIn("TAVILY_API_KEY", joined)
        self.assertNotIn("GROQ_API_KEY", joined)
