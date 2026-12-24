import json
import unittest
from unittest.mock import Mock

from travel_planner.browser.blablacar_loop import run_blablacar_form
from travel_planner.browser.controller import BlaBlaCarActionError, SessionState
from travel_planner.browser.decision import ModelUnavailable


class TestBlaBlaCarLoop(unittest.TestCase):
    def _controller(self, step_sequence):
        ctrl = Mock()
        ctrl.state = SessionState.ACTIVE
        ctrl.tab_open = True
        ctrl.handoff_reason = None
        ctrl.blablacar_steps.side_effect = list(step_sequence)
        return ctrl

    def test_pre_steps_use_zero_model_calls_and_groq_stops_at_submit(self):
        orders = [
            ("origin", "destination", "departure_date", "passengers", "submit"),
            ("passengers", "departure_date", "origin", "destination", "submit"),
        ]
        for order in orders:
            with self.subTest(order=order):
                ctrl = self._controller([
                    ("cookies",),
                    ("partner_accommodation",),
                    ("origin", "destination", "departure_date", "passengers"),
                    order[1:4],
                    order[2:4],
                    (order[3],),
                    ("submit",),
                ])
                replies = iter(order)

                def ask(messages, timeout):
                    self.assertNotIn("<form", json.dumps(messages))
                    return json.dumps({"kind": "click", "element_id": next(replies)})

                run = run_blablacar_form(ctrl, "tab", ask=ask, max_calls=9)
                self.assertEqual(run.status, "submitted")
                self.assertEqual(run.model_calls, 5)
                self.assertEqual(run.steps[:2], (("cookies", "python"), ("partner_accommodation", "python")))
                self.assertEqual(tuple(s for s, _ in run.steps[2:]), order)
                self.assertEqual(run.steps[-1], ("submit", "groq"))

    def test_replay_returns_repair_needed_with_zero_model_calls_on_drift(self):
        ctrl = Mock()
        ctrl.state = SessionState.ACTIVE
        ctrl.tab_open = True
        ctrl.handoff_reason = None
        ctrl.blablacar_steps.return_value = ("origin", "destination")
        run = run_blablacar_form(
            ctrl,
            "tab",
            ask=None,
            replay=("passengers", "origin", "destination", "departure_date", "submit"),
        )
        # Speed check: patch monotonic? Wait - bound wait loop is 12s; use a tiny patch for instant test.
        self.assertEqual(run.status, "repair_needed")
        self.assertEqual(run.model_calls, 0)
        self.assertEqual(run.reason, "GUIDE_STEP_UNAVAILABLE")

    def test_model_unavailable_hands_off(self):
        ctrl = self._controller([("origin", "destination")])

        def ask(messages, timeout):
            raise ModelUnavailable("429")

        run = run_blablacar_form(ctrl, "tab", ask=ask, max_calls=9)
        self.assertEqual(run.status, "model_unavailable")
        self.assertEqual(run.model_calls, 1)
        ctrl.handoff.assert_called_once()

    def test_b07_handoff_prevents_calling_model(self):
        ctrl = Mock()
        ctrl.state = SessionState.HANDED_OFF
        ctrl.tab_open = True
        ctrl.handoff_reason = "CAPTCHA"
        ask = Mock()
        run = run_blablacar_form(ctrl, "tab", ask=ask, max_calls=9)
        self.assertEqual(run.status, "handoff")
        self.assertEqual(run.model_calls, 0)
        ask.assert_not_called()

    def test_action_error_preserves_sanitized_code(self):
        ctrl = self._controller([("origin",)])
        ctrl.act_blablacar.side_effect = BlaBlaCarActionError("BLABLACAR_CITY_OPTION_MISSING:origin", "missing")
        run = run_blablacar_form(ctrl, "tab", ask=None)
        self.assertEqual(run.status, "browser_unavailable")
        self.assertEqual(run.reason, "BLABLACAR_CITY_OPTION_MISSING:origin")
        ctrl.handoff.assert_called_once()
