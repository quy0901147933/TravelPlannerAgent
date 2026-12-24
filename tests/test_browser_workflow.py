"""Workflow persistence, replay and repair regression tests."""

from datetime import date, timedelta
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

from pydantic import ValidationError

from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.repair import repair_fixture
from travel_planner.browser.replay import replay_fixture, replay_public_search
from travel_planner.browser.search_loop import BrowserSearchGoal
from travel_planner.browser.workflow import BlaBlaCarWorkflow, load_workflow

from test_browser_integration import FIXTURES, serve

BASELINE = Path("data/browser_workflows/blablacar_bus.v1.json")


class TestWorkflow(unittest.TestCase):
    def setUp(self):
        self.baseline = load_workflow(BASELINE)
        self.goal = BrowserSearchGoal(
            origin="Bruxelles", destination="Lyon", departure=date.today() + timedelta(days=14), adults=2
        )
        self.clean = (FIXTURES / "replay_search.html").read_bytes()
        self.changed = self.clean.replace(
            b'for="adults">Ng\xc6\xb0\xe1\xbb\x9di l\xe1\xbb\x9bn',
            b'for="adults">S\xe1\xbb\x91 ng\xc6\xb0\xe1\xbb\x9di l\xe1\xbb\x9bn',
        )
        self.assertNotEqual(self.clean, self.changed)

    def test_workflow_binds_new_route_date_and_party_without_session_data(self):
        raw = BASELINE.read_text()
        for value in ("cookie", "token", "session", "Bruxelles", "Lyon"):
            self.assertNotIn(value, raw)
        query = parse_qs(urlsplit(self.baseline.search_address(self.goal)).query)
        self.assertEqual(query["tn"], ["Lyon"])
        self.assertEqual(query["db"], [self.goal.departure.isoformat()])
        self.assertEqual(query["seats"], ["2"])
        self.assertEqual(query["p1[ac]"], ["adult"])
        for update in ({"search_url": "https://example.invalid/search"}, {"cookie": "private"}):
            with self.subTest(update=update), self.assertRaises(ValidationError):
                BlaBlaCarWorkflow.model_validate_json(json.dumps(json.loads(raw) | update))

    def test_playwright_replay_checks_changed_route_and_date(self):
        with serve({"/search.html": self.clean}) as (base, requests), BrowserController(headless=True) as controller:
            tab_id = controller.open_fixture(f"{base}/search.html")
            result = replay_fixture(self.baseline, controller, tab_id, self.goal)
            self.assertEqual((result.status, result.model_calls), ("verified", 0))
            fields = {e.label: e.value for e in result.observation.elements}
            self.assertEqual(fields["Điểm đến"], "Lyon")
            self.assertEqual(fields["Ngày đi"], self.goal.departure.isoformat())
            self.assertEqual(fields["Người lớn"], "2")
            self.assertEqual(requests, ["/search.html"])

    def test_replay_rejects_stale_displayed_result_even_after_fields_match(self):
        stale = self.clean.replace(
            'origin + " → " + destination + " · " + departure;'.encode(),
            b'"Bruxelles - Paris";',
        )
        self.assertNotEqual(stale, self.clean)
        with serve({"/search.html": stale}) as (base, _), BrowserController(headless=True) as controller:
            tab_id = controller.open_fixture(f"{base}/search.html")
            report = replay_fixture(self.baseline, controller, tab_id, self.goal)
            self.assertEqual(report.status, "verification_failed")

    def test_v1_fails_new_label_and_v2_must_pass_replay_and_original_fixture(self):
        with (
            serve({"/changed": self.changed, "/old": self.clean}) as (base, _),
            TemporaryDirectory() as output,
            BrowserController(headless=True) as old,
            BrowserController(headless=True) as changed,
        ):
            tab = old.open_fixture(f"{base}/changed")
            self.assertEqual(replay_fixture(self.baseline, old, tab, self.goal).status, "observation_failed")
            self.assertEqual(old.state, SessionState.STOPPED)
            old.close()
            changed_tab = changed.open_fixture(f"{base}/changed")

            def regression(candidate):
                script = """
import sys
from travel_planner.browser.controller import BrowserController
from travel_planner.browser.replay import replay_fixture
from travel_planner.browser.search_loop import BrowserSearchGoal
from travel_planner.browser.workflow import BlaBlaCarWorkflow
workflow = BlaBlaCarWorkflow.model_validate_json(sys.argv[1])
goal = BrowserSearchGoal.model_validate_json(sys.argv[2])
with BrowserController(headless=True) as controller:
    tab_id = controller.open_fixture(sys.argv[3])
    result = replay_fixture(workflow, controller, tab_id, goal)
    sys.exit(0 if result.status == "verified" else 1)
"""
                return subprocess.run(
                    [sys.executable, "-B", "-c", script, candidate.model_dump_json(),
                     self.goal.model_dump_json(), f"{base}/old"],
                    timeout=20, capture_output=True, check=False,
                ).returncode == 0

            result = repair_fixture(
                self.baseline, changed, changed_tab, self.goal,
                lambda *_: '{"label":"Số người lớn"}',
                regression_passes=regression, directory=Path(output),
            )
            self.assertEqual((result.status, result.model_calls), ("published", 1))
            self.assertEqual(self.baseline.version, 1)
            self.assertEqual(load_workflow(result.version_path).fixture_labels["Người lớn"],
                             ("Người lớn", "Số người lớn"))
            self.assertTrue(changed.search_is_confirmed(changed_tab, 2))

    def test_fails_closed_for_wrong_label_or_failed_regression(self):
        with serve({"/changed": self.changed}) as (base, _), TemporaryDirectory() as output:
            for reply in ('{"label":"Thanh toán ngay"}', '{"label":"Số người lớn"}'):
                with self.subTest(reply=reply), BrowserController(headless=True) as controller:
                    tab_id = controller.open_fixture(f"{base}/changed")
                    result = repair_fixture(
                        self.baseline, controller, tab_id, self.goal, lambda *_: reply,
                        regression_passes=lambda _workflow: False, directory=Path(output),
                    )
                    self.assertEqual(controller.state, SessionState.HANDED_OFF)
                    self.assertTrue(controller.tab_open)
                    self.assertEqual((result.status, result.workflow.version), ("handoff", 1))
                    self.assertEqual(list(Path(output).iterdir()), [])

    def test_empty_results_with_controls_unchanged_do_not_trigger_repair(self):
        empty = self.clean.split(b"<article", 1)[0] + self.clean.split(b"</article>")[-1]
        model = Mock(side_effect=AssertionError("Model must not be used"))
        with (
            serve({"/empty": empty}) as (base, _),
            TemporaryDirectory() as output,
            BrowserController(headless=True) as controller,
        ):
            tab_id = controller.open_fixture(f"{base}/empty")
            result = repair_fixture(
                self.baseline, controller, tab_id, self.goal, model,
                regression_passes=lambda _workflow: False, directory=Path(output),
            )
            self.assertEqual((result.status, result.model_calls), ("no_drift", 0))
            model.assert_not_called()

    def test_live_replay_stops_on_redirect_and_never_fetches_second_document(self):
        page = Mock(url="about:blank")
        route = Mock()
        route.request.is_navigation_request.return_value = True
        route.request.frame = page.main_frame
        route.request.method = "GET"
        route.fetch.return_value.status = 302

        def navigate(url, **_kwargs):
            route.request.url = url
            guard = page.context.route.call_args.args[1]
            guard(route)
            second = Mock()
            second.request.is_navigation_request.return_value = True
            second.request.frame = page.main_frame
            second.request.method = "GET"
            second.request.url = "https://example.invalid/"
            guard(second)
            second.abort.assert_called_once()
            second.fetch.assert_not_called()

        page.goto.side_effect = navigate
        result = replay_public_search(page, self.baseline, self.goal)
        self.assertEqual((result.status, result.http_status), ("read_error", 302))
        route.fetch.assert_called_once_with(max_redirects=0, max_retries=0, timeout=15000)
