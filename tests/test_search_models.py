import unittest
from travel_planner.models import SearchInput , SearchResult , SearchResponse
from pydantic import ValidationError
from datetime import timezone , timedelta , datetime

class TestSearchInput(unittest.TestCase):
    def test_strip_query_and_max_results(self):
        search = SearchInput(query="  StrasbourghMuseum  ")
        self.assertEqual(search.query , "StrasbourghMuseum")
        self.assertEqual(search.max_input , 3)

    def test_reject_blank_query_v1(self):
        with self.assertRaises(ValidationError):
            search = SearchInput(query=" ")
    def test_preserve_spaces_inside_query(self):
        search = SearchInput(query="  Strasbourg   museums  ")

        self.assertEqual(search.query, "Strasbourg   museums")

    def test_accept_query_length_boundaries(self):
        for length in (1 , 1000):
            with self.subTest(length=length):
                query = "a" * length
                search = SearchInput(query = query)
                self.assertEqual(search.query , query)
    def test_strip_query_before_checking_length(self):
        query = "  " + "a" * 1000 + "  "

        search = SearchInput(query=query)

        self.assertEqual(search.query, "a" * 1000)

    def test_reject_blank_query(self):
        for query in (" " , "" , "\t\n"):
            with self.subTest(query = query):
                with self.assertRaises(ValidationError):
                    SearchInput(query=query)

    def test_reject_query_over_max_length(self):
        with self.assertRaises(ValidationError):
            SearchInput(query="a" * 1001)

    def test_reject_non_string_query(self):
        invalid_values = (
            None,
            123,
            3.5,
            True,
            b"museum",
            ["museum"],
            {"query": "museum"},
        )

        for query in invalid_values:
            with self.subTest(query=repr(query)):
                with self.assertRaises(ValidationError):
                    SearchInput(query=query)

    def test_require_query(self):
        with self.assertRaises(ValidationError):
            SearchInput()

    def test_accept_max_results_from_one_to_five(self):
        for max_results in range(1, 6):
            with self.subTest(max_results=max_results):
                search = SearchInput(
                    query="museum",
                    max_input=max_results,
                )

                self.assertEqual(search.max_input, max_results)

    def test_reject_max_results_outside_range(self):
        for max_results in (-1, 0, 6):
            with self.subTest(max_results=max_results):
                with self.assertRaises(ValidationError):
                    SearchInput(
                        query="museum",
                        max_input=max_results,
                    )

    def test_reject_non_integer_max_results(self):
        invalid_values = (
            None,
            "3",
            3.0,
            2.5,
            True,
            False,
            [3],
            {"value": 3},
        )

        for max_results in invalid_values:
            with self.subTest(max_results=repr(max_results)):
                with self.assertRaises(ValidationError):
                    SearchInput.model_validate({
                        "query" : "museum",
                        "max_input" : max_results,
                    })
class TestSearchResult(unittest.TestCase):
    def make_data(self):
        return {
            "title": "Visitor information",
            "url": "https://example.org/visitor-information",
            "content": "Museum opening hours.",
        }

    def test_accept_valid_result(self):
        data = self.make_data()
        result = SearchResult.model_validate(data)
        self.assertEqual(result.title , "Visitor information")
        self.assertEqual(str(result.url) , "https://example.org/visitor-information")
        self.assertEqual(result.content , "Museum opening hours.")

    def test_default_title_to_empty_string(self):
        data = self.make_data()
        del data["title"]
        result = SearchResult.model_validate(data)
        self.assertEqual(result.title , "")

    def test_accept_empty_title(self):
        data = self.make_data()
        data["title"] = ""

        result = SearchResult.model_validate(data)

        self.assertEqual(result.title, "")

    def test_reject_non_string_title(self):
        for title in (123 , False , None):
            with self.subTest(title = title):
                data = self.make_data()
                data["title"] = title

                with self.assertRaises(ValidationError):
                    SearchResult.model_validate(data)

    def test_accept_http_and_https_urls(self):
        for url in (
            "http://example.org/info",
            "https://example.org/info",
        ):
            with self.subTest(url=url):
                data = self.make_data()
                data["url"] = url

                result = SearchResult.model_validate(data)

                self.assertEqual(str(result.url), url)

    def test_reject_invalid_urls(self):
        for url in (
            "",
            "   ",
            "not-a-url",
            "example.org/info",
            "ftp://example.org/info",
            None,
            123,
        ):
            with self.subTest(url=repr(url)):
                data = self.make_data()
                data["url"] = url

                with self.assertRaises(ValidationError):
                    SearchResult.model_validate(data)

    def test_strip_content(self):
        data = self.make_data()
        data["content"] = " \t Museum opening hours. \n "

        result = SearchResult.model_validate(data)

        self.assertEqual(result.content, "Museum opening hours.")

    def test_reject_blank_content(self):
        for content in ("", "   ", "\t\n"):
            with self.subTest(content=repr(content)):
                data = self.make_data()
                data["content"] = content

                with self.assertRaises(ValidationError):
                    SearchResult.model_validate(data)

    def test_accept_content_length_boundaries(self):
        for length in (1, 3000):
            with self.subTest(length=length):
                data = self.make_data()
                data["content"] = "a" * length

                result = SearchResult.model_validate(data)

                self.assertEqual(result.content, "a" * length)

    def test_strip_content_before_checking_length(self):
        data = self.make_data()
        data["content"] = "  " + "a" * 3000 + "  "

        result = SearchResult.model_validate(data)

        self.assertEqual(result.content, "a" * 3000)

    def test_reject_content_over_max_length(self):
        data = self.make_data()
        data["content"] = "a" * 3001

        with self.assertRaises(ValidationError):
            SearchResult.model_validate(data)

    def test_reject_non_string_content(self):
        for content in (
            None,
            123,
            True,
            b"museum",
            ["museum"],
            {"text": "museum"},
        ):
            with self.subTest(content=repr(content)):
                data = self.make_data()
                data["content"] = content

                with self.assertRaises(ValidationError):
                    SearchResult.model_validate(data)

    def test_require_url_and_content(self):
        for field in ("url" , "content"):
            with self.subTest(missing_field = field):
                data = self.make_data()
                del data[field]
                with self.assertRaises(ValidationError):
                    SearchResult.model_validate(data)


class TestSearchResponse(unittest.TestCase):
    def make_data(self):
        return {
            "query": "Strasbourg museums",
            "searched_at": datetime(
                2026, 11, 13, 8, 0,
                tzinfo=timezone.utc,
            ),
            "results": [
                {
                    "title": "Visitor information",
                    "url": "https://example.org/info",
                    "content": "Museum opening hours.",
                }
            ],
        }

    def test_accept_valid_response(self):
        response = SearchResponse.model_validate(self.make_data())
        self.assertEqual(response.query , "Strasbourg museums")
        self.assertEqual(response.searched_at , datetime(2026, 11, 13, 8, 0, tzinfo=timezone.utc))
        self.assertEqual(len(response.results) , 1)
        self.assertIsInstance(response.results[0] , SearchResult)

    def test_accept_empty_results(self):
        data = self.make_data()
        data["results"] = []

        response = SearchResponse.model_validate(data)

        self.assertEqual(response.results, [])

    def test_accept_five_results(self):
        data = self.make_data()
        result = data["results"][0]
        data["results"] = [result.copy() for _ in range(5)]
        response = SearchResponse.model_validate(data)
        self.assertEqual(len(response.results) , 5)

    def test_reject_more_than_five_results(self):
        data = self.make_data()
        result = data["results"][0]
        data["results"] = [result.copy() for _ in range(6)]

        with self.assertRaises(ValidationError):
            SearchResponse.model_validate(data)

    def test_reject_invalid_nested_result(self):
        data = self.make_data()
        data["results"][0]["content"] = "   "

        with self.assertRaises(ValidationError):
            SearchResponse.model_validate(data)

    def test_require_all_fields(self):
        for field in ("query", "searched_at", "results"):
            with self.subTest(missing_field=field):
                data = self.make_data()
                del data[field]

                with self.assertRaises(ValidationError):
                    SearchResponse.model_validate(data)

    def test_accept_query_length_boundaries(self):
        for length in (1, 1000):
            with self.subTest(length=length):
                data = self.make_data()
                data["query"] = "a" * length

                response = SearchResponse.model_validate(data)

                self.assertEqual(response.query, "a" * length)

    def test_reject_invalid_query(self):
        for query in ("", "a" * 1001, None, 123, True):
            with self.subTest(query=repr(query)):
                data = self.make_data()
                data["query"] = query

                with self.assertRaises(ValidationError):
                    SearchResponse.model_validate(data)

    def test_reject_datetime_without_timezone(self):
        data = self.make_data()
        data["searched_at"] = datetime(2026, 11, 13, 15, 0)

        with self.assertRaises(ValidationError):
            SearchResponse.model_validate(data)

    def test_convert_datetime_to_utc(self):
        data = self.make_data()
        original = datetime(
            2026, 11, 13, 15, 0,
            tzinfo=timezone(timedelta(hours=7)),
        )
        data["searched_at"] = original

        response = SearchResponse.model_validate(data)

        self.assertEqual(response.searched_at.hour, 8)
        self.assertEqual(
            response.searched_at.utcoffset(),
            timedelta(0),
        )
        self.assertEqual(
            response.searched_at.timestamp(),
            original.timestamp(),
        )

    def test_accept_iso_datetime_with_timezone(self):
        data = self.make_data()
        data["searched_at"] = "2026-11-13T15:00:00+07:00"

        response = SearchResponse.model_validate(data)

        self.assertEqual(
            response.searched_at,
            datetime(2026, 11, 13, 8, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(
            response.searched_at.utcoffset(),
            timedelta(0),
        )

    def test_reject_invalid_datetime_strings(self):
        for searched_at in (
            "2026-11-13T15:00:00",
            "not-a-date",
        ):
            with self.subTest(searched_at=searched_at):
                data = self.make_data()
                data["searched_at"] = searched_at

                with self.assertRaises(ValidationError):
                    SearchResponse.model_validate(data)

    def test_serialize_datetime_and_url_to_json(self):
        import json
        response = SearchResponse.model_validate(self.make_data())
        output = json.loads(response.model_dump_json())
        self.assertEqual(output["results"][0]["url"], "https://example.org/info")
        serialized_time = datetime.fromisoformat(
            output["searched_at"].replace("Z", "+00:00")
        )
        self.assertEqual(
            serialized_time,
            datetime(2026, 11, 13, 8, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(serialized_time.utcoffset(), timedelta(0))
if __name__ == '__main__':
    unittest.main()
