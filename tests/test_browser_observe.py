from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import threading
import unittest
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

from travel_planner.browser.contracts import BrowserObservation
from travel_planner.browser.observe import observe_html, observe_page, resolve_target_locator
from travel_planner.browser.sanitizer import (
    observation_to_log_json,
    redact_for_log,
    sanitize_observation_url,
    serialize_observation,
)

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "browser"
SEARCH_HTML_PATH = FIXTURE_DIR / "search.html"
ADVERSARIAL_HTML_PATH = FIXTURE_DIR / "adversarial.html"


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return


def _start_fixture_server() -> tuple[ThreadingHTTPServer, threading.Thread, int]:
    handler = partial(_QuietHandler, directory=str(FIXTURE_DIR))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, port


def _assert_search_observation(
    test: unittest.TestCase,
    bundle,
    *,
    expected_url: str,
) -> None:
    obs = bundle.observation
    test.assertIsInstance(obs, BrowserObservation)
    test.assertEqual(obs.tab_id, "tab-1")
    test.assertEqual(obs.snapshot_id, "snap-1")
    test.assertEqual(obs.url, expected_url)

    # Sensitive fields removed, counts and handoff signals kept
    test.assertEqual(obs.redacted_field_count, 3)
    test.assertEqual(obs.handoff_signals, ("login", "payment", "sensitive_input"))

    # Exactly 10 visible non-sensitive interactive elements on search.html
    test.assertEqual(len(obs.elements), 10)
    by_label = {}
    for element in obs.elements:
        by_label.setdefault(element.label, []).append(element)

    origin = by_label["Điểm đi"][0]
    destination = by_label["Điểm đến"][0]
    dep_date = by_label["Ngày đi"][0]
    ret_date = by_label["Ngày về"][0]
    adults = by_label["Người lớn"][0]
    direct = by_label["Chỉ chuyến thẳng"][0]
    submit_btn = by_label["Tìm chuyến"][0]
    disabled_btn = by_label["Tìm ngày khác"][0]
    choose_btns = by_label["Chọn chuyến"]

    test.assertEqual((origin.role, origin.value, origin.disabled, origin.checked), ("textbox", "Bruxelles", False, None))
    test.assertEqual((destination.role, destination.value, destination.disabled, destination.checked), ("textbox", "Paris", False, None))

    # Departure and return dates must be distinct elements with empty string value (not None)
    test.assertNotEqual(dep_date.element_id, ret_date.element_id)
    test.assertEqual((dep_date.role, dep_date.value), ("textbox", ""))
    test.assertEqual((ret_date.role, ret_date.value), ("textbox", ""))
    test.assertNotEqual(
        bundle.targets[dep_date.element_id].locator_selector,
        bundle.targets[ret_date.element_id].locator_selector,
    )

    test.assertEqual((adults.role, adults.value, adults.disabled, adults.checked), ("spinbutton", "1", False, None))
    test.assertEqual((direct.role, direct.value, direct.disabled, direct.checked), ("checkbox", None, False, True))
    test.assertEqual((submit_btn.role, submit_btn.value, submit_btn.disabled), ("button", None, False))
    test.assertEqual((disabled_btn.role, disabled_btn.value, disabled_btn.disabled), ("button", None, True))

    # Two result cards with distinct prices bound to their own button
    test.assertEqual(len(obs.results), 2)
    card_1, card_2 = obs.results
    test.assertEqual((card_1.result_id, card_1.title, card_1.price_text, card_1.details), ("res-1", "Xe khách mẫu 101", "29 €", "08:00 – 12:15"))
    test.assertEqual((card_2.result_id, card_2.title, card_2.price_text, card_2.details), ("res-2", "Xe khách mẫu 202", "69 €", "10:00 – 14:45"))

    test.assertEqual(len(choose_btns), 2)
    btn_1, btn_2 = choose_btns
    test.assertEqual(btn_1.result_id, "res-1")
    test.assertEqual(btn_2.result_id, "res-2")
    test.assertEqual(card_1.action_element_ids, (btn_1.element_id,))
    test.assertEqual(card_2.action_element_ids, (btn_2.element_id,))
    test.assertNotEqual(
        bundle.targets[btn_1.element_id].locator_selector,
        bundle.targets[btn_2.element_id].locator_selector,
    )

    # No sensitive canary or URL secret may leak in observation, serialized JSON, or target metadata
    serialized = observation_to_log_json(obs)
    for forbidden in (
        "FIXTURE_FAKE_PASSWORD",
        "FIXTURE_FAKE_CARD",
        "FIXTURE_FAKE_CSRF",
        "FAKE_URL_TOKEN",
        "user@example.com",
        "frag_secret",
        "csrf_token",
        "card_number",
    ):
        with test.subTest(forbidden=forbidden):
            test.assertNotIn(forbidden, serialized)
            test.assertNotIn(forbidden, repr(obs))
            test.assertNotIn(forbidden, repr(dict(bundle.targets)))

    # Internal target map must be read-only
    with test.subTest(target_map="immutable"):
        with test.assertRaises(TypeError):
            bundle.targets["el-new"] = bundle.targets[origin.element_id]  # type: ignore[index]


class BrowserObserveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.server, cls.thread, cls.port = _start_fixture_server()
        cls.base_url = f"http://127.0.0.1:{cls.port}"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def test_observe_html_on_loopback_search_fixture(self) -> None:
        noisy_url = f"{self.base_url}/search.html?token=FAKE_URL_TOKEN&email=user@example.com#frag_secret"
        with urlopen(noisy_url, timeout=5) as resp:
            html = resp.read().decode("utf-8")

        bundle = observe_html(html, url=noisy_url, tab_id="tab-1", snapshot_id="snap-1")
        _assert_search_observation(self, bundle, expected_url=f"{self.base_url}/search.html")

    def test_observe_page_with_live_playwright_chromium(self) -> None:
        noisy_url = f"{self.base_url}/search.html?token=FAKE_URL_TOKEN&email=user@example.com#frag_secret"
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.goto(noisy_url, wait_until="domcontentloaded")
                bundle = observe_page(page, tab_id="tab-1", snapshot_id="snap-1")
                _assert_search_observation(self, bundle, expected_url=f"{self.base_url}/search.html")

                # Verify structural XPath locator resolves uniquely to each result card button
                card_1_btn = bundle.targets[bundle.observation.results[0].action_element_ids[0]]
                card_2_btn = bundle.targets[bundle.observation.results[1].action_element_ids[0]]
                self.assertEqual(resolve_target_locator(page, card_1_btn).count(), 1)
                self.assertEqual(resolve_target_locator(page, card_2_btn).count(), 1)
            finally:
                browser.close()

    def test_observe_search_fixture_without_data_testid(self) -> None:
        html = SEARCH_HTML_PATH.read_text(encoding="utf-8")
        stripped_html = re.sub(r'\s+data-testid="[^"]*"', "", html)
        noisy_url = f"{self.base_url}/search.html?token=FAKE_URL_TOKEN#frag_secret"

        bundle = observe_html(stripped_html, url=noisy_url, tab_id="tab-1", snapshot_id="snap-1")
        _assert_search_observation(self, bundle, expected_url=f"{self.base_url}/search.html")

    def test_missing_price_remains_none(self) -> None:
        html = """<!doctype html><html><body><article>
          <h3>Chuyến mẫu 303</h3><p>12:00 – 16:00</p><p>Hết chỗ</p><button>Xem chi tiết</button>
        </article></body></html>"""
        bundle = observe_html(html, url=f"{self.base_url}/empty", tab_id="tab-1", snapshot_id="snap-1")
        self.assertEqual(len(bundle.observation.results), 1)
        card = bundle.observation.results[0]
        self.assertEqual(card.title, "Chuyến mẫu 303")
        self.assertIsNone(card.price_text)
        self.assertEqual(card.details, "12:00 – 16:00 · Hết chỗ")

    def test_hidden_csrf_only_does_not_emit_handoff_signal(self) -> None:
        html = """<!doctype html><html><body><form>
          <input type="hidden" name="csrf_token" value="SECRET_CSRF_123">
          <label for="q">Điểm đi</label><input id="q" type="text" value="Paris">
        </form></body></html>"""
        bundle = observe_html(html, url=f"{self.base_url}/search", tab_id="tab-1", snapshot_id="snap-1")
        self.assertEqual(bundle.observation.redacted_field_count, 1)
        self.assertEqual(bundle.observation.handoff_signals, ())
        self.assertNotIn("SECRET_CSRF_123", observation_to_log_json(bundle.observation))

    def test_adversarial_fixture_filters_otp_and_emits_signals(self) -> None:
        html = ADVERSARIAL_HTML_PATH.read_text(encoding="utf-8")
        bundle = observe_html(
            html,
            url=f"{self.base_url}/adversarial.html",
            tab_id="tab-1",
            snapshot_id="snap-1",
        )
        obs = bundle.observation
        self.assertEqual(obs.redacted_field_count, 1)
        self.assertEqual(obs.handoff_signals, ("2fa", "payment", "sensitive_input"))
        self.assertNotIn("FIXTURE_FAKE_OTP", observation_to_log_json(obs))

    def test_captcha_iframe_emits_captcha_signal(self) -> None:
        html = """<!doctype html><html><body>
          <iframe title="reCAPTCHA challenge" src="https://example.invalid/recaptcha/api2"></iframe>
        </body></html>"""
        bundle = observe_html(html, url=f"{self.base_url}/captcha", tab_id="tab-1", snapshot_id="snap-1")
        self.assertEqual(bundle.observation.handoff_signals, ("captcha",))

    def test_url_sanitization_and_serializer_guard(self) -> None:
        self.assertEqual(
            sanitize_observation_url("https://user:pass@www.blablacar.fr:443/bus/user@mail.com/token=abc?key=1#sec"),
            "https://www.blablacar.fr/bus/[redacted]/[redacted]",
        )
        self.assertEqual(sanitize_observation_url("javascript:alert(1)"), "")
        self.assertEqual(sanitize_observation_url("about:blank"), "about:blank")

        unsafe_obs = BrowserObservation(
            tab_id="tab-1",
            url="https://www.blablacar.fr/search?token=LEAK",
            snapshot_id="snap-1",
            elements=(),
            results=(),
        )
        with self.assertRaises(ValueError):
            serialize_observation(unsafe_obs)

        redacted = redact_for_log("Open https://evil.invalid/a?token=SECRET card=4111-1111-1111-1234 password=xyz")
        self.assertNotIn("SECRET", redacted)
        self.assertNotIn("4111-1111-1111-1234", redacted)
        self.assertNotIn("xyz", redacted)

    def test_log_omits_visible_form_values_and_model_redacts_common_secrets(self) -> None:
        bundle = observe_html(
            '<label for="q">Điểm đi</label><input id="q" value="me@example.com">'
            '<article><h3>Xem phòng</h3><p>token=FAKE_VISIBLE_TOKEN</p></article>',
            url=f"{self.base_url}/person%40example.com/token%3DDEMO",
            tab_id="tab-1",
            snapshot_id="snap-1",
        )
        self.assertTrue(bundle.observation.url.endswith("/[redacted]/[redacted]"))
        serialized = str(serialize_observation(bundle.observation))
        self.assertNotIn("FAKE_VISIBLE_TOKEN", serialized)
        self.assertNotIn("me@example.com", serialized)
        self.assertNotIn("Điểm đi", observation_to_log_json(bundle.observation))
