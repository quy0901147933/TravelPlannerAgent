import json
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from travel_planner import workflow


class AgentLoopTests(unittest.TestCase):
    def test_invalid_second_search_arguments_stop_before_search(self):
        searches = [call(query="Museum", max_results=3)]
        error = ValueError
        self.check_second_search_failure("3", error, "max_results", searches)

    def test_second_search_timeout_stops_without_retrying(self):
        searches = [
            call(query="Museum", max_results=3),
            call(query="Museum hours", max_results=3),
        ]
        self.check_second_search_failure(3, TimeoutError, "second search timed out", searches)

    def check_second_search_failure(self, max_results, error, message, expected_searches):
        replies = []
        for index, arguments in enumerate([
            {"query": "Museum"},
            {"query": "Museum hours", "max_results": max_results},
        ], start=1):
            function = {"name": "search_travel_info", "arguments": json.dumps(arguments)}
            tool_call = {"id": f"call_{index}", "type": "function", "function": function}
            replies.append(SimpleNamespace(
                role="assistant", content=None, tool_calls=[SimpleNamespace(
                    id=tool_call["id"],
                    type=tool_call["type"],
                    function=SimpleNamespace(**function),
                    model_dump=Mock(return_value=tool_call),
                )],
            ))
        payload = {"query": "Museum", "searched_at": "2026-11-13T09:00:00Z", "results": []}
        with (
            patch.object(workflow, "send_groq_turn", side_effect=replies) as model,
            patch.object(workflow, "search_travel_info", side_effect=[
                payload, TimeoutError("second search timed out"),
            ]) as search,
        ):
            with self.assertRaisesRegex(error, message):
                workflow.answer_travel_question_multistep(Mock(), "Find museum hours.")

        self.assertEqual(model.call_count, 2)
        self.assertEqual(search.call_args_list, expected_searches)

    def test_final_turn_omits_search_tool_to_avoid_tool_use_failed(self):
        client = Mock()
        create = client.chat.completions.create
        function = {"name": "search_travel_info", "arguments": '{"query":"Museum"}'}
        payload = {"query": "Museum", "searched_at": "2026-11-13T09:00:00Z", "results": []}
        answer = "I could not verify the opening hours."
        requests = []

        def model_turn(**kwargs):
            requests.append(deepcopy(kwargs))
            turn = len(requests)
            if turn <= 2:
                call = {"id": f"call_{turn}", "type": "function", "function": function}
                tool_call = SimpleNamespace(
                    id=call["id"], type=call["type"], function=SimpleNamespace(**function),
                    model_dump=Mock(return_value=call),
                )
                reply = SimpleNamespace(role="assistant", content=None, tool_calls=[tool_call])
            else:
                if kwargs.get("tools") and kwargs.get("tool_choice") == "none":
                    raise RuntimeError("400 tool_use_failed: Tool choice is none, but model called a tool")
                reply = SimpleNamespace(role="assistant", content=answer, tool_calls=None)
            return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

        create.side_effect = model_turn
        with patch.object(workflow, "search_travel_info", return_value=payload) as search:
            result = workflow.answer_travel_question_multistep(client, "Find museum hours.")

        self.assertEqual(result, answer)
        self.assertEqual(create.call_count, 3)
        self.assertEqual(search.call_count, 2)
        self.assertEqual([request["tool_choice"] for request in requests[:2]], ["auto", "auto"])
        self.assertNotIn("tools", requests[2])
        self.assertNotIn("tool_choice", requests[2])
        self.assertEqual(requests[2]["messages"][0]["role"], "system")
        self.assertIn("Do not call tools", requests[2]["messages"][0]["content"])
        tool_messages = [message for message in requests[2]["messages"] if message["role"] == "tool"]
        self.assertEqual([message["tool_call_id"] for message in tool_messages], ["call_1", "call_2"])
        self.assertEqual([json.loads(message["content"]) for message in tool_messages], [payload, payload])

    def test_invalid_question_skips_model_and_search(self):
        for question in (None, 42, "", " \t"):
            with self.subTest(question=question):
                client = Mock()
                with patch.object(workflow, "search_travel_info") as search:
                    with self.assertRaises(ValueError):
                        workflow.answer_travel_question_multistep(client, question)
                client.chat.completions.create.assert_not_called()
                search.assert_not_called()

    def test_errors_stop_at_expected_call_counts(self):
        call = {
            "id": "call_1", "type": "function",
            "function": {"name": "search_travel_info", "arguments": '{"query":"Museum"}'},
        }
        tool_call = SimpleNamespace(
            id=call["id"], type=call["type"],
            function=SimpleNamespace(**call["function"]),
            model_dump=Mock(return_value=call),
        )
        request = SimpleNamespace(role="assistant", content=None, tool_calls=[tool_call])
        invalid_request = SimpleNamespace(role="assistant", content=None, tool_calls=[object()])
        blank = SimpleNamespace(role="assistant", content=" ", tool_calls=None)
        payload = {"query": "Museum", "searched_at": "2026-11-13T09:00:00Z", "results": []}
        timeout = TimeoutError("timed out")
        cases = [
            ("search limit", [request, request, request], payload, ValueError, "another tool call", 3, 2),
            ("bad call", [invalid_request], payload, ValueError, "Invalid tool call", 1, 0),
            ("bad result", [request], {}, ValueError, "invalid query or results", 1, 1),
            ("blank final", [request, request, blank], payload, ValueError, "empty answer", 3, 2),
            ("model timeout first", [timeout], payload, TimeoutError, "timed out", 1, 0),
            ("model timeout second", [request, timeout], payload, TimeoutError, "timed out", 2, 1),
            ("model timeout final", [request, request, timeout], payload, TimeoutError, "timed out", 3, 2),
            ("search timeout", [request], timeout, TimeoutError, "timed out", 1, 1),
        ]
        for name, replies, result, error, message, model_count, search_count in cases:
            with self.subTest(case=name):
                with patch.object(workflow, "send_groq_turn", side_effect=replies) as model:
                    with patch.object(workflow, "search_travel_info", return_value=result) as search:
                        if isinstance(result, Exception):
                            search.side_effect = result
                        with self.assertRaisesRegex(error, message):
                            workflow.answer_travel_question_multistep(Mock(), "Find a museum.")
                self.assertEqual(model.call_count, model_count)
                self.assertEqual(search.call_count, search_count)
                self.assertEqual(
                    [call.kwargs["allow_tool"] for call in model.call_args_list],
                    [True, True, False][:model_count],
                )

    def test_valid_question_gets_direct_answer_without_search(self):
        question = "Which city is the capital of France?"
        answer = "Paris is the capital of France."
        client = Mock()
        create = client.chat.completions.create
        create.return_value = SimpleNamespace(choices=[
            SimpleNamespace(message=SimpleNamespace(
                role="assistant", content=answer, tool_calls=None,
            )),
        ])

        with patch.object(workflow, "search_travel_info") as search:
            result = workflow.answer_travel_question_multistep(client, question)

        self.assertEqual(result, answer)
        create.assert_called_once()
        self.assertEqual(create.call_args.kwargs["messages"][-1], {
            "role": "user",
            "content": question,
        })
        search.assert_not_called()

    def test_one_search_preserves_history_and_matches_tool_call_id(self):
        question = "Which museums open on Sunday in Strasbourg?"
        query = "Strasbourg museum Sunday hours"
        answer = "Check https://example.org/museum for Sunday hours."
        payload = {
            "query": query,
            "searched_at": "2026-11-13T09:00:00Z",
            "results": [{"title": "Museum hours", "url": "https://example.org/museum",
                         "content": "Open on Sundays."}],
        }
        call = {
            "id": "call_museum",
            "type": "function",
            "function": {"name": "search_travel_info", "arguments": json.dumps({"query": query})},
        }
        tool_call = SimpleNamespace(
            id=call["id"], type=call["type"],
            function=SimpleNamespace(**call["function"]),
            model_dump=Mock(return_value=call),
        )
        replies = iter([
            SimpleNamespace(role="assistant", content=None, tool_calls=[tool_call]),
            SimpleNamespace(role="assistant", content=answer, tool_calls=None),
        ])
        client = Mock()
        requests = []
        events = []

        def create(**kwargs):
            events.append("model")
            requests.append(deepcopy(kwargs))
            return SimpleNamespace(choices=[SimpleNamespace(message=next(replies))])

        def search_once(**kwargs):
            events.append("tool")
            return payload

        client.chat.completions.create.side_effect = create
        with patch.object(workflow, "search_travel_info", side_effect=search_once) as search:
            result = workflow.answer_travel_question_multistep(client, question)

        self.assertEqual(result, answer)
        self.assertEqual(events, ["model", "tool", "model"])
        search.assert_called_once_with(query=query, max_results=3)
        first, second = requests
        self.assertEqual(first["messages"], [{"role": "user", "content": question}])
        self.assertEqual(second["messages"][:-2], first["messages"])
        assistant_message, tool_message = second["messages"][-2:]
        self.assertEqual(assistant_message, {
            "role": "assistant", "content": None, "tool_calls": [call],
        })
        self.assertEqual(tool_message["role"], "tool")
        self.assertEqual(tool_message["tool_call_id"], call["id"])
        self.assertEqual(json.loads(tool_message["content"]), payload)

    def test_second_search_uses_first_result_and_preserves_both_results(self):
        question = "Which Strasbourg museum can I visit on Sunday?"
        museum = "Musée Alsacien"
        answer = f"{museum} is open on Sunday from 10:00 to 18:00."
        first_query = "Museums in Strasbourg"
        second_query = f"{museum} Strasbourg Sunday opening hours"
        payloads = [
            {
                "query": first_query,
                "searched_at": "2026-11-13T09:00:00Z",
                "results": [{
                    "title": museum, "url": "https://example.org/museum",
                    "content": "A museum in Strasbourg.",
                }],
            },
            {
                "query": second_query,
                "searched_at": "2026-11-13T09:00:01Z",
                "results": [{
                    "title": "Opening hours", "url": "https://example.org/museum/hours",
                    "content": "Sunday 10:00 to 18:00.",
                }],
            },
        ]
        client = Mock()
        create = client.chat.completions.create
        events = []

        def model_turn(*, messages, **kwargs):
            events.append("model")
            tool_messages = [message for message in messages if message["role"] == "tool"]
            turn = create.call_count
            if turn == 3:
                self.assertNotIn("tool_choice", kwargs)
                self.assertNotIn("tools", kwargs)
            else:
                self.assertEqual(kwargs["tool_choice"], "auto")
            self.assertEqual(
                [json.loads(message["content"]) for message in tool_messages],
                payloads[:turn - 1],
            )
            self.assertEqual(
                [message["tool_call_id"] for message in tool_messages],
                [f"call_{index}" for index in range(1, turn)],
            )
            if turn == 3:
                reply = SimpleNamespace(role="assistant", content=answer, tool_calls=None)
            else:
                query = first_query
                if turn == 2:
                    name = json.loads(tool_messages[0]["content"])["results"][0]["title"]
                    query = f"{name} Strasbourg Sunday opening hours"
                function = {"name": "search_travel_info", "arguments": json.dumps({"query": query})}
                call = {"id": f"call_{turn}", "type": "function", "function": function}
                tool_call = SimpleNamespace(
                    id=call["id"], type=call["type"], function=SimpleNamespace(**function),
                    model_dump=Mock(return_value=call),
                )
                reply = SimpleNamespace(role="assistant", content=None, tool_calls=[tool_call])
            return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

        def search_fixture(*, query, max_results):
            events.append("tool")
            self.assertEqual(max_results, 3)
            return next(payload for payload in payloads if payload["query"] == query)

        create.side_effect = model_turn
        with patch.object(workflow, "search_travel_info", side_effect=search_fixture):
            result = workflow.answer_travel_question_multistep(client, question)

        self.assertEqual(result, answer)
        self.assertEqual(events, ["model", "tool", "model", "tool", "model"])
