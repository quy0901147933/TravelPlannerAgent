from datetime import date, timedelta
import json
from unittest import TestCase
from unittest.mock import Mock, patch

from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.search_loop import BrowserSearchGoal, run_fixture_search
from travel_planner.integrations.groq_browser import GroqBrowserDecider

from test_browser_integration import FIXTURES, serve


def choose_first(messages, timeout):
    assert timeout > 0
    payload = json.loads(messages[-1]["content"])
    action = payload["allowed_actions"][0]
    return json.dumps({key: action[key] for key in ("kind", "element_id")})


class TestSearchLoop(TestCase):
    def setUp(self):
        full_html = (FIXTURES / "search.html").read_bytes()
        first, rest = full_html.split(b'<section aria-labelledby="privacy-title">', 1)
        self.clean = first + rest.split(b"</section>", 1)[1]
        self.goal = BrowserSearchGoal(
            origin="Bruxelles", destination="Paris", departure=date.today() + timedelta(days=1), adults=2
        )

    def run_page(self, html, model=choose_first, *, headless=True, **kwargs):
        server = serve({"/search.html": html})
        base, _ = server.__enter__()
        self.addCleanup(server.__exit__, None, None, None)
        controller = BrowserController(headless=headless)
        self.addCleanup(controller.close)
        tab_id = controller.open_fixture(f"{base}/search.html")
        return controller, tab_id, run_fixture_search(controller, tab_id, self.goal, model, **kwargs)

    def test_groq_adapter_and_verified_click(self):
        client = Mock()

        def respond(**kwargs):
            self.assertEqual(kwargs["response_format"], {"type": "json_object"})
            self.assertNotIn("tools", kwargs)
            message = Mock(content=choose_first(kwargs["messages"], 1), tool_calls=None)
            return Mock(
                choices=[Mock(finish_reason="stop", message=message)],
                usage=Mock(prompt_tokens=20, completion_tokens=5),
            )

        create = client.with_options.return_value.chat.completions.create
        create.side_effect = respond
        decider = GroqBrowserDecider(client)
        controller, tab_id, result = self.run_page(self.clean, decider)
        self.assertEqual((decider.prompt_tokens, decider.completion_tokens), (60, 15))
        self.assertEqual((result.status, result.steps, result.model_calls), ("verified", 3, 3))
        self.assertEqual(create.call_count, 3)
        self.assertEqual(client.with_options.call_args.kwargs["max_retries"], 0)
        self.assertTrue(controller.search_is_confirmed(tab_id, 2))

    def test_invalid_element_type_action_extra_and_duplicate_keys(self):
        cases = (
            '{"kind":"fill","element_id":"does-not-exist"}',
            '{"kind":"fill","element_id":123}',
            '{"kind":"navigate","element_id":"el-1"}',
            '{"kind":"fill","element_id":"el-1","value":"override"}',
            '{"kind":"click","kind":"fill","element_id":"el-1"}',
        )
        with serve({"/search.html": self.clean}) as (base, _):
            for raw in cases:
                with self.subTest(raw=raw), BrowserController(headless=True) as controller:
                    tab_id = controller.open_fixture(f"{base}/search.html")
                    result = run_fixture_search(controller, tab_id, self.goal, lambda *_: raw)
                    self.assertEqual((result.status, result.steps), ("invalid_proposal", 0))
                    self.assertEqual(controller.state, SessionState.STOPPED)

    def test_failed_party_size_write_prevents_search(self):
        html = self.clean.replace(
            b"</script>",
            b"""document.querySelector("#adults").addEventListener("input", (ev) => {
                ev.target.value = "1";
            });</script>""",
        )
        attempted = []

        def observe_proposals(messages, timeout):
            payload = json.loads(messages[-1]["content"])
            attempted.extend(action["kind"] for action in payload["allowed_actions"])
            return choose_first(messages, timeout)

        _, _, result = self.run_page(html, observe_proposals)
        self.assertEqual(result.status, "verification_failed")
        self.assertNotIn("click", attempted)
        self.assertEqual(next(el.value for el in result.observation.elements if el.label == "Người lớn"), "1")

    def test_step_limit(self):
        _, _, result = self.run_page(self.clean, max_steps=1)
        self.assertEqual((result.status, result.steps), ("step_limit", 1))

    def test_repeated_search_state_stops(self):
        # Filling the date clears the guest count, filling it back clears the date.
        html = self.clean.replace(
            b"</script>",
            b"""const d = document.querySelector("#departure-date");
            const a = document.querySelector("#adults");
            d.addEventListener("input", () => { a.value = "3"; });
            a.addEventListener("input", () => { d.value = ""; a.value = "1"; });
            </script>""",
        )
        # The value being verified must stick, while a dependent field moves back.
        html = html.replace(b'd.value = ""; a.value = "1";', b'd.value = "";')
        start = html.replace(b'max="9" value="1"', b'max="9" value="2"')
        _, _, result = self.run_page(start)
        self.assertEqual((result.status, result.steps), ("repeated_state", 2))

    def test_model_result_after_deadline_is_never_executed(self):
        with patch("travel_planner.browser.search_loop.monotonic", side_effect=[0, 0, 0, 5]):
            controller, _, result = self.run_page(self.clean, timeout=1)
        self.assertEqual((result.status, result.steps), ("timeout", 0))
        self.assertEqual(controller.state, SessionState.STOPPED)

    def test_captcha_login_otp_and_sensitive_handoff_before_any_model_call(self):
        fixtures = (
            ("captcha", b'<iframe title="CAPTCHA"></iframe>'),
            ("login", b'<input type="password" value="FIXTURE_SECRET">'),
            ("2fa", b'<input autocomplete="one-time-code" value="FIXTURE_SECRET">'),
            ("sensitive_input", b'<input type="email" value="private@example.invalid">'),
        )
        model = Mock(side_effect=AssertionError("Model should not be called"))
        with serve({f"/{reason}": self.clean.replace(b"</main>", extra + b"</main>")
                    for reason, extra in fixtures}) as (base, _):
            for reason, _ in fixtures:
                with self.subTest(reason=reason), BrowserController(headless=True) as controller:
                    tab_id = controller.open_fixture(f"{base}/{reason}")
                    result = run_fixture_search(controller, tab_id, self.goal, model)
                    self.assertEqual((result.status, result.steps, result.model_calls), ("handoff", 0, 0))
                    self.assertEqual(result.handoff.reason, reason)
                    self.assertTrue(result.handoff.screenshot_png.startswith(b"\x89PNG"))
                    self.assertNotIn("FIXTURE_SECRET", repr(result))
                    self.assertTrue(controller.tab_open)
                    with self.assertRaises(RuntimeError):
                        controller.observe(tab_id)
                    # Use the test harness to represent user completion.
                    controller._page.locator("main > iframe, main > input").evaluate("(el) => el.remove()")
                    controller.return_control(tab_id)
                    resumed = run_fixture_search(controller, tab_id, self.goal, choose_first)
                    self.assertEqual(resumed.status, "verified")
        model.assert_not_called()

    def test_payment_ends_agent_session(self):
        extra = b'<button type="button">Thanh to\xc3\xa1n ngay</button>'
        html = self.clean.replace(b"</main>", extra + b"</main>")
        controller, tab_id, result = self.run_page(html, Mock())
        self.assertEqual((result.status, result.model_calls), ("payment", 0))
        self.assertTrue(result.handoff.terminal)
        self.assertTrue(controller.tab_open)
        with self.assertRaises(RuntimeError):
            controller.return_control(tab_id)
