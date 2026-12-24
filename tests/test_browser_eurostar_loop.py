"""Check the model loop with a deterministic controller and fake model."""

from datetime import date
import json
import unittest
from unittest.mock import Mock

from travel_planner.browser.contracts import BrowserElement, BrowserObservation, PermissionDecision
from travel_planner.browser.controller import SessionState
from travel_planner.browser.eurostar_loop import run_eurostar_search


_LABELS = (
    "origin", "Bruxelles-Midi, Belgique", "destination", "Paris Gare du Nord, France",
    "Date du trajet aller, ouvrir", "mercredi 6 janvier 2027",
    "1 adulte, sélectionner", "Ajouter un adulte", "OK", "Rechercher",
)


class FakeEurostar:
    tab_open = True
    handoff_reason = None

    def __init__(self, *, captcha_after=None):
        self.state = SessionState.ACTIVE
        self.actions = []
        self.captcha_after = captcha_after

    def observe(self, tab_id):
        step = len(self.actions)
        elements = [BrowserElement("private", "textbox", "private@example.org")]
        if step == self.captcha_after:
            self.state = SessionState.HANDED_OFF
            self.handoff_reason = "CAPTCHA"
        if step < len(_LABELS):
            elements.append(BrowserElement("action", "button", _LABELS[step]))
        return BrowserObservation(
            tab_id, "https://www.eurostar.com/fr-fr?private=secret", f"snapshot-{step}", tuple(elements), (),
            ("captcha",) if self.handoff_reason else (),
        )

    def preview_action(self, action):
        return PermissionDecision(action.element_id == "action", "test", "test")

    def act(self, action):
        self.actions.append(action)
        return PermissionDecision(True, "test", "test")

    def eurostar_results_ready(self, _tab_id):
        return len(self.actions) == len(_LABELS)

    def handoff(self):
        self.state = SessionState.HANDED_OFF


class EurostarLoopTests(unittest.TestCase):
    def test_selects_all_steps_and_sends_only_approved_data(self):
        browser = FakeEurostar()

        def decide(messages, timeout):
            request = messages[-1]["content"]
            self.assertNotIn("private", request)
            self.assertNotIn("secret", request)
            self.assertGreater(timeout, 0)
            choice = json.loads(request)["allowed_actions"][0]
            return json.dumps({key: choice[key] for key in ("kind", "element_id")})

        result = run_eurostar_search(browser, "tab", date(2027, 1, 6), decide)
        self.assertEqual((result.status, result.steps, result.model_calls), ("verified", 10, 10))
        self.assertEqual(browser.state, SessionState.HANDED_OFF)

    def test_invalid_proposal_stops_with_no_browser_action(self):
        browser = FakeEurostar()
        ask = Mock(return_value='{"kind":"click","element_id":"private"}')
        result = run_eurostar_search(browser, "tab", date(2027, 1, 6), ask)
        self.assertEqual(result.status, "limit")
        self.assertEqual(result.handoff_reason, "REPEATED_STATE")
        self.assertEqual(browser.actions, [])
        self.assertEqual(ask.call_count, 2)

    def test_captcha_stops_before_model_call(self):
        browser = FakeEurostar(captcha_after=0)
        ask = Mock()
        result = run_eurostar_search(browser, "tab", date(2027, 1, 6), ask)
        self.assertEqual(result.handoff_reason, "CAPTCHA")
        self.assertTrue(browser.tab_open)
        ask.assert_not_called()

    def test_result_hydration_retries_read_only_after_submit(self):
        browser = FakeEurostar()
        browser.eurostar_results_ready = Mock(
            side_effect=(RuntimeError("Page is rendering"), True),
        )

        def decide(messages, _timeout):
            choice = json.loads(messages[-1]["content"])["allowed_actions"][0]
            return json.dumps({key: choice[key] for key in ("kind", "element_id")})

        result = run_eurostar_search(browser, "tab", date(2027, 1, 6), decide)
        self.assertEqual((result.status, result.steps, result.model_calls), ("verified", 10, 10))
        self.assertEqual(browser.eurostar_results_ready.call_count, 2)

    def test_waits_for_next_control_without_calling_model_early(self):
        browser = FakeEurostar()
        observe = browser.observe
        missing_once = True

        def observe_during_render(tab_id):
            nonlocal missing_once
            view = observe(tab_id)
            if len(browser.actions) == 6 and missing_once:
                missing_once = False
                return BrowserObservation(tab_id, view.url, view.snapshot_id, (), ())
            return view

        browser.observe = observe_during_render

        def decide(messages, _timeout):
            choice = json.loads(messages[-1]["content"])["allowed_actions"][0]
            return json.dumps({key: choice[key] for key in ("kind", "element_id")})

        result = run_eurostar_search(browser, "tab", date(2027, 1, 6), decide)
        self.assertEqual((result.status, result.steps, result.model_calls), ("verified", 10, 10))
        self.assertFalse(missing_once)

    def test_resume_rejects_mismatched_form_without_calling_model(self):
        browser = FakeEurostar()
        browser.eurostar_form_matches_goal = Mock(return_value=False)
        ask = Mock()
        result = run_eurostar_search(
            browser, "tab", date(2027, 1, 6), ask, resume_submit=True,
        )
        self.assertEqual(result.handoff_reason, "FORM_DOES_NOT_MATCH_GOAL")
        self.assertEqual(browser.state, SessionState.HANDED_OFF)
        ask.assert_not_called()
