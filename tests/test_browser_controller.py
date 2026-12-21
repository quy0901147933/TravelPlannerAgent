import os
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from playwright.sync_api import Error as PlaywrightError

from travel_planner.browser.controller import BrowserController, SessionState


FIXTURE = Path(__file__).parent / "fixtures" / "browser" / "search.html"


class FixtureHandler(BaseHTTPRequestHandler):
    def do_GET(self):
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
        with self.assertRaisesRegex(PlaywrightError, "net::ERR_FAILED"):
            self.controller.open_fixture(self.url.replace("search.html", "missing.html"))
        self.assertEqual(self.controller.state, SessionState.CLOSED)
        self.assertFalse(self.controller.tab_open)
