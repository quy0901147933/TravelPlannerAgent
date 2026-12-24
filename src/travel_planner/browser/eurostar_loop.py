"""Bounded model-assisted search on the approved Eurostar CDP form."""

from collections import Counter
from dataclasses import dataclass
from datetime import date
import re
from time import monotonic, sleep

from playwright.sync_api import Error

from .contracts import BrowserAction, BrowserElement, BrowserObservation
from .controller import BrowserController, SessionState
from .decision import AskModel, InvalidProposal, ModelUnavailable, select_action


@dataclass(frozen=True)
class EurostarRun:
    status: str
    steps: int
    model_calls: int
    seconds: float
    handoff_reason: str | None


@dataclass(frozen=True)
class _Operation:
    label_prefix: str
    description: str
    value: str | None = None

    def offer(self, tab_id: str, snapshot_id: str, element: BrowserElement) -> BrowserAction:
        if self.value is None:
            return BrowserAction(tab_id, snapshot_id, "click", element.element_id)
        return BrowserAction(tab_id, snapshot_id, "fill", element.element_id, self.value)


def run_eurostar_search(
    controller: BrowserController,
    tab_id: str,
    departure: date,
    ask: AskModel,
    *,
    max_steps: int = 20,
    timeout: float = 120,
    resume_submit: bool = False,
) -> EurostarRun:
    """Let the model choose among policy-approved next operations."""
    if not 1 <= max_steps <= 20 or not 0 < timeout <= 120:
        raise ValueError("Eurostar run limits are 20 steps and 120 seconds")
    start = monotonic()
    deadline = start + timeout
    steps = calls = 0
    repeats: Counter[tuple[str, ...]] = Counter()
    goal = {
        "origin": "Bruxelles-Midi", "destination": "Paris Gare du Nord",
        "departure": departure.isoformat(), "adults": "2",
    }
    origin = (
        _Operation("origin", "Enter Bruxelles in origin", "Bruxelles"),
        _Operation("Bruxelles-Midi,", "Select Bruxelles-Midi"),
    )
    destination = (
        _Operation("destination", "Enter Paris in destination", "Paris"),
        _Operation("Paris Gare du Nord,", "Select Paris Gare du Nord"),
    )
    travel_date = (
        _Operation("Date du trajet aller,", "Open departure calendar"),
        # Only the exact data-date attached to this goal passes Policy.
        _Operation("", f"Select {departure.isoformat()}"),
    )
    party = (
        _Operation("1 adulte,", "Open passenger selector"),
        _Operation("Ajouter un adulte", "Add the second adult"),
        _Operation("OK", "Confirm passengers"),
    )
    submit = _Operation("Rechercher", "Submit verified search")
    stages = [[origin, destination], [travel_date, party], [(submit,)]]
    pending: tuple[_Operation, ...] = ()
    stage = 2 if resume_submit else 0

    def finish(status: str, reason: str | None = None) -> EurostarRun:
        if controller.tab_open and controller.state in (SessionState.ACTIVE, SessionState.STOPPED):
            controller.handoff()
        return EurostarRun(status, steps, calls, round(monotonic() - start, 2),
                           controller.handoff_reason or reason)

    try:
        while stage < len(stages):
            remaining = deadline - monotonic()
            if remaining <= 0 or steps >= max_steps or calls >= max_steps:
                return finish("limit")
            control_deadline = min(deadline, monotonic() + 8)
            while True:
                view = controller.observe(tab_id)
                if controller.state != SessionState.ACTIVE or "captcha" in view.handoff_signals:
                    return finish("handoff", "CAPTCHA" if "captcha" in view.handoff_signals else None)

                if resume_submit and not controller.eurostar_form_matches_goal(tab_id):
                    return finish("handoff", "FORM_DOES_NOT_MATCH_GOAL")
                groups = [pending] if pending else stages[stage]
                offers = {}
                display = {}
                for group in groups:
                    operation = group[0]
                    for element in view.elements:
                        if not element.label.startswith(operation.label_prefix):
                            continue
                        if not operation.label_prefix and (
                            element.role != "button" or not re.fullmatch(r"\w+ \d{1,2} \w+ \d{4}", element.label)
                        ):
                            continue
                        action = operation.offer(tab_id, view.snapshot_id, element)
                        if controller.preview_action(action).allowed:
                            # IDs are local to the observation. Text and fill values
                            # come from source constants and the requested date.
                            offers[action] = group
                            display[action] = BrowserElement(
                                element.element_id, element.role, operation.description,
                            )
                if offers or monotonic() >= control_deadline:
                    break
                sleep(min(0.15, max(0, control_deadline - monotonic())))
            if not offers:
                return finish("handoff", "EXPECTED_CONTROL_UNAVAILABLE")
            signature = tuple(sorted(element.label for element in display.values()))
            repeats[signature] += 1
            if repeats[signature] >= 3:
                return finish("limit", "REPEATED_STATE")

            remaining = deadline - monotonic()
            if remaining <= 0:
                return finish("limit")
            filtered = BrowserObservation(
                tab_id, "https://www.eurostar.com/fr-fr", view.snapshot_id,
                tuple(display.values()), (),
            )
            calls += 1
            try:
                action = select_action(
                    ask, goal=goal, observation=filtered, allowed=tuple(offers),
                    timeout=min(remaining, 15),
                )
            except InvalidProposal:
                continue
            except ModelUnavailable:
                return finish("handoff", "MODEL_UNAVAILABLE")

            if monotonic() >= deadline:
                return finish("limit")
            group = offers[action]
            steps += 1
            decision = controller.act(action)
            if not decision.allowed:
                return finish("handoff", decision.code)
            if group[0] == submit:
                result_deadline = min(deadline, monotonic() + 8)
                while monotonic() < result_deadline:
                    try:
                        controller.observe(tab_id)
                        if controller.state != SessionState.ACTIVE:
                            return finish("handoff")
                        if controller.eurostar_results_ready(tab_id):
                            return finish("verified")
                    except (Error, RuntimeError):
                        if controller.state != SessionState.ACTIVE or not controller.tab_open:
                            return finish("handoff", "RESULT_PAGE_UNAVAILABLE")
                    sleep(min(0.25, max(0, result_deadline - monotonic())))
                return finish("limit", "RESULTS_NOT_VERIFIED")

            if not pending:
                stages[stage].remove(group)
            pending = group[1:]
            if not pending and not stages[stage]:
                stage += 1
    except (Error, RuntimeError):
        return finish("handoff", "BROWSER_UNAVAILABLE")
    return finish("handoff", "RESULTS_NOT_VERIFIED")
