import os
import unittest
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

from travel_planner.browser.contracts import BrowserAction
from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.policy import BrowserPolicy, OriginRule


FIXTURE = Path(__file__).parent / "fixtures" / "browser" / "search.html"


class FixtureHandler(BaseHTTPRequestHandler):
    requests = []

    def do_GET(self):
        self.requests.append(self.path)
        if self.path in ("/redirect", "/blocked"):
            self.send_response(302)
            self.send_header("Location", "/blocked" if self.path == "/redirect" else "/search.html")
            self.end_headers()
            return
        if self.path == "/live":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"""<!doctype html><title>Provider test</title>
                <label for="origin">Destination</label><input id="origin" type="text">
                <button type="button" onclick="this.textContent='Closed'">Reject All</button>
                <button type="button" onclick="location.href='/blocked'">Passagers</button>
                <button type="button">Payer</button>
                <label for="dup1">Ville de d&#233;part</label><input id="dup1" type="text">
                <label for="dup2">Ville de d&#233;part</label><input id="dup2" type="text">
                <script src="/provider.js"></script>""")
            return
        if self.path == "/provider.js":
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.end_headers()
            self.wfile.write(b"document.title += ' loaded'")
            return
        if self.path == "/search.html":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(FIXTURE.read_bytes())
        else:
            self.send_error(404)

    def log_message(self, *_args):
        pass


class TestBrowserController(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        server = ThreadingHTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.addClassCleanup(server.server_close)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        cls.addClassCleanup(thread.join)
        cls.addClassCleanup(server.shutdown)
        cls.port = server.server_port
        cls.url = f"http://127.0.0.1:{server.server_port}/search.html"

    def setUp(self):
        self.controller = BrowserController(headless=os.getenv("BROWSER_TEST_HEADED") != "1")
        self.addCleanup(self.controller.close)

    def test_stop_handoff_and_close(self):
        tab_id = self.controller.open_fixture(self.url)
        self.assertEqual(self.controller.state, SessionState.ACTIVE)
        self.assertEqual(self.controller.read_title(tab_id), "Tra cứu xe khách mẫu")
        with self.assertRaises(RuntimeError):
            self.controller.read_title("unknown")

        self.controller.stop()
        self.assertEqual(self.controller.state, SessionState.STOPPED)
        with self.assertRaises(RuntimeError):
            self.controller.read_title(tab_id)
        self.assertTrue(self.controller.tab_open)

        self.controller.handoff()
        self.assertEqual(self.controller.state, SessionState.HANDED_OFF)
        with self.assertRaises(RuntimeError):
            self.controller.read_title(tab_id)
        self.assertTrue(self.controller.tab_open)

        # Drive the still-live window through the test harness as a user would.
        page = self.controller._page
        page.get_by_role("spinbutton", name="Người lớn").fill("2")
        page.get_by_role("button", name="Tìm chuyến").click()
        self.assertEqual(page.get_by_role("status").inner_text(), "Đã tra cho 2 người lớn")

        self.controller.close()
        self.controller.close()
        self.assertEqual(self.controller.state, SessionState.CLOSED)
        self.assertFalse(self.controller.tab_open)
        self.assertTrue(page.is_closed())

    def test_open_fixture_rejects_non_loopback(self):
        for url in (
            "https://example.invalid/search.html",
            "http://127.0.0.1/search.html",
            "http://127.0.0.1:8080@example.invalid/search.html",
            "file:///tmp/search.html",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                self.controller.open_fixture(url)
        self.assertEqual(self.controller.state, SessionState.NEW)

    def test_failed_open_closes_resources(self):
        with self.assertRaisesRegex(RuntimeError, "FIXTURE_LOAD_FAILED"):
            self.controller.open_fixture(self.url.replace("search.html", "missing.html"))
        self.assertEqual(self.controller.state, SessionState.CLOSED)
        self.assertFalse(self.controller.tab_open)

    def open_provider_fixture(self, path, allowed_paths):
        module = "travel_planner.browser.controller"
        rule = OriginRule.loopback(self.port, allowed_path_prefixes=allowed_paths, exact_paths=True)
        with patch(f"{module}._PROVIDER_ORIGINS", {"blablacar": rule}), patch(
            f"{module}._PROVIDER_URLS", {"blablacar": self.url.replace("/search.html", path)}
        ):
            return self.controller.open_provider("blablacar")

    def test_provider_redirect_never_requests_forbidden_middle_hop(self):
        FixtureHandler.requests.clear()
        self.open_provider_fixture("/redirect", ("/redirect", "/search.html"))
        self.assertEqual(self.controller.load_result.code, "REDIRECT_NOT_ALLOWED")
        self.assertEqual(FixtureHandler.requests, ["/redirect"])
        self.assertTrue(self.controller.tab_open)
        self.assertEqual(self.controller.state, SessionState.HANDED_OFF)

    def test_provider_observe_act_and_handoff(self):
        tab = self.open_provider_fixture("/live", ("/live",))
        self.assertTrue(self.controller.load_result.allowed)
        self.assertEqual(self.controller.read_title(tab), "Provider test loaded")

        snapshot = self.controller.observe(tab)
        element = next(e for e in snapshot.elements if e.label == "Destination")
        fill = BrowserAction(tab, snapshot.snapshot_id, "fill", element.element_id, "Bruxelles")
        wrong_tab = BrowserAction("wrong", snapshot.snapshot_id, "fill", element.element_id, "Paris")
        self.assertFalse(self.controller.act(wrong_tab).allowed)
        self.assertTrue(self.controller.act(fill).allowed)
        self.assertFalse(self.controller.act(fill).allowed)

        snapshot = self.controller.observe(tab)
        self.assertEqual(next(e for e in snapshot.elements if e.label == "Destination").value, "Bruxelles")
        for label, kind in (("Ville de départ", "fill"), ("Payer", "click")):
            element = next(e for e in snapshot.elements if e.label == label)
            action = BrowserAction(tab, snapshot.snapshot_id, kind, element.element_id,
                                   "Paris" if kind == "fill" else None)
            self.assertFalse(self.controller.act(action).allowed)
        reject = next(e for e in snapshot.elements if e.label == "Reject All")
        self.assertTrue(self.controller.act(BrowserAction(
            tab, snapshot.snapshot_id, "click", reject.element_id
        )).allowed)

        self.controller.stop()
        self.controller.handoff()
        self.assertTrue(self.controller.tab_open)
        with self.assertRaises(RuntimeError):
            self.controller.observe(tab)
        self.controller.return_control(tab)
        snapshot = self.controller.observe(tab)
        self.assertIn("Closed", [element.label for element in snapshot.elements])

        FixtureHandler.requests.clear()
        element = next(e for e in snapshot.elements if e.label == "Passagers")
        self.assertFalse(self.controller.act(BrowserAction(
            tab, snapshot.snapshot_id, "click", element.element_id
        )).allowed)
        self.assertNotIn("/blocked", FixtureHandler.requests)
        self.controller.handoff()
        self.controller._page.goto(self.url)
        with self.assertRaises(RuntimeError):
            self.controller.return_control(tab)
        self.controller.close()
        self.assertFalse(self.controller.tab_open)

    def test_accor_rejects_untrusted_hotel_url_before_opening_browser(self):
        with self.assertRaises(ValueError):
            self.controller.open_provider("accor", hotel_url="https://all.accor.com.example.org/hotel/1937/index.en.shtml")
        self.assertEqual(self.controller.state, SessionState.NEW)

    def test_provider_captcha_handoff_requires_clear_page_and_explicit_return(self):
        tab = self.open_provider_fixture("/live", ("/live",))
        page = self.controller._page
        page.evaluate("document.body.innerHTML = '<iframe title=CAPTCHA hidden></iframe>'")
        self.assertNotIn("captcha", self.controller.observe(tab).handoff_signals)
        page.evaluate("document.querySelector('iframe').hidden = false")
        view = self.controller.observe(tab)
        self.assertEqual(self.controller.handoff_reason, "CAPTCHA")
        self.assertFalse(view.elements)
        self.assertTrue(self.controller.tab_open)
        with self.assertRaises(RuntimeError):
            self.controller.return_control(tab)
        page.evaluate("document.querySelector('iframe').remove()")
        self.controller.return_control(tab)
        self.assertEqual(self.controller.state, SessionState.ACTIVE)

    def test_provider_paused_session_handoff_is_terminal(self):
        tab = self.open_provider_fixture("/live", ("/live",))
        self.controller._page.evaluate(
            "document.body.innerHTML = '<h1>Your session is temporarily paused</h1>'"
        )
        self.assertFalse(self.controller.observe(tab).elements)
        self.assertEqual(self.controller.handoff_reason, "SESSION_PAUSED")
        self.assertTrue(self.controller.tab_open)
        with self.assertRaises(RuntimeError):
            self.controller.return_control(tab)

    def test_cdp_search_allows_one_exact_main_frame_request(self):
        controller = self.controller
        controller._eurostar_departure = date(2027, 1, 6)
        controller._policy = BrowserPolicy(allowed_origins=(
            OriginRule(host="www.eurostar.com", allowed_path_prefixes=("/search/fr-fr",)),
        ))
        session = Mock()
        controller._cdp_session = session
        controller._cdp_main_frame = "main"
        controller._cdp_search_armed = True
        url = ("https://www.eurostar.com/search/fr-fr"
               "?adult=2&origin=8814001&destination=8727100&outbound=2027-01-06")
        request_params = {"requestId": "request"}

        def send(address, *, frame="main", method="GET"):
            controller._guard_cdp_document({
                **request_params, "frameId": frame, "request": {"method": method, "url": address},
            })

        for address, frame, method in (
            (url.replace("adult=2", "adult=1"), "main", "GET"),
            (url.replace("2027-01-06", "2027-01-07"), "main", "GET"),
            (url.replace("www.eurostar.com", "other.example"), "main", "GET"),
            (url + "&adult=2", "main", "GET"),
            (url, "iframe", "GET"),
            (url, "main", "POST"),
        ):
            with self.subTest(address=address, frame=frame, method=method):
                send(address, frame=frame, method=method)
                session.send.assert_called_with(
                    "Fetch.failRequest", {**request_params, "errorReason": "BlockedByClient"},
                )
                self.assertTrue(controller._cdp_search_armed)

        send(url)
        session.send.assert_called_with("Fetch.continueRequest", request_params)
        self.assertFalse(controller._cdp_search_armed)
        send(url)
        session.send.assert_called_with(
            "Fetch.failRequest", {**request_params, "errorReason": "BlockedByClient"},
        )
