import logging
import traceback
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

import requests
from tavily.errors import (
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    UsageLimitExceededError,
)

import time
import unittest

from contextlib import nullcontext
from unittest.mock import patch

from travel_planner.integrations import tavily_search as search

from datetime import datetime, timezone
from pydantic import ValidationError


class TestFetchWithRetry(unittest.TestCase):
    def call_tool(self, deadline=122.0):
        return search.fetch_with_retry(
            query="Strasbourg museums",
            max_results=3,
            api_key="fake-key",
            deadline=deadline,
        )

    def test_success_without_retry(self):
        expected = {"results": []}

        with (
            patch.object(search.time, "monotonic", return_value=100.0),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search, "fetch_search_results", return_value=expected
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            result = self.call_tool()

        self.assertEqual(result, expected)
        fetch.assert_called_once_with(
            query="Strasbourg museums",
            max_results=3,
            api_key="fake-key",
            timeout=10.0,
        )
        sleep.assert_not_called()

    def test_temporary_error_then_success(self):
        expected = {"results": []}

        with (
            patch.object(search.time, "monotonic", return_value=100.0),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search,
                "fetch_search_results",
                side_effect=[
                    search.SearchTemporaryError("Temporary failure"),
                    expected,
                ],
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            result = self.call_tool()

        self.assertEqual(result, expected)
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_timeout_then_success(self):
        with (
            patch.object(search.time, "monotonic", return_value=100.0),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search,
                "fetch_search_results",
                side_effect=[
                    search.SearchTimeoutError("Timeout"),
                    {"results": []},
                ],
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            result = self.call_tool()

        self.assertEqual(result, {"results": []})
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_stop_after_two_failures(self):
        failure = search.SearchTemporaryError("Temporary failure")

        with (
            patch.object(search.time, "monotonic", return_value=100.0),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search, "fetch_search_results", side_effect=failure
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            with self.assertRaises(search.SearchTemporaryError) as caught:
                self.call_tool()

        self.assertIs(caught.exception, failure)
        self.assertEqual(fetch.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_non_temporary_errors_are_not_retried(self):
        error_types = (
            search.SearchAuthenticationError,
            search.SearchQuotaError,
            search.SearchResponseDataError,
            search.SearchConfigurationError,
            search.SearchDeadlineExceeded,
            search.SearchToolError,
        )

        for error_type in error_types:
            with self.subTest(error_type=error_type.__name__):
                with (
                    patch.object(
                        search.time, "monotonic", return_value=100.0
                    ),
                    patch.object(
                        search,
                        "enforce_timeout",
                        return_value=nullcontext(),
                    ),
                    patch.object(
                        search,
                        "fetch_search_results",
                        side_effect=error_type("Failure"),
                    ) as fetch,
                    patch.object(search.time, "sleep") as sleep,
                ):
                    with self.assertRaises(error_type):
                        self.call_tool()

                fetch.assert_called_once()
                sleep.assert_not_called()

    def test_expired_deadline_does_not_call_api(self):
        with (
            patch.object(search.time, "monotonic", return_value=122.0),
            patch.object(search, "fetch_search_results") as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            with self.assertRaises(search.SearchDeadlineExceeded):
                self.call_tool()

        fetch.assert_not_called()
        sleep.assert_not_called()

    def test_deadline_expires_after_failure(self):
        with (
            patch.object(
                search.time,
                "monotonic",
                side_effect=[100.0, 122.0],
            ),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search,
                "fetch_search_results",
                side_effect=search.SearchTemporaryError("Failure"),
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            with self.assertRaises(search.SearchDeadlineExceeded):
                self.call_tool()

        fetch.assert_called_once()
        sleep.assert_not_called()

    def test_not_enough_time_to_wait_for_retry(self):
        with (
            patch.object(
                search.time,
                "monotonic",
                side_effect=[100.0, 121.5],
            ),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search,
                "fetch_search_results",
                side_effect=search.SearchTemporaryError("Failure"),
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            with self.assertRaises(search.SearchDeadlineExceeded):
                self.call_tool()

        fetch.assert_called_once()
        sleep.assert_not_called()

    def test_second_attempt_uses_remaining_time(self):
        with (
            patch.object(
                search.time,
                "monotonic",
                side_effect=[100.0, 110.0, 111.0],
            ),
            patch.object(search, "enforce_timeout", return_value=nullcontext()),
            patch.object(
                search,
                "fetch_search_results",
                side_effect=[
                    search.SearchTemporaryError("Failure"),
                    {"results": []},
                ],
            ) as fetch,
            patch.object(search.time, "sleep") as sleep,
        ):
            self.call_tool(deadline=115.0)

        self.assertEqual(fetch.call_count, 2)
        self.assertEqual(fetch.call_args_list[0].kwargs["timeout"], 10.0)
        self.assertEqual(fetch.call_args_list[1].kwargs["timeout"], 4.0)
        sleep.assert_called_once_with(1.0)

@unittest.skipUnless(
    hasattr(search.signal, "setitimer"),
    "Cần môi trường Unix/WSL",
)
class TestEnforceTimeout(unittest.TestCase):
    def test_interrupt_slow_operation(self):
        started = time.monotonic()

        with self.assertRaises(search.SearchTimeoutError):
            with search.enforce_timeout(
                seconds=0.1,
                error_type=search.SearchTimeoutError,
                message="Test timeout",
            ):
                time.sleep(2.0)

        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 1.5)

    def test_success_cancels_timer(self):
        with search.enforce_timeout(
            seconds=0.1,
            error_type=search.SearchTimeoutError,
            message="Test timeout",
        ):
            pass

        # Nếu timer chưa được dọn, lỗi sẽ phát sinh trong lúc này.
        time.sleep(0.2)

    def test_outer_deadline_still_applies(self):
        with self.assertRaises(search.SearchDeadlineExceeded):
            with search.enforce_timeout(
                seconds=0.2,
                error_type=search.SearchDeadlineExceeded,
                message="Total deadline",
            ):
                with search.enforce_timeout(
                    seconds=0.1,
                    error_type=search.SearchTimeoutError,
                    message="Attempt timeout",
                ):
                    pass

                time.sleep(2.0)
class TestSearchTravelInfo(unittest.TestCase):
    def make_item(self, url="https://example.org/info", **changes):
        item = {
            "title": "Visitor information",
            "url": url,
            "content": "Museum opening hours.",
        }
        item.update(changes)
        return item

    def call_tool(self, **changes):
        arguments = {
            "query": "Strasbourg museums",
            "api_key": "fake-key",
        }
        arguments.update(changes)
        return search.search_travel_info(**arguments)

    def test_success_normalizes_input_and_builds_response(self):
        before = datetime.now(timezone.utc)

        with patch.object(
            search,
            "fetch_with_retry",
            return_value={"results": [self.make_item()]},
        ) as fetch:
            response = self.call_tool(
                query="  Strasbourg museums  ",
                api_key="  fake-key  ",
            )

        after = datetime.now(timezone.utc)

        self.assertEqual(response.query, "Strasbourg museums")
        self.assertEqual(len(response.results), 1)
        self.assertEqual(
            str(response.results[0].url),
            "https://example.org/info",
        )
        self.assertLessEqual(before, response.searched_at)
        self.assertLessEqual(response.searched_at, after)
        self.assertEqual(
            response.searched_at.utcoffset().total_seconds(),
            0,
        )

        fetch.assert_called_once()
        arguments = fetch.call_args.kwargs
        self.assertEqual(arguments["query"], "Strasbourg museums")
        self.assertEqual(arguments["max_results"], 3)
        self.assertEqual(arguments["api_key"], "fake-key")

    def test_invalid_input_does_not_call_network(self):
        invalid_inputs = (
            {"query": "   "},
            {"query": 123},
            {"query": "a" * 1001},
            {"max_results": 0},
            {"max_results": 6},
            {"max_results": True},
            {"max_results": "3"},
        )

        for changes in invalid_inputs:
            with self.subTest(changes=changes):
                with patch.object(search, "fetch_with_retry") as fetch:
                    with self.assertRaises(ValidationError):
                        self.call_tool(**changes)

                fetch.assert_not_called()

    def test_missing_key_does_not_call_network(self):
        for key in ("", "   ", None):
            with self.subTest(key=key):
                with patch.object(search, "fetch_with_retry") as fetch:
                    with self.assertRaises(
                        search.SearchConfigurationError
                    ):
                        self.call_tool(api_key=key)

                fetch.assert_not_called()

    def test_empty_results_are_successful(self):
        with patch.object(
            search,
            "fetch_with_retry",
            return_value={"results": []},
        ):
            response = self.call_tool()

        self.assertEqual(response.results, [])

    def test_reject_invalid_response_structure(self):
        for raw_response in (
            None,
            [],
            {},
            {"results": None},
            {"results": "invalid"},
        ):
            with self.subTest(raw_response=raw_response):
                with patch.object(
                    search,
                    "fetch_with_retry",
                    return_value=raw_response,
                ):
                    with self.assertRaises(
                        search.SearchResponseDataError
                    ):
                        self.call_tool()

    def test_filter_duplicates_and_broken_results(self):
        first = self.make_item()
        duplicate = self.make_item(
            url="  https://example.org/info  ",
            title="Duplicate",
        )
        broken = self.make_item(url="ftp://example.org/file")
        missing_title = self.make_item(
            url="https://example.org/second"
        )
        del missing_title["title"]

        with patch.object(
            search,
            "fetch_with_retry",
            return_value={
                "results": [first, broken, duplicate, missing_title]
            },
        ):
            response = self.call_tool()

        self.assertEqual(len(response.results), 2)
        self.assertEqual(
            [str(item.url) for item in response.results],
            [
                "https://example.org/info",
                "https://example.org/second",
            ],
        )
        self.assertEqual(
            response.results[0].title,
            "Visitor information",
        )
        self.assertEqual(response.results[1].title, "")

    def test_truncate_content(self):
        with patch.object(
            search,
            "fetch_with_retry",
            return_value={
                "results": [
                    self.make_item(content="a" * 3001)
                ]
            },
        ):
            response = self.call_tool()

        self.assertEqual(response.results[0].content, "a" * 3000)

    def test_reject_all_broken_results(self):
        with patch.object(
            search,
            "fetch_with_retry",
            return_value={
                "results": [
                    None,
                    {"title": "Missing URL and content"},
                    self.make_item(content="   "),
                ]
            },
        ):
            with self.assertRaises(search.SearchResponseDataError):
                self.call_tool()

    def test_respect_requested_result_limit(self):
        items = [
            self.make_item(url=f"https://example.org/{index}")
            for index in range(5)
        ]

        with patch.object(
            search,
            "fetch_with_retry",
            return_value={"results": items},
        ) as fetch:
            response = self.call_tool(max_results=2)

        self.assertEqual(len(response.results), 2)
        self.assertEqual(
            fetch.call_args.kwargs["max_results"],
            2,
        )

    def test_return_fewer_results_without_extra_search(self):
        with patch.object(
            search,
            "fetch_with_retry",
            return_value={"results": [self.make_item()]},
        ) as fetch:
            response = self.call_tool(max_results=3)

        self.assertEqual(len(response.results), 1)
        fetch.assert_called_once()

    def test_propagate_tool_errors(self):
        error_types = (
            search.SearchAuthenticationError,
            search.SearchQuotaError,
            search.SearchTemporaryError,
            search.SearchTimeoutError,
            search.SearchDeadlineExceeded,
            search.SearchResponseDataError,
        )

        for error_type in error_types:
            with self.subTest(error_type=error_type.__name__):
                failure = error_type("Controlled failure")

                with patch.object(
                    search,
                    "fetch_with_retry",
                    side_effect=failure,
                ) as fetch:
                    with self.assertRaises(error_type) as caught:
                        self.call_tool()

                self.assertIs(caught.exception, failure)
                fetch.assert_called_once()

    def test_record_time_before_network_call(self):
        events = []
        fixed_time = datetime(
            2026, 11, 14, 8, 0, tzinfo=timezone.utc
        )

        def record_time(*args, **kwargs):
            events.append("timestamp")
            return fixed_time

        def fake_fetch(**kwargs):
            events.append("network")
            return {"results": []}

        with (
            patch.object(search, "datetime") as clock,
            patch.object(
                search, "fetch_with_retry", side_effect=fake_fetch
            ),
        ):
            clock.now.side_effect = record_time
            response = self.call_tool()

        self.assertEqual(events, ["timestamp", "network"])
        self.assertEqual(response.searched_at, fixed_time)

    def test_pass_22_second_deadline(self):
        with (
            patch.object(
                search.time, "monotonic", return_value=100.0
            ),
            patch.object(
                search,
                "enforce_timeout",
                return_value=nullcontext(),
            ) as timer,
            patch.object(
                search,
                "fetch_with_retry",
                return_value={"results": []},
            ) as fetch,
        ):
            self.call_tool()

        self.assertEqual(fetch.call_args.kwargs["deadline"], 122.0)
        self.assertEqual(timer.call_args.kwargs["seconds"], 22.0)

    def test_reject_response_finished_after_deadline(self):
        with (
            patch.object(
                search.time,
                "monotonic",
                side_effect=[100.0, 122.1],
            ),
            patch.object(
                search,
                "enforce_timeout",
                return_value=nullcontext(),
            ),
            patch.object(
                search,
                "fetch_with_retry",
                return_value={"results": []},
            ),
        ):
            with self.assertRaises(search.SearchDeadlineExceeded):
                self.call_tool()


class TestTavilySdkErrorMapping(unittest.TestCase):
    def test_sdk_errors_map_to_safe_messages_and_retry_policy(self):
        fake_key = "tvly-fake-key-for-leak-test"
        detail = f"SDK error containing {fake_key}"
        errors = requests.exceptions

        def http_error(status):
            response = requests.Response()
            response.status_code = status
            return errors.HTTPError(detail, response=response)

        cases = [
            ("invalid key", InvalidAPIKeyError(detail),
             search.SearchAuthenticationError,
             "API key không hợp lệ hoặc không có quyền tìm kiếm.", 1),
            ("forbidden", ForbiddenError(detail),
             search.SearchAuthenticationError,
             "API key không hợp lệ hoặc không có quyền tìm kiếm.", 1),
            ("quota", UsageLimitExceededError(detail),
             search.SearchQuotaError,
             "Tavily đã hết quota hoặc bị giới hạn tần suất.", 1),
            ("SDK timeout", TimeoutError(detail),
             search.SearchTimeoutError,
             "Tavily phản hồi quá thời gian chờ.", 2),
            ("transport timeout", errors.Timeout(detail),
             search.SearchTimeoutError,
             "Tavily phản hồi quá thời gian chờ.", 2),
            ("connection", errors.ConnectionError(detail),
             search.SearchTemporaryError,
             "Không thể kết nối tới Tavily.", 2),
            ("invalid JSON", errors.JSONDecodeError(detail, "{", 0),
             search.SearchResponseDataError,
             "Tavily trả về dữ liệu JSON không hợp lệ.", 1),
            ("bad request", BadRequestError(detail),
             search.SearchToolError,
             "Tavily từ chối yêu cầu tìm kiếm.", 1),
            ("HTTP 404", http_error(404), search.SearchToolError,
             "Tavily trả về lỗi HTTP không được retry.", 1),
            ("other transport error", errors.RequestException(detail),
             search.SearchToolError,
             "Yêu cầu tới Tavily thất bại.", 1),
        ]
        cases.extend(
            (f"HTTP {status}", http_error(status), search.SearchTemporaryError,
             "Dịch vụ Tavily tạm thời gặp lỗi.", 2)
            for status in (500, 502, 503, 504)
        )

        for name, sdk_error, expected_type, message, attempts in cases:
            with self.subTest(case=name):
                stdout, stderr = StringIO(), StringIO()
                with (
                    patch.object(search, "TavilyClient") as client,
                    patch.object(search, "enforce_timeout", return_value=nullcontext()),
                    patch.object(search.time, "monotonic", return_value=100.0),
                    patch.object(search.time, "sleep") as sleep,
                    redirect_stdout(stdout),
                    redirect_stderr(stderr),
                    self.assertLogs(level="DEBUG") as logs,
                ):
                    # A marker lets assertLogs capture even when the tool is silent.
                    logging.getLogger().debug("Capturing SDK error handling")
                    sdk_search = client.return_value.search
                    sdk_search.side_effect = sdk_error
                    try:
                        search.fetch_with_retry(
                            query="Strasbourg museums",
                            max_results=3,
                            api_key=fake_key,
                            deadline=122.0,
                        )
                    except search.SearchToolError as error:
                        self.assertIs(type(error), expected_type)
                        self.assertEqual(str(error), message)
                        shown_traceback = traceback.format_exc()
                    else:
                        self.fail("Expected an application error")

                self.assertEqual(sdk_search.call_count, attempts)
                if attempts == 2:
                    sleep.assert_called_once_with(1.0)
                else:
                    sleep.assert_not_called()

                for surface, output in (
                    ("traceback", shown_traceback),
                    ("stdout", stdout.getvalue()),
                    ("stderr", stderr.getvalue()),
                    ("logs", "\n".join(logs.output)),
                ):
                    with self.subTest(surface=surface):
                        self.assertNotIn(fake_key, output)


class TestTavilyHttpIntegration(unittest.TestCase):
    def fake_response(self, body):
        import json

        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps(body).encode("utf-8")
        return response

    def test_http_success_without_results_is_a_data_error(self):
        with patch.object(
            requests.Session, "post",
            return_value=self.fake_response({"query": "museum"}),
        ) as post:
            with self.assertRaises(search.SearchResponseDataError):
                search.search_travel_info("museum", api_key="fake-key")
        post.assert_called_once()

    def test_outer_deadline_interrupts_in_flight_fetch_without_retry(self):
        def slow_response(*args, **kwargs):
            time.sleep(2)

        with patch.object(requests.Session, "post", side_effect=slow_response) as post:
            with self.assertRaises(search.SearchDeadlineExceeded):
                with search.enforce_timeout(
                    seconds=0.1,
                    error_type=search.SearchDeadlineExceeded,
                    message="Outer deadline",
                ):
                    search.fetch_with_retry(
                        query="museum", max_results=3, api_key="fake-key",
                        deadline=time.monotonic() + 22,
                    )
        post.assert_called_once()

    def test_search_success_through_sdk_and_http_boundary(self):
        import json

        url = "https://example.org/museum"
        api_key = "test-key-not-for-output"
        raw = self.fake_response({"results": [{"url": url, "content": " Museum. "}]})
        with patch.object(requests.Session, "post", return_value=raw) as post:
            result = search.search_travel_info("  museum  ", api_key=api_key, max_results=2)
        post.assert_called_once()
        self.assertEqual(post.call_args.args[0], "https://api.tavily.com/search")
        payload = json.loads(post.call_args.kwargs["data"])
        self.assertEqual(payload["query"], "museum")
        self.assertEqual(payload["max_results"], 2)
        self.assertEqual(post.call_args.kwargs["timeout"], 10)
        self.assertEqual(result.query, "museum")
        self.assertEqual(result.searched_at.utcoffset().total_seconds(), 0)
        self.assertEqual(len(result.results), 1)
        self.assertEqual(str(result.results[0].url), url)
        self.assertEqual(result.results[0].content, "Museum.")
        self.assertNotIn(api_key, result.model_dump_json())


if __name__ == "__main__":
    unittest.main()
