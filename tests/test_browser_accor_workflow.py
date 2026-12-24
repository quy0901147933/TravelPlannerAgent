from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from travel_planner.browser.accor import build_accor_search
from travel_planner.browser.accor_controls import matches_search
from travel_planner.browser.accor_loop import AccorRun, run_accor_form
from travel_planner.browser.accor_workflow import run_accor_b19
from travel_planner.research_models import ResearchSource, StayCandidate
from travel_planner.browser.accor_results import ROOM, parse_conditions, parse_rate, room_list_status
from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.guide_storage import (
    AccorGuide, AccorStep, load_accor_guide, save_accor_guide,
)


class AccorWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.goal = build_accor_search(
            "https://all.accor.com/hotel/1937/index.en.shtml",
            check_in=date(2031, 1, 7), check_out=date(2031, 1, 9), adults=2, rooms=1,
        )
        self.steps = ("party", "check_in", "check_out", "submit")

    def test_exact_navigation_request_and_same_document_basket(self):
        url = self.goal.booking_url
        self.assertTrue(matches_search(url + "&token=opaque", self.goal))
        self.assertFalse(matches_search(url + "&basketId=opaque", self.goal))
        self.assertTrue(matches_search(url + "&basketId=opaque", self.goal, loaded=True))
        for bad in (
            url.replace("/1937?", "/1234?"), url.replace("nights=2", "nights=3"),
            url.replace("compositions=2", "compositions=1"),
            url + "&nights=2", url + "&token=x&token=y", url + "&redirect=https://example.com",
            url + "#x", url.replace("snu=false", "snu=true"),
        ):
            with self.subTest(bad=bad):
                self.assertFalse(matches_search(bad, self.goal))

    def test_cdp_allows_one_matching_main_frame_submit(self):
        controller = BrowserController()
        controller._accor_goal = self.goal
        controller._cdp_session = session = Mock()
        controller._cdp_main_frame = "main"
        controller._cdp_search_armed = True

        def submit(frame, url, method="GET"):
            controller._guard_cdp_document({
                "frameId": frame, "requestId": "request", "request": {"method": method, "url": url},
            })
            return session.send.call_args.args[0]

        url = self.goal.booking_url
        self.assertEqual(submit("other", url), "Fetch.failRequest")
        self.assertEqual(submit("main", url, "POST"), "Fetch.failRequest")
        self.assertEqual(submit("main", url + "&basketId=x"), "Fetch.failRequest")
        self.assertEqual(submit("main", url), "Fetch.continueRequest")
        self.assertEqual(submit("main", url), "Fetch.failRequest")

    def test_incomplete_room_list_is_not_sold_out(self):
        for text in ("", "Loading rooms", "Unable to load rooms"):
            self.assertEqual(room_list_status(text, has_cards=False), "results_unverified")
        self.assertEqual(room_list_status("No rooms available.", has_cards=False), "sold_out")
        self.assertEqual(room_list_status("Rooms available", has_cards=True), "no_matching_room")

    def test_rate_separates_public_member_and_details(self):
        body = "ADVANCE SAVER RATE\nNon-refundable\nMember rate\n€261.81\nPublic rate €274,42\n2 nights\n2 adults"
        rate = parse_rate(body, adults=2, nights=2)
        self.assertIsNotNone(rate)
        self.assertEqual(str(rate.public), "274.42")
        self.assertEqual(str(rate.member), "261.81")
        self.assertIsNone(parse_rate(body.replace("Public rate", "Public rate from"), adults=2, nights=2))
        self.assertIsNone(parse_rate(body, adults=1, nights=2))
        details = f"Hotel\n{ROOM}\n{rate.name}\nTotal\nIncluded: €12.61\n€274.42€261.81\n" \
                  "Breakdown of taxes and fees\nTaxes and fees included\nTariff sale terms\nOther"
        total, fees = parse_conditions(details, hotel="Hotel", rate=rate)
        self.assertEqual(total, rate.public)
        self.assertEqual(fees, ("Taxes and fees included",))
        self.assertIsNone(parse_conditions(details, hotel="Wrong", rate=rate)[0])

    def test_guide_validates_and_writes_one_complete_version(self):
        guide = AccorGuide(version=1, steps=tuple(
            AccorStep(action=step, learned_by="groq") for step in self.steps
        ))
        with TemporaryDirectory() as directory:
            root = Path(directory)

            def write():
                try:
                    save_accor_guide(guide, root=root)
                except FileExistsError:
                    return False
                return True

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(lambda _: write(), range(2))), [False, True])
            self.assertEqual(load_accor_guide(root=root), guide)
            file = root / "accor" / "workflow_v1.json"
            file.write_text('{"provider":"eurostar"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                load_accor_guide(root=root)

    def test_model_order_recorded_and_replay_uses_no_model(self):
        for replay in (None, self.steps):
            with self.subTest(replay=replay):
                controller = Mock()
                controller.state = SessionState.ACTIVE
                controller.handoff_reason = None
                controller.accor_steps.side_effect = [
                    ("check_in", "party"), ("check_in",), ("check_out",), ("submit",),
                ]
                replies = iter(self.steps)

                def ask(messages, timeout):
                    return json.dumps({"kind": "click", "element_id": next(replies)})

                run = run_accor_form(controller, "tab", ask=ask if replay is None else None, replay=replay)
                self.assertEqual(run.status, "submitted")
                self.assertEqual(tuple(step for step, _ in run.steps), self.steps)
                self.assertEqual(run.model_calls, 4 if replay is None else 0)

    def test_repair_publishes_only_after_both_regression_checks(self):
        initial = AccorGuide(version=1, steps=tuple(
            AccorStep(action=step, learned_by="groq") for step in self.steps
        ))
        new_order = ("check_in", "party", "check_out", "submit")
        candidate = StayCandidate(name="Hotel", source=ResearchSource(
            source_id="fixture", url=self.goal.property_url, searched_at=datetime.now(timezone.utc),
        ))
        offer = {"status": "verified", "hotel": "Hotel", "public_total": "100.00",
                 "fee_details": ("Taxes and fees included",)}
        with TemporaryDirectory() as directory:
            root = Path(directory)
            save_accor_guide(initial, root=root)
            with (
                patch("travel_planner.browser.accor_workflow.BrowserController") as controller_type,
                patch("travel_planner.browser.accor_workflow.run_accor_form") as run,
            ):
                controller = controller_type.return_value.__enter__.return_value
                controller.state = SessionState.ACTIVE
                controller.tab_open = True
                controller.probe_accor_reopen.return_value = "search_verified"
                controller.accor_detail_matches.return_value = True
                controller.read_accor_offer.return_value = offer
                run.return_value = AccorRun("submitted", tuple((x, "groq") for x in new_order), 4, 1)
                kwargs = dict(
                    check_in=self.goal.check_in, check_out=self.goal.check_out, adults=2, rooms=1,
                    mode="repair", ask=Mock(), guide_root=root,
                )
                failed = run_accor_b19("local", candidate, **kwargs, repair_regression=lambda _: (True, False))
                self.assertEqual(failed["status"], "repair_regression_failed")
                self.assertEqual(load_accor_guide(root=root), initial)
                passed = run_accor_b19("local", candidate, **kwargs, repair_regression=lambda _: (True, True))
                self.assertEqual(passed["guide_version"], 2)
                self.assertEqual(load_accor_guide(root=root, version=1), initial)
                self.assertEqual(tuple(step.action for step in load_accor_guide(root=root).steps), new_order)

    def test_drift_hands_off_without_relearning(self):
        controller = Mock()
        controller.state = SessionState.ACTIVE
        controller.handoff_reason = None
        controller.accor_steps.return_value = ("party",)
        with patch("travel_planner.browser.accor_loop.monotonic", side_effect=(0, 0, 13, 13)):
            result = run_accor_form(controller, "tab", replay=("check_in", "party", "submit"))
        self.assertEqual(result.status, "repair_needed")
        self.assertEqual(result.model_calls, 0)
        controller.act_accor.assert_not_called()
        controller.handoff.assert_called_once()

    def test_blocked_tab_does_not_call_model(self):
        controller = Mock()
        controller.state = SessionState.HANDED_OFF
        controller.handoff_reason = "CAPTCHA"
        ask = Mock()
        result = run_accor_form(controller, "tab", ask=ask)
        self.assertEqual(result.status, "handoff")
        self.assertEqual(result.reason, "CAPTCHA")
        ask.assert_not_called()
