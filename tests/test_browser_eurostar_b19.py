"""Offline regression tests for Eurostar B19.1-B19.7 (Guide Storage, Learn <= 9, Select, Validate, Reopen, Replay)."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from pydantic import ValidationError

from travel_planner.browser.contracts import BrowserElement, BrowserObservation, PermissionDecision
from travel_planner.browser.controller import BrowserController, SessionState
from travel_planner.browser.eurostar import (
    EurostarOffer,
    EurostarResults,
    EurostarSearch,
    EurostarSummary,
    parse_eurostar_summary,
    pick_standard_offer,
    validate_eurostar_round_trip,
)
from travel_planner.browser.eurostar_workflow import (
    CleanProbeResult,
    run_eurostar_b19,
    run_eurostar_form,
    verify_eurostar_reopen,
)
from travel_planner.browser.guide_storage import (
    EurostarGuide,
    GuideStep,
    build_eurostar_guide,
    guide_path,
    load_eurostar_guide,
    load_latest_eurostar_guide,
    next_guide_version,
    save_eurostar_guide,
)
from travel_planner.browser.policy import BrowserPolicy, OriginRule
from travel_planner.browser.reopen import (
    LABEL_BOOK_TICKET,
    LABEL_CONTINUE_CURRENT_TAB,
    LABEL_SEARCH,
)
from travel_planner.browser.validation import OfferFee, OfferQuote, TicketDetails, validate_ticket
from travel_planner.research_models import ResearchSource


def _make_offer(
    search: EurostarSearch,
    direction: str,
    trip_id: str,
    dep: time,
    arr: time,
    amount: str,
) -> EurostarOffer:
    origin, destination = search.leg_stations(direction)
    departure = search.outbound if direction == "outbound" else search.inbound
    details = TicketDetails(
        carrier="Eurostar",
        departure=departure,
        origin_station=origin,
        destination_station=destination,
        departure_time=dep,
        trip_id=trip_id,
        adults=search.adults,
    )
    quote = OfferQuote(
        source=ResearchSource(
            source_id=f"eurostar-{direction}-{trip_id}",
            url=search.address(),
            searched_at=datetime.now(timezone.utc),
        ),
        amount=Decimal(amount),
        currency="EUR",
        unit="per_adult",
        availability="available",
    )
    request = TicketDetails(
        carrier="Eurostar",
        departure=departure,
        origin_station=origin,
        destination_station=destination,
        departure_time=dep,
        adults=search.adults,
    )
    return EurostarOffer(details=details, arrival=arr, validation=validate_ticket(request, details, quote))


def _french_date_label(day: date) -> str:
    months = {
        1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
        7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
    }
    return f"jeudi {day.day} {months[day.month]} {day.year}"


class FakeEurostarRoundTripController:
    """Deterministic fake controller for Eurostar B19 form + result selection tests."""

    def __init__(
        self,
        search: EurostarSearch,
        *,
        outbound_offers: tuple[EurostarOffer, ...],
        inbound_offers: tuple[EurostarOffer, ...],
        summary: EurostarSummary,
        captcha_after: int | None = None,
        missing_step_index: int | None = None,
        keep_calendar_open_for_inbound: bool = False,
    ) -> None:
        self.search = search
        self.outbound_offers = outbound_offers
        self.inbound_offers = inbound_offers
        self.summary = summary
        self.captcha_after = captcha_after
        self.missing_step_index = missing_step_index
        self.keep_calendar_open_for_inbound = keep_calendar_open_for_inbound
        self.state = SessionState.ACTIVE
        self.tab_open = True
        self.handoff_reason: str | None = None
        self.actions: list = []
        self.selected_offers: list[tuple[str, str]] = []

        labels: list[tuple[str, str]] = [
            ("combobox", "origin"),
            ("option", f"{search.origin}, station"),
            ("combobox", "destination"),
            ("option", f"{search.destination}, station"),
            ("button", "Date du trajet aller, ouvrir"),
            ("button", _french_date_label(search.outbound)),
        ]
        if not keep_calendar_open_for_inbound:
            labels.append(("button", "Date du trajet retour, ouvrir"))
        labels.append(("button", _french_date_label(search.inbound)))
        if search.adults > 1:
            labels.append(("button", "1 adulte, sélectionner"))
            for _ in range(search.adults - 1):
                labels.append(("button", "Ajouter un adulte"))
            labels.append(("button", "OK"))
        labels.append(("button", "Rechercher"))
        self._labels = labels

    def observe(self, tab_id: str) -> BrowserObservation:
        step = len(self.actions)
        elements = [BrowserElement("private", "textbox", "private@example.org")]
        if self.captcha_after is not None and step == self.captcha_after:
            self.state = SessionState.HANDED_OFF
            self.handoff_reason = "CAPTCHA"
        if step < len(self._labels) and step != self.missing_step_index:
            role, label = self._labels[step]
            elements.append(BrowserElement("action", role, label))
        return BrowserObservation(
            tab_id,
            "https://www.eurostar.com/fr-fr?private=secret",
            f"snapshot-{step}",
            tuple(elements),
            (),
            ("captcha",) if self.handoff_reason == "CAPTCHA" else (),
        )

    def preview_action(self, action) -> PermissionDecision:
        return PermissionDecision(action.element_id == "action", "ALLOWED", "ok")

    def act(self, action) -> PermissionDecision:
        self.actions.append(action)
        return PermissionDecision(True, "ALLOWED", "ok")

    def eurostar_form_matches_goal(self, _tab_id: str) -> bool:
        return True

    def eurostar_results_ready(self, _tab_id: str) -> bool:
        return len(self.actions) >= len(self._labels)

    def read_eurostar_direction(self, _tab_id: str, _search: EurostarSearch, direction: str) -> EurostarResults:
        if self.state != SessionState.ACTIVE:
            return EurostarResults("read_error")
        offers = self.outbound_offers if direction == "outbound" else self.inbound_offers
        return EurostarResults("results", offers)

    def select_eurostar_standard_offer(
        self, _tab_id: str, _search: EurostarSearch, direction: str, trip_id: str,
    ) -> PermissionDecision:
        self.selected_offers.append((direction, trip_id))
        return PermissionDecision(True, "ALLOWED", "selected")

    def read_eurostar_summary(self, _tab_id: str, _search: EurostarSearch) -> EurostarSummary:
        return self.summary

    def handoff(self, *, terminal: bool = False) -> None:
        self.state = SessionState.HANDED_OFF


def _fake_model_choose_first(messages, timeout):
    content = messages[-1]["content"]
    assert "private" not in content
    assert "secret" not in content
    assert timeout > 0
    choice = json.loads(content)["allowed_actions"][0]
    return json.dumps({key: choice[key] for key in ("kind", "element_id")})


class EurostarB19Tests(unittest.TestCase):
    def setUp(self) -> None:
        self.search = EurostarSearch(
            outbound=date(2027, 1, 7),
            inbound=date(2027, 1, 9),
            adults=2,
            origin="Bruxelles-Midi",
            destination="Paris Gare du Nord",
        )
        self.outbound_9300 = _make_offer(self.search, "outbound", "9300", time(6, 3), time(7, 35), "35.00")
        self.outbound_9302 = _make_offer(self.search, "outbound", "9302", time(7, 13), time(8, 35), "49.00")
        self.inbound_9311 = _make_offer(self.search, "inbound", "9311", time(7, 55), time(9, 17), "59.00")
        self.summary_188 = parse_eurostar_summary(
            present=True,
            total_text="188 €",
            container_text=(
                "Total 188 €\n"
                "Remboursable avec frais de 25 € par personne et par trajet"
            ),
        )

    # --- B19.1: Guide Storage & Policy ---

    def test_guide_storage_save_load_versioning_and_sanitization(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertIsNone(load_latest_eurostar_guide(root=root))
            self.assertEqual(next_guide_version("eurostar", root=root), 1)

            g1 = build_eurostar_guide(version=1)
            p1 = save_eurostar_guide(g1, root=root)
            self.assertEqual(p1, guide_path("eurostar", 1, root=root))
            self.assertEqual(load_eurostar_guide(p1), g1)
            self.assertEqual(load_latest_eurostar_guide(root=root), g1)
            self.assertEqual(next_guide_version("eurostar", root=root), 2)

            # Atomic publish refuses silent overwrite by default.
            with self.assertRaises(FileExistsError):
                save_eurostar_guide(g1, root=root)

            # Version 2 becomes latest.
            g2 = build_eurostar_guide(version=2)
            save_eurostar_guide(g2, root=root)
            self.assertEqual(load_latest_eurostar_guide(root=root), g2)

            raw = p1.read_text(encoding="utf-8")
            for forbidden in ("cookie", "token", "session", "password", "javascript:"):
                self.assertNotIn(forbidden, raw.casefold())

        # Rejects unsafe steps, cookies/tokens, payment labels, or untrusted stations.
        for bad_step in (
            dict(step_id="s1", action="click", label_prefix="Payer", description="Pay now"),
            dict(step_id="s1", action="click", label_prefix="ok", description="Attach cookie header"),
            dict(step_id="s1", action="click", label_prefix="ok", description="Run eval(1)"),
        ):
            with self.subTest(bad_step=bad_step), self.assertRaises(ValidationError):
                GuideStep(**bad_step)

        with self.assertRaises(ValidationError):
            EurostarGuide(version=1, supported_stations={"Evil": "9999"})

    def test_controller_cdp_policy_allows_round_trip_and_reverse_route(self) -> None:
        for origin, dest, origin_id, dest_id in (
            ("Bruxelles-Midi", "Paris Gare du Nord", "8814001", "8727100"),
            ("Paris Gare du Nord", "Bruxelles-Midi", "8727100", "8814001"),
        ):
            with self.subTest(origin=origin, dest=dest):
                controller = BrowserController(headless=True)
                controller._eurostar_origin = origin
                controller._eurostar_destination = dest
                controller._eurostar_departure = date(2027, 1, 7)
                controller._eurostar_return = date(2027, 1, 9)
                controller._eurostar_adults = 2
                controller._policy = BrowserPolicy(allowed_origins=(
                    OriginRule(host="www.eurostar.com", allowed_path_prefixes=("/search/fr-fr",)),
                ))
                session = Mock()
                controller._cdp_session = session
                controller._cdp_main_frame = "main"
                controller._cdp_search_armed = True

                valid_url = (
                    f"https://www.eurostar.com/search/fr-fr"
                    f"?adult=2&origin={origin_id}&destination={dest_id}"
                    f"&outbound=2027-01-07&inbound=2027-01-09"
                )
                # Wrong inbound date or missing inbound is blocked.
                for bad_url in (
                    valid_url.replace("inbound=2027-01-09", "inbound=2027-01-10"),
                    valid_url.replace("&inbound=2027-01-09", ""),
                    valid_url.replace("adult=2", "adult=1"),
                    "https://www.eurostar.com/checkout/fr-fr",
                ):
                    controller._guard_cdp_document({
                        "requestId": "req", "frameId": "main",
                        "request": {"method": "GET", "url": bad_url},
                    })
                    session.send.assert_called_with(
                        "Fetch.failRequest", {"requestId": "req", "errorReason": "BlockedByClient"},
                    )
                    self.assertTrue(controller._cdp_search_armed)

                # Exact round-trip GET is allowed once.
                controller._guard_cdp_document({
                    "requestId": "req", "frameId": "main",
                    "request": {"method": "GET", "url": valid_url},
                })
                session.send.assert_called_with("Fetch.continueRequest", {"requestId": "req"})
                self.assertFalse(controller._cdp_search_armed)

    # --- B19.2 + B19.3 + B19.4: Learn (<= 9 Groq), Select, Validate, Save Guide ---

    def test_learn_round_trip_uses_at_most_9_groq_calls_and_saves_verified_guide(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = FakeEurostarRoundTripController(
                self.search,
                outbound_offers=(self.outbound_9302, self.outbound_9300),
                inbound_offers=(self.inbound_9311,),
                summary=self.summary_188,
            )
            result = run_eurostar_b19(
                controller,
                "tab-1",
                self.search,
                mode="auto",
                ask=_fake_model_choose_first,
                guide_root=root,
                probe_clean=lambda _url: CleanProbeResult(
                    http_status=200, restores_search_context=True,
                ),
            )
            self.assertEqual(result.mode, "learn")
            self.assertEqual(result.status, "verified")
            self.assertLessEqual(result.model_calls, 9)
            self.assertEqual(result.model_calls, 8)
            self.assertEqual(result.tavily_calls, 0)
            # Lowest-priced Standard outbound (9300 at 35€) and inbound (9311 at 59€) selected.
            self.assertEqual(controller.selected_offers, [("outbound", "9300"), ("inbound", "9311")])
            self.assertIsNotNone(result.validation)
            self.assertEqual(result.validation.outbound_group_amount, Decimal("70.00"))
            self.assertEqual(result.validation.inbound_group_amount, Decimal("118.00"))
            self.assertEqual(result.validation.computed_total, Decimal("188.00"))
            self.assertEqual(result.validation.displayed_total, Decimal("188.00"))
            self.assertEqual(result.validation.total_status, "verified")
            # Fees evaluated independently: no mandatory fee statement -> unverified.
            self.assertEqual(result.validation.fees_status, "unverified")
            # Conditional refund fee preserved separately, not added to purchase total.
            self.assertEqual(len(result.validation.conditional_fees), 1)
            self.assertIn("25 €", result.validation.conditional_fees[0])
            # Reopen verified as current_tab since original tab holds selection.
            self.assertIsNotNone(result.reopen)
            self.assertEqual(result.reopen.reopen_status, "verified")
            self.assertEqual(result.reopen.decision.label, LABEL_CONTINUE_CURRENT_TAB)
            # Guide saved after verification.
            self.assertEqual(result.guide_path, guide_path("eurostar", 1, root=root))
            self.assertTrue(result.guide_path.is_file())
            self.assertEqual(controller.state, SessionState.HANDED_OFF)
            self.assertTrue(result.tab_open)

    def test_learn_skips_reopening_inbound_calendar_when_already_visible(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = FakeEurostarRoundTripController(
                self.search,
                outbound_offers=(self.outbound_9300,),
                inbound_offers=(self.inbound_9311,),
                summary=self.summary_188,
                keep_calendar_open_for_inbound=True,
            )
            result = run_eurostar_b19(
                controller,
                "tab-1",
                self.search,
                mode="learn",
                ask=_fake_model_choose_first,
                guide_root=root,
            )
            self.assertEqual(result.status, "verified")
            self.assertEqual(result.model_calls, 7)
            self.assertIsNotNone(result.guide_path)
            saved = load_eurostar_guide(result.guide_path)
            step_ids = [s.step_id for s in saved.steps]
            self.assertNotIn("open_inbound_calendar", step_ids)
            self.assertEqual(step_ids[-1], "submit_search")
            self.assertEqual(
                sum(1 for s in saved.steps if s.learned_by == "groq"),
                7,
            )

    def test_guide_records_exact_groq_chosen_order_and_replays_it(self) -> None:
        """If Groq chooses destination before origin, the Guide persists that exact verified order."""
        class MultiChoiceEurostarController(FakeEurostarRoundTripController):
            def __init__(self, search, *, outbound_offers, inbound_offers, summary):
                super().__init__(
                    search, outbound_offers=outbound_offers, inbound_offers=inbound_offers,
                    summary=summary, keep_calendar_open_for_inbound=True,
                )
                self._done: set[str] = set()
                self._stage_state = "ready"
                self.executed_order: list[str] = []

            def observe(self, tab_id: str) -> BrowserObservation:
                elements = [BrowserElement("private", "textbox", "private@example.org")]
                if self._stage_state == "await_origin_opt":
                    elements.append(BrowserElement("opt-o", "option", f"{self.search.origin}, station"))
                elif self._stage_state == "await_dest_opt":
                    elements.append(BrowserElement("opt-d", "option", f"{self.search.destination}, station"))
                elif self._stage_state == "await_out_date":
                    elements.append(BrowserElement("date-o", "button", _french_date_label(self.search.outbound)))
                elif self._stage_state == "await_in_date":
                    elements.append(BrowserElement("date-i", "button", _french_date_label(self.search.inbound)))
                elif self._stage_state == "await_add_adult":
                    elements.append(BrowserElement("add-a", "button", "Ajouter un adulte"))
                elif self._stage_state == "await_ok":
                    elements.append(BrowserElement("ok-a", "button", "OK"))
                else:
                    if "origin" not in self._done:
                        elements.append(BrowserElement("el-origin", "combobox", "origin"))
                    if "destination" not in self._done:
                        elements.append(BrowserElement("el-dest", "combobox", "destination"))
                    if "dates" not in self._done:
                        elements.append(BrowserElement("el-cal", "button", "Date du trajet aller, mar. 7 janv."))
                    if "party" not in self._done:
                        elements.append(BrowserElement("el-party", "button", "1 adulte, sélectionner"))
                    if self._done == {"origin", "destination", "dates", "party"}:
                        elements.append(BrowserElement("el-submit", "button", "Rechercher"))
                return BrowserObservation(
                    tab_id, "https://www.eurostar.com/fr-fr", f"snap-{len(self.actions)}", tuple(elements), (), (),
                )

            def preview_action(self, action) -> PermissionDecision:
                return PermissionDecision(action.element_id != "private", "ALLOWED", "ok")

            def act(self, action) -> PermissionDecision:
                self.actions.append(action)
                self.executed_order.append(action.element_id)
                eid = action.element_id
                if eid == "el-origin":
                    self._stage_state = "await_origin_opt"
                elif eid == "opt-o":
                    self._done.add("origin")
                    self._stage_state = "ready"
                elif eid == "el-dest":
                    self._stage_state = "await_dest_opt"
                elif eid == "opt-d":
                    self._done.add("destination")
                    self._stage_state = "ready"
                elif eid == "el-cal":
                    self._stage_state = "await_out_date"
                elif eid == "date-o":
                    self._stage_state = "await_in_date"
                elif eid == "date-i":
                    self._done.add("dates")
                    self._stage_state = "ready"
                elif eid == "el-party":
                    self._stage_state = "await_add_adult"
                elif eid == "add-a":
                    self._stage_state = "await_ok"
                elif eid == "ok-a":
                    self._done.add("party")
                    self._stage_state = "ready"
                elif eid == "el-submit":
                    self._stage_state = "submitted"
                return PermissionDecision(True, "ALLOWED", "ok")

            def eurostar_results_ready(self, _tab_id: str) -> bool:
                return self._stage_state == "submitted"

        def choose_last(messages, _timeout):
            # Deliberately pick the LAST allowed action so destination precedes origin,
            # and passengers precede dates!
            choice = json.loads(messages[-1]["content"])["allowed_actions"][-1]
            return json.dumps({key: choice[key] for key in ("kind", "element_id")})

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            ctrl_learn = MultiChoiceEurostarController(
                self.search,
                outbound_offers=(self.outbound_9300,),
                inbound_offers=(self.inbound_9311,),
                summary=self.summary_188,
            )
            learn_res = run_eurostar_b19(
                ctrl_learn, "tab-l", self.search, mode="learn", ask=choose_last, guide_root=root,
            )
            self.assertEqual(learn_res.status, "verified")
            self.assertEqual(learn_res.model_calls, 7)
            saved = load_eurostar_guide(learn_res.guide_path)
            saved_ids = [s.step_id for s in saved.steps]
            # Verify destination came before origin, and party came before dates!
            self.assertLess(saved_ids.index("enter_destination"), saved_ids.index("enter_origin"))
            self.assertLess(saved_ids.index("open_passengers"), saved_ids.index("open_outbound_calendar"))
            # Verify observed prefix was safely parameterized (no raw date "mar. 7 janv.").
            cal_step = next(s for s in saved.steps if s.step_id == "open_outbound_calendar")
            self.assertEqual(cal_step.label_prefix, "Date du trajet aller,")

            # Now Replay on reversed route + new dates using the saved Guide with 0 Groq calls!
            rev = EurostarSearch(
                outbound=date(2027, 1, 8), inbound=date(2027, 1, 10), adults=2,
                origin="Paris Gare du Nord", destination="Bruxelles-Midi",
            )
            out_r = _make_offer(rev, "outbound", "9311", time(7, 55), time(9, 17), "45.00")
            in_r = _make_offer(rev, "inbound", "9300", time(6, 3), time(7, 35), "39.00")
            sum_r = parse_eurostar_summary(present=True, total_text="168 €", container_text="Total 168 €")
            ctrl_replay = MultiChoiceEurostarController(
                rev, outbound_offers=(out_r,), inbound_offers=(in_r,), summary=sum_r,
            )
            replay_res = run_eurostar_b19(ctrl_replay, "tab-r", rev, mode="replay", guide_root=root)
            self.assertEqual((replay_res.mode, replay_res.status, replay_res.model_calls), ("replay", "verified", 0))
            # Replay followed Groq's learned order (destination before origin, party before dates)!
            self.assertEqual(ctrl_replay.executed_order, ctrl_learn.executed_order)

    def test_learn_rejects_limit_above_9_and_stops_on_captcha_before_groq(self) -> None:
        controller = FakeEurostarRoundTripController(
            self.search,
            outbound_offers=(self.outbound_9300,),
            inbound_offers=(self.inbound_9311,),
            summary=self.summary_188,
            captcha_after=0,
        )
        ask = Mock()
        with self.assertRaises(ValueError):
            run_eurostar_form(
                controller, "tab-1", self.search, mode="learn", ask=ask, max_model_calls=10,
            )
        result = run_eurostar_form(
            controller, "tab-1", self.search, mode="learn", ask=ask,
        )
        self.assertEqual(result.status, "handoff")
        self.assertEqual(result.handoff_reason, "CAPTCHA")
        ask.assert_not_called()

    # --- B19.4: Validation of total vs fees independently ---

    def test_validation_handles_no_fees_explicit_fee_and_total_mismatch(self) -> None:
        # 1. Explicit no booking fees -> fees=(), fees_status=verified.
        no_fee_summary = parse_eurostar_summary(
            present=True,
            total_text="188 €",
            container_text="Total 188 €\nSans frais de réservation",
        )
        v1 = validate_eurostar_round_trip(
            search=self.search, outbound=self.outbound_9300, inbound=self.inbound_9311, summary=no_fee_summary,
        )
        self.assertEqual(v1.total_status, "verified")
        self.assertEqual(v1.fees_status, "verified")
        self.assertEqual(v1.fees, ())
        self.assertEqual(v1.status, "verified")

        # 2. Explicit mandatory booking fee -> added once and verified.
        fee_summary = parse_eurostar_summary(
            present=True,
            total_text="193 €",
            container_text="Total 193 €\nFrais de dossier : 5 €",
        )
        v2 = validate_eurostar_round_trip(
            search=self.search, outbound=self.outbound_9300, inbound=self.inbound_9311, summary=fee_summary,
        )
        self.assertEqual(v2.computed_total, Decimal("193.00"))
        self.assertEqual(v2.total_status, "verified")
        self.assertEqual(v2.fees_status, "verified")
        self.assertEqual(len(v2.fees), 1)
        self.assertIsInstance(v2.fees[0], OfferFee)

        # 3. Total mismatch -> mismatch status and Guide is NOT saved.
        mismatch_summary = parse_eurostar_summary(
            present=True, total_text="199 €", container_text="Total 199 €",
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            controller = FakeEurostarRoundTripController(
                self.search,
                outbound_offers=(self.outbound_9300,),
                inbound_offers=(self.inbound_9311,),
                summary=mismatch_summary,
            )
            res = run_eurostar_b19(
                controller, "tab-1", self.search, mode="learn", ask=_fake_model_choose_first, guide_root=root,
            )
            self.assertEqual(res.status, "mismatch")
            self.assertEqual(res.validation.total_status, "mismatch")
            self.assertIsNone(res.guide_path)
            self.assertIsNone(load_latest_eurostar_guide(root=root))

    # --- B19.5: Clean Reopen Classification ---

    def test_clean_basket_requires_train_and_explicit_standard_fare(self) -> None:
        from travel_planner.browser.eurostar_workflow import _selected_standard_train

        self.assertEqual(_selected_standard_train("ER 9300\nEurostar Standard"), "9300")
        for text in ("168,00 €", "ER 9300", "ER 9300\nEurostar Plus",
                     "ER 9300\nER 9395\nEurostar Standard"):
            with self.subTest(text=text):
                self.assertIsNone(_selected_standard_train(text))

    def test_reopen_classification_matrix(self) -> None:
        # 1. Clean session restores exact pair -> Đặt vé
        r1 = verify_eurostar_reopen(
            search=self.search,
            probe_clean=lambda _: CleanProbeResult(http_status=200, outbound_train='9300', inbound_train='9395'),
            expected_trains=('9300', '9395'),
            original_tab_open=False,
            original_tab_holds_selection=False,
        )
        self.assertEqual((r1.reopen_status, r1.decision.label), ("verified", LABEL_BOOK_TICKET))

        for outbound, inbound in (("9300", None), ("9300", "9316"), ("9395", "9300")):
            with self.subTest(outbound=outbound, inbound=inbound):
                outcome = verify_eurostar_reopen(
                    search=self.search,
                    probe_clean=lambda _: CleanProbeResult(
                        http_status=200, outbound_train=outbound, inbound_train=inbound,
                        restores_search_context=True,
                    ),
                    expected_trains=("9300", "9395"),
                    original_tab_open=False,
                    original_tab_holds_selection=False,
                )
                self.assertEqual(outcome.decision.label, LABEL_SEARCH)

        # 2. Clean session only keeps route/dates/party, tab closed -> Tra cứu
        r2 = verify_eurostar_reopen(
            search=self.search,
            probe_clean=lambda _: CleanProbeResult(http_status=200, restores_search_context=True),
            original_tab_open=False,
            original_tab_holds_selection=False,
        )
        self.assertEqual((r2.reopen_status, r2.decision.label), ("verified", LABEL_SEARCH))

        # 3. Only original tab holds selection -> Tiếp tục trong tab đang mở
        r3 = verify_eurostar_reopen(
            search=self.search,
            probe_clean=lambda _: CleanProbeResult(http_status=200, restores_search_context=True),
            original_tab_open=True,
            original_tab_holds_selection=True,
        )
        self.assertEqual((r3.reopen_status, r3.decision.label), ("verified", LABEL_CONTINUE_CURRENT_TAB))

        # 4. Clean session hits HTTP 403 -> reopen = unverified
        r4 = verify_eurostar_reopen(
            search=self.search,
            probe_clean=lambda _: CleanProbeResult(http_status=403, blocked=True),
            original_tab_open=True,
            original_tab_holds_selection=True,
        )
        self.assertEqual(r4.reopen_status, "unverified")
        self.assertEqual(r4.clean_http_status, 403)
        self.assertIsNone(r4.decision)
        self.assertTrue(r4.tab_available)

    # --- B19.6: Replay (0 Groq, 0 Tavily) for new dates and reversed route ---

    def test_replay_new_dates_and_reversed_route_with_zero_groq(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            save_eurostar_guide(build_eurostar_guide(version=1), root=root)
            ask = Mock(side_effect=AssertionError("Replay must never call Groq"))

            # Case A: Changed dates 08-10/01/2027
            new_dates = EurostarSearch(
                outbound=date(2027, 1, 8), inbound=date(2027, 1, 10), adults=2,
            )
            out_a = _make_offer(new_dates, "outbound", "9304", time(8, 13), time(9, 35), "42.00")
            in_a = _make_offer(new_dates, "inbound", "9315", time(10, 25), time(11, 47), "54.00")
            sum_a = parse_eurostar_summary(present=True, total_text="192 €", container_text="Total 192 €")
            ctrl_a = FakeEurostarRoundTripController(
                new_dates, outbound_offers=(out_a,), inbound_offers=(in_a,), summary=sum_a,
            )
            res_a = run_eurostar_b19(ctrl_a, "tab-a", new_dates, mode="auto", ask=ask, guide_root=root)
            self.assertEqual((res_a.mode, res_a.status, res_a.model_calls, res_a.tavily_calls), ("replay", "verified", 0, 0))
            self.assertEqual(res_a.validation.computed_total, Decimal("192.00"))
            self.assertIsNone(res_a.guide_path)
            ask.assert_not_called()

            # Case B: Reversed route Paris -> Bruxelles
            reversed_search = EurostarSearch(
                outbound=date(2027, 1, 8),
                inbound=date(2027, 1, 10),
                adults=2,
                origin="Paris Gare du Nord",
                destination="Bruxelles-Midi",
            )
            self.assertEqual(reversed_search.query()["origin"], "8727100")
            self.assertEqual(reversed_search.query()["destination"], "8814001")
            self.assertEqual(reversed_search.leg_route_heading("outbound"), "ParisBruxelles")
            self.assertEqual(reversed_search.leg_route_heading("inbound"), "BruxellesParis")

            out_b = _make_offer(reversed_search, "outbound", "9311", time(7, 55), time(9, 17), "45.00")
            in_b = _make_offer(reversed_search, "inbound", "9300", time(6, 3), time(7, 35), "39.00")
            sum_b = parse_eurostar_summary(present=True, total_text="168 €", container_text="Total 168 €")
            ctrl_b = FakeEurostarRoundTripController(
                reversed_search, outbound_offers=(out_b,), inbound_offers=(in_b,), summary=sum_b,
            )
            res_b = run_eurostar_b19(ctrl_b, "tab-b", reversed_search, mode="replay", guide_root=root)
            self.assertEqual((res_b.mode, res_b.status, res_b.model_calls, res_b.tavily_calls), ("replay", "verified", 0, 0))
            self.assertEqual(res_b.validation.computed_total, Decimal("168.00"))

    def test_replay_ui_drift_stops_with_repair_needed_and_never_calls_groq(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            guide = build_eurostar_guide(version=1)
            save_eurostar_guide(guide, root=root)
            ask = Mock(side_effect=AssertionError("Replay must never call Groq"))

            with self.assertRaises(ValueError):
                run_eurostar_form(
                    Mock(), "tab", self.search, mode="replay", ask=ask, guide=guide,
                )

            controller = FakeEurostarRoundTripController(
                self.search,
                outbound_offers=(self.outbound_9300,),
                inbound_offers=(self.inbound_9311,),
                summary=self.summary_188,
                missing_step_index=4,  # Date du trajet aller missing -> UI drift
            )
            result = run_eurostar_b19(
                controller, "tab-drift", self.search, mode="replay", guide_root=root, timeout=1.0,
            )
            self.assertEqual((result.mode, result.status, result.model_calls), ("replay", "repair_needed", 0))
            self.assertEqual(controller.state, SessionState.HANDED_OFF)
            self.assertTrue(controller.tab_open)

    def test_pick_standard_offer_selects_preferred_or_lowest(self) -> None:
        results = EurostarResults("results", (self.outbound_9302, self.outbound_9300))
        self.assertEqual(pick_standard_offer(results).details.trip_id, "9300")
        self.assertEqual(pick_standard_offer(results, preferred_trip_id="9302").details.trip_id, "9302")
        self.assertIsNone(pick_standard_offer(results, preferred_trip_id="9999"))


if __name__ == "__main__":
    unittest.main()
