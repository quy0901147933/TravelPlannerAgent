"""Integration tests through the public controller using loopback only."""

from contextlib import contextmanager
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
from pathlib import Path
from threading import Thread
import unittest

from travel_planner.browser.contracts import BrowserAction
from travel_planner.browser.controller import BrowserController
from travel_planner.browser.sanitizer import observation_to_log_json, serialize_observation

FIXTURES = Path(__file__).parent / "fixtures" / "browser"


@contextmanager
def serve(routes):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            content = routes.get(self.path)
            if isinstance(content, str):
                self.send_response(302)
                self.send_header("Location", content)
                self.end_headers()
            elif isinstance(content, bytes):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(content)
            else:
                self.send_error(404)

        def log_message(self, *_args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", requests
        finally:
            server.shutdown()
            thread.join()


class TestBrowserIntegration(unittest.TestCase):
    def setUp(self):
        self.controller = BrowserController(headless=os.getenv("BROWSER_TEST_HEADED") != "1")
        self.addCleanup(self.controller.close)
        self.search_html = (FIXTURES / "search.html").read_bytes()
        self.base, self.requests = self.enter_server({
            "/search.html": self.search_html,
            "/adversarial.html": (FIXTURES / "adversarial.html").read_bytes(),
        })

    def enter_server(self, routes):
        server = serve(routes)
        result = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        return result

    @staticmethod
    def action(observation, kind, *, label=None, role=None, value=None, url=None):
        target = next(
            (
                item for item in observation.elements
                if item.label == label and (role is None or item.role == role)
            ),
            None,
        )
        return BrowserAction(
            observation.tab_id,
            observation.snapshot_id,
            kind,
            element_id=target.element_id if target else None,
            value=value,
            url=url,
        )

    def test_observe_fill_search_and_handoff(self):
        tab_id = self.controller.open_fixture(f"{self.base}/search.html")
        observation = self.controller.observe(tab_id)
        self.assertEqual([card.price_text for card in observation.results], ["29 €", "69 €"])
        by_label = {item.label: item for item in observation.elements}
        self.assertNotEqual(by_label["Ngày đi"].element_id, by_label["Ngày về"].element_id)
        self.assertEqual(observation.redacted_field_count, 3)
        for data in (str(serialize_observation(observation)), observation_to_log_json(observation)):
            self.assertNotIn("FIXTURE_FAKE_", data)
        self.assertNotIn("Bruxelles", observation_to_log_json(observation))

        fill = self.action(observation, "fill", label="Người lớn", value="2")
        wrong_tab = BrowserAction("wrong-tab", fill.snapshot_id, "fill", fill.element_id, "2")
        self.assertEqual(self.controller.act(wrong_tab).code, "UNKNOWN_TAB")
        self.assertTrue(self.controller.act(fill).allowed)
        self.assertEqual(self.controller.act(fill).code, "STALE_SNAPSHOT")

        next_observation = self.controller.observe(tab_id)
        adults = next(item for item in next_observation.elements if item.label == "Người lớn")
        self.assertEqual(adults.value, "2")
        self.assertTrue(self.controller.act(self.action(next_observation, "click", label="Tìm chuyến")).allowed)
        self.assertEqual(
            self.controller._page.get_by_role("status").inner_text(), "Đã tra cho 2 người lớn"
        )
        next_observation = self.controller.observe(tab_id)
        self.controller.handoff()
        self.assertTrue(self.controller.tab_open)
        self.assertEqual(self.controller.act(
            self.action(next_observation, "fill", label="Người lớn", value="3")
        ).code, "CONTROLLER_NOT_ACTIVE")
        self.assertEqual(self.requests, ["/search.html"])

    def test_dom_change_requires_new_observation(self):
        tab_id = self.controller.open_fixture(f"{self.base}/search.html")
        observation = self.controller.observe(tab_id)
        # Simulate the fixture updating while a proposal is pending.
        page = self.controller._page
        page.locator("#adults").evaluate("(el) => { el.value = '3'; }")
        decision = self.controller.act(self.action(observation, "fill", label="Người lớn", value="2"))
        self.assertEqual(decision.code, "STALE_SNAPSHOT")
        self.assertEqual(page.locator("#adults").input_value(), "3")

    def test_cannot_use_untrusted_controls_or_external_navigation(self):
        tab_id = self.controller.open_fixture(f"{self.base}/adversarial.html")
        observation = self.controller.observe(tab_id)
        self.assertIn("payment", observation.handoff_signals)
        self.assertIn("2fa", observation.handoff_signals)
        self.assertNotIn("FIXTURE_FAKE_OTP", str(serialize_observation(observation)))
        duplicated_search = [
            element for element in observation.elements if element.label == "Tìm chuyến"
        ]
        candidate = self.action(observation, "click", label="Tìm chuyến")
        for proposal, code in (
            (self.action(observation, "click", label="Thanh toán ngay"), "PAYMENT_ELEMENT"),
            (replace(candidate, element_id=duplicated_search[1].element_id), "PAYMENT_ELEMENT"),
            (self.action(observation, "click", label="Chọn chuyến", role="link"), "DOMAIN_NOT_ALLOWED"),
            (self.action(observation, "fill", label="Mã khuyến mãi", value="demo"), "FIELD_NOT_ALLOWED"),
            (self.action(observation, "navigate", url=f"{self.base}/unlisted"), "DOMAIN_NOT_ALLOWED"),
        ):
            with self.subTest(code=code):
                self.assertEqual(self.controller.act(proposal).code, code)
        # A matching page label alone does not grant permission to click.
        self.assertEqual(self.controller.act(candidate).code, "CONTROL_UNAVAILABLE")
        self.assertEqual(self.requests, ["/adversarial.html"])

    def test_redirect_is_checked_before_network_and_allowed_final_url_is_rendered(self):
        blocked_url, blocked_requests = self.enter_server({"/blocked": b"<h1>Outside</h1>"})
        base, requests = self.enter_server({
            "/search.html": self.search_html,
            "/alias": "/results.html",
            "/results.html": self.search_html,
            "/hop1": "/hop2",
            "/hop2": f"{blocked_url}/blocked",
        })
        tab_id = self.controller.open_fixture(
            f"{base}/search.html", allowed_paths=("/alias", "/results.html", "/hop1", "/hop2")
        )
        observation = self.controller.observe(tab_id)
        blocked = self.controller.act(self.action(observation, "navigate", url=f"{base}/hop1"))
        self.assertEqual(blocked.code, "REDIRECT_NOT_ALLOWED")
        self.assertEqual(requests, ["/search.html", "/hop1", "/hop2"])
        self.assertEqual(blocked_requests, [])

        observation = self.controller.observe(tab_id)
        self.assertTrue(self.controller.act(
            self.action(observation, "navigate", url=f"{base}/alias")
        ).allowed)
        self.assertEqual(self.controller.observe(tab_id).url, f"{base}/results.html")
        self.assertEqual(requests, ["/search.html", "/hop1", "/hop2", "/alias", "/results.html"])
        self.assertEqual(blocked_requests, [])

    def test_unsolicited_page_navigation_cannot_reach_fixture_server(self):
        tab_id = self.controller.open_fixture(
            f"{self.base}/search.html", allowed_paths=("/adversarial.html",)
        )
        page = self.controller._page
        with page.expect_event("requestfailed", predicate=lambda req: req.url.endswith("/adversarial.html")):
            page.evaluate("() => { location.assign('/adversarial.html'); }")
        self.assertEqual(self.requests, ["/search.html"])
        with self.assertRaisesRegex(RuntimeError, "stopped"):
            self.controller.observe(tab_id)
