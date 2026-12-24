"""Eurostar B19 end-to-end Learn -> Select -> Validate -> Reopen -> Replay workflow."""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
import re
from time import monotonic, sleep
from typing import Literal

from playwright.sync_api import Browser, Error

from .contracts import BrowserAction, BrowserElement, BrowserObservation
from .controller import BrowserController, SessionState
from .decision import AskModel, InvalidProposal, ModelUnavailable, select_action
from .eurostar import (
    EurostarOffer,
    EurostarRoundTripValidation,
    EurostarSearch,
    EurostarSummary,
    pick_standard_offer,
    read_eurostar_results,
    _url_matches_search,
    validate_eurostar_round_trip,
)
from .guide_storage import (
    DEFAULT_GUIDE_ROOT,
    DEFAULT_EUROSTAR_STEPS,
    EUROSTAR_STATION_QUERIES,
    EurostarGuide,
    GuideStep,
    build_eurostar_guide,
    load_latest_eurostar_guide,
    next_guide_version,
    save_eurostar_guide,
)
from .reopen import ReopenDecision, classify_reopen

_FRENCH_MONTHS = {
    1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
    7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
}
_DATE_LABEL_RE = re.compile(r"^\w+\s+(\d{1,2})\s+(\w+)\s+(\d{4})(?:\s+s[eé]lectionn[eé])?$", re.IGNORECASE)
_PARTY_PREFIX_RE = re.compile(r"^[1-9] adultes?,")


@dataclass(frozen=True)
class FormRunResult:
    mode: Literal["learn", "replay"]
    status: Literal["verified", "handoff", "limit", "repair_needed"]
    steps: int
    model_calls: int
    seconds: float
    handoff_reason: str | None = None
    recorded_steps: tuple[GuideStep, ...] = ()
    step_trace: tuple[str, ...] = ()


@dataclass(frozen=True)
class CleanProbeResult:
    http_status: int | None
    outbound_train: str | None = None
    inbound_train: str | None = None
    restores_search_context: bool = False
    blocked: bool = False


@dataclass(frozen=True)
class EurostarReopenOutcome:
    reopen_status: Literal["verified", "unverified"]
    clean_http_status: int | None
    decision: ReopenDecision | None
    tab_available: bool


@dataclass(frozen=True)
class EurostarB19Result:
    mode: Literal["learn", "replay"]
    status: Literal[
        "verified",
        "unverified",
        "mismatch",
        "no_trips",
        "sold_out",
        "read_error",
        "handoff",
        "limit",
        "repair_needed",
    ]
    steps: int
    model_calls: int
    tavily_calls: int
    seconds: float
    handoff_reason: str | None = None
    validation: EurostarRoundTripValidation | None = None
    reopen: EurostarReopenOutcome | None = None
    guide_path: Path | None = None
    tab_open: bool = False
    step_trace: tuple[str, ...] = ()


def _matches_french_date_label(label: str, target: date) -> bool:
    match = _DATE_LABEL_RE.fullmatch(label.strip())
    if match is None:
        return False
    return (
        match.group(1) == str(target.day)
        and match.group(2).casefold() == _FRENCH_MONTHS[target.month]
        and match.group(3) == str(target.year)
    )


def _expand_form_steps(
    steps: tuple[GuideStep, ...],
    search: EurostarSearch,
) -> list[GuideStep]:
    """Expand declarative Guide steps for the requested party size."""
    expanded: list[GuideStep] = []
    for step in steps:
        if step.step_id in ("open_passengers", "add_adult", "confirm_passengers"):
            if search.adults == 1:
                continue
            if step.step_id == "add_adult":
                for _ in range(search.adults - 1):
                    expanded.append(step)
                continue
        expanded.append(step)
    return expanded


def _step_fill_value(step: GuideStep, search: EurostarSearch) -> str | None:
    if step.action != "fill":
        return None
    if step.input_key == "origin":
        return EUROSTAR_STATION_QUERIES[search.origin]
    if step.input_key == "destination":
        return EUROSTAR_STATION_QUERIES[search.destination]
    return None


def _matches_step_element(step: GuideStep, element: BrowserElement, search: EurostarSearch) -> bool:
    if step.step_id == "select_origin":
        return element.label.startswith(f"{search.origin},")
    if step.step_id == "select_destination":
        return element.label.startswith(f"{search.destination},")
    if step.step_id == "open_inbound_calendar":
        if step.label_prefix:
            return element.label.startswith((step.label_prefix, "Ajouter une date retour,", "Date du trajet retour,"))
        return element.label.startswith(("Ajouter une date retour,", "Date du trajet retour,"))
    if step.step_id == "select_outbound_date":
        return element.role == "button" and _matches_french_date_label(element.label, search.outbound)
    if step.step_id == "select_inbound_date":
        return element.role == "button" and _matches_french_date_label(element.label, search.inbound)
    if step.step_id == "open_passengers":
        return bool(_PARTY_PREFIX_RE.match(element.label))
    return element.label.startswith(step.label_prefix)


def _parameterize_observed_prefix(step: GuideStep, observed_label: str) -> str:
    """Turn an observed live label into a safe, input-independent prefix for Guide storage."""
    if step.step_id in ("select_origin", "select_destination", "select_outbound_date", "select_inbound_date"):
        # Station names and calendar dates are runtime inputs, never baked into the Guide.
        return ""
    if step.step_id == "open_passengers":
        return ""
    if step.step_id in ("open_outbound_calendar", "open_inbound_calendar"):
        if "," in observed_label:
            return observed_label.split(",", 1)[0].strip() + ","
        return step.label_prefix
    cleaned = " ".join(observed_label.split())
    return cleaned if cleaned else step.label_prefix


def _record_learned_step(
    step: GuideStep,
    observed: BrowserElement,
    *,
    learned_by: Literal["groq", "python"],
) -> GuideStep:
    role = observed.role if observed.role in ("combobox", "button", "option", "textbox") else step.role
    return GuideStep(
        step_id=step.step_id,
        action=step.action,
        role=role,
        label_prefix=_parameterize_observed_prefix(step, observed.label),
        input_key=step.input_key,
        description=step.description,
        deterministic=learned_by == "python",
        learned_by=learned_by,
    )


def _find_allowed_actions(
    controller: BrowserController,
    tab_id: str,
    view: BrowserObservation,
    step: GuideStep,
    search: EurostarSearch,
) -> list[tuple[BrowserAction, BrowserElement, BrowserElement]]:
    fill_value = _step_fill_value(step, search)
    matched: list[tuple[BrowserAction, BrowserElement, BrowserElement]] = []
    for element in view.elements:
        if not _matches_step_element(step, element, search):
            continue
        action = (
            BrowserAction(tab_id, view.snapshot_id, "fill", element.element_id, fill_value)
            if fill_value is not None
            else BrowserAction(tab_id, view.snapshot_id, "click", element.element_id)
        )
        if controller.preview_action(action).allowed:
            matched.append((
                action,
                BrowserElement(element.element_id, element.role, step.description),
                element,
            ))
    return matched


def _build_learn_stages(
    base_steps: tuple[GuideStep, ...],
    search: EurostarSearch,
) -> list[list[tuple[GuideStep, ...]]]:
    """Organize form steps into stages so Groq chooses order among independent form groups."""
    by_id = {step.step_id: step for step in base_steps}
    origin_group = tuple(by_id[s] for s in ("enter_origin", "select_origin") if s in by_id)
    dest_group = tuple(by_id[s] for s in ("enter_destination", "select_destination") if s in by_id)
    date_group = tuple(
        by_id[s]
        for s in (
            "open_outbound_calendar",
            "select_outbound_date",
            "open_inbound_calendar",
            "select_inbound_date",
            "confirm_dates",
        )
        if s in by_id
    )
    party_steps: list[GuideStep] = []
    if search.adults > 1 and "open_passengers" in by_id:
        party_steps.append(by_id["open_passengers"])
        if "add_adult" in by_id:
            party_steps.extend([by_id["add_adult"]] * (search.adults - 1))
        if "confirm_passengers" in by_id:
            party_steps.append(by_id["confirm_passengers"])
    submit_group = (by_id["submit_search"],)

    stage_0 = [g for g in (origin_group, dest_group) if g]
    stage_1 = [g for g in (date_group, tuple(party_steps)) if g]
    return [stage_0, stage_1, [submit_group]]


def run_eurostar_form(
    controller: BrowserController,
    tab_id: str,
    search: EurostarSearch,
    *,
    mode: Literal["learn", "replay"],
    ask: AskModel | None = None,
    guide: EurostarGuide | None = None,
    max_model_calls: int = 9,
    max_steps: int = 20,
    timeout: float = 120.0,
    keep_active_on_success: bool = False,
) -> FormRunResult:
    """Execute the Eurostar round-trip form via bounded Groq Learn (<= 9 calls) or 0-Groq Replay."""
    if mode == "learn":
        if ask is None:
            raise ValueError("Learn mode requires an AskModel callable")
        if not 1 <= max_model_calls <= 9:
            raise ValueError("Eurostar Learn mode allows at most 9 Groq calls")
        base_steps = guide.steps if guide is not None else DEFAULT_EUROSTAR_STEPS
    elif mode == "replay":
        if guide is None:
            raise ValueError("Replay mode requires a verified EurostarGuide")
        if ask is not None:
            raise ValueError("Replay mode must not receive a model callable")
        base_steps = guide.steps
    else:
        raise ValueError("mode must be 'learn' or 'replay'")

    if not 1 <= max_steps <= 20 or not 0 < timeout <= 120:
        raise ValueError("Eurostar form limits are 20 steps and 120 seconds")

    start = monotonic()
    deadline = start + timeout
    steps_taken = 0
    model_calls = 0
    repeats: Counter[tuple[str, ...]] = Counter()
    recorded: list[GuideStep] = []
    recorded_ids: set[str] = set()
    trace: list[str] = []
    goal = {
        "origin": search.origin,
        "destination": search.destination,
        "outbound": search.outbound.isoformat(),
        "inbound": search.inbound.isoformat(),
        "adults": str(search.adults),
    }

    def record_step(step: GuideStep, raw_element: BrowserElement, learned_by: Literal["groq", "python"]) -> None:
        if step.step_id in recorded_ids:
            return
        recorded_ids.add(step.step_id)
        recorded.append(_record_learned_step(step, raw_element, learned_by=learned_by))

    def finish(
        status: Literal["verified", "handoff", "limit", "repair_needed"],
        reason: str | None = None,
    ) -> FormRunResult:
        if (
            not (status == "verified" and keep_active_on_success)
            and controller.tab_open
            and controller.state in (SessionState.ACTIVE, SessionState.STOPPED)
        ):
            controller.handoff()
        return FormRunResult(
            mode=mode,
            status=status,
            steps=steps_taken,
            model_calls=model_calls,
            seconds=round(monotonic() - start, 2),
            handoff_reason=controller.handoff_reason or reason,
            recorded_steps=tuple(recorded),
            step_trace=tuple(trace),
        )

    def wait_for_results() -> FormRunResult:
        result_deadline = min(deadline, monotonic() + 8.0)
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
            sleep(min(0.25, max(0.0, result_deadline - monotonic())))
        return finish("limit", "RESULTS_NOT_VERIFIED")

    try:
        if isinstance(controller, BrowserController):
            consent = controller.dismiss_eurostar_cookie_banner(tab_id)
            if not consent.allowed:
                return finish("handoff", consent.code)
        if mode == "learn":
            assert ask is not None
            stages = _build_learn_stages(base_steps, search)
            pending: tuple[GuideStep, ...] = ()
            stage = 0
            while stage < len(stages):
                remaining = deadline - monotonic()
                if remaining <= 0 or steps_taken >= max_steps:
                    return finish("limit")

                control_deadline = min(deadline, monotonic() + 8.0)
                offers: dict[BrowserAction, tuple[tuple[GuideStep, ...], GuideStep, BrowserElement]] = {}
                display: dict[BrowserAction, BrowserElement] = {}
                view: BrowserObservation | None = None
                skipped_open_inbound = False

                while True:
                    view = controller.observe(tab_id)
                    if controller.state != SessionState.ACTIVE or "captcha" in view.handoff_signals:
                        return finish("handoff", "CAPTCHA" if "captcha" in view.handoff_signals else None)

                    if (
                        pending
                        and pending[0].step_id == "open_inbound_calendar"
                        and len(pending) > 1
                        and pending[1].step_id == "select_inbound_date"
                    ):
                        direct_inbound = _find_allowed_actions(controller, tab_id, view, pending[1], search)
                        if direct_inbound:
                            skipped_open_inbound = True
                            break

                    if pending and pending[0].step_id == "confirm_dates":
                        date_ok = _find_allowed_actions(controller, tab_id, view, pending[0], search)
                        if not date_ok:
                            skipped_open_inbound = True
                            break

                    groups = [pending] if pending else stages[stage]
                    offers.clear()
                    display.clear()
                    for group in groups:
                        step = group[0]
                        for action, safe_elem, raw_elem in _find_allowed_actions(controller, tab_id, view, step, search):
                            offers[action] = (group, step, raw_elem)
                            display[action] = safe_elem
                    if offers or monotonic() >= control_deadline:
                        break
                    sleep(min(0.15, max(0.0, control_deadline - monotonic())))

                if skipped_open_inbound:
                    pending = pending[1:]
                    if not pending and not stages[stage]:
                        stage += 1
                    continue

                if not offers or view is None:
                    missing_id = pending[0].step_id if pending else f"stage_{stage}"
                    return finish("handoff", f"EXPECTED_CONTROL_UNAVAILABLE:{missing_id}")

                signature = tuple(sorted(elem.label for elem in display.values()))
                repeats[signature] += 1
                if repeats[signature] >= 3:
                    return finish("limit", "REPEATED_STATE")

                first_group, first_step, _ = next(iter(offers.values()))
                if first_step.step_id == "submit_search" and hasattr(controller, "eurostar_form_matches_goal"):
                    if not controller.eurostar_form_matches_goal(tab_id):
                        return finish("handoff", "FORM_DOES_NOT_MATCH_GOAL")

                all_deterministic = all(entry[1].deterministic for entry in offers.values())
                if all_deterministic:
                    chosen = next(iter(offers))
                    learned_by: Literal["groq", "python"] = "python"
                else:
                    if model_calls >= max_model_calls:
                        return finish("limit", "MODEL_CALL_LIMIT_EXCEEDED")
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        return finish("limit")
                    filtered = BrowserObservation(
                        tab_id,
                        "https://www.eurostar.com/fr-fr",
                        view.snapshot_id,
                        tuple(display.values()),
                        (),
                    )
                    model_calls += 1
                    try:
                        chosen = select_action(
                            ask,
                            goal=goal,
                            observation=filtered,
                            allowed=tuple(offers),
                            timeout=min(remaining, 15.0),
                        )
                    except InvalidProposal:
                        continue
                    except ModelUnavailable:
                        return finish("handoff", "MODEL_UNAVAILABLE")
                    learned_by = "groq"

                if monotonic() >= deadline:
                    return finish("limit")
                chosen_group, chosen_step, raw_element = offers[chosen]
                steps_taken += 1
                decision = controller.act(chosen)
                trace.append(f"{chosen_step.step_id}:{learned_by}:{decision.code}")
                if not decision.allowed:
                    if decision.code == "STALE_SNAPSHOT" and controller.state == SessionState.ACTIVE:
                        continue
                    return finish("handoff", decision.code)

                record_step(chosen_step, raw_element, learned_by)
                if chosen_step.step_id == "submit_search":
                    return wait_for_results()

                if not pending:
                    stages[stage].remove(chosen_group)
                pending = chosen_group[1:]
                if not pending and not stages[stage]:
                    stage += 1
            return finish("handoff", "RESULTS_NOT_VERIFIED")

        # --- Replay mode: execute saved Guide steps deterministically with 0 Groq calls ---
        plan = _expand_form_steps(base_steps, search)
        index = 0
        while index < len(plan):
            step = plan[index]
            remaining = deadline - monotonic()
            if remaining <= 0 or steps_taken >= max_steps:
                return finish("limit")

            control_deadline = min(deadline, monotonic() + 8.0)
            candidates: list[tuple[BrowserAction, BrowserElement, BrowserElement]] = []
            view = None
            skipped_open_inbound = False

            while True:
                view = controller.observe(tab_id)
                if controller.state != SessionState.ACTIVE or "captcha" in view.handoff_signals:
                    return finish("handoff", "CAPTCHA" if "captcha" in view.handoff_signals else None)

                if (
                    step.step_id == "open_inbound_calendar"
                    and index + 1 < len(plan)
                    and plan[index + 1].step_id == "select_inbound_date"
                ):
                    direct_inbound = _find_allowed_actions(controller, tab_id, view, plan[index + 1], search)
                    if direct_inbound:
                        skipped_open_inbound = True
                        break

                if step.step_id == "confirm_dates":
                    date_ok = _find_allowed_actions(controller, tab_id, view, step, search)
                    if not date_ok:
                        skipped_open_inbound = True
                        break

                candidates = _find_allowed_actions(controller, tab_id, view, step, search)
                if candidates or monotonic() >= control_deadline:
                    break
                sleep(min(0.15, max(0.0, control_deadline - monotonic())))

            if skipped_open_inbound:
                index += 1
                continue

            if not candidates or view is None:
                return finish("repair_needed", f"EXPECTED_CONTROL_UNAVAILABLE:{step.step_id}")

            signature = (step.step_id, candidates[0][1].label)
            repeats[signature] += 1
            if repeats[signature] >= 3:
                return finish("limit", "REPEATED_STATE")

            if step.step_id == "submit_search" and hasattr(controller, "eurostar_form_matches_goal"):
                if not controller.eurostar_form_matches_goal(tab_id):
                    return finish("handoff", "FORM_DOES_NOT_MATCH_GOAL")

            chosen, _, raw_element = candidates[0]
            if monotonic() >= deadline:
                return finish("limit")
            steps_taken += 1
            decision = controller.act(chosen)
            trace.append(f"{step.step_id}:python:{decision.code}")
            if not decision.allowed:
                if decision.code == "STALE_SNAPSHOT" and controller.state == SessionState.ACTIVE:
                    continue
                return finish("repair_needed", decision.code)

            record_step(step, raw_element, "python")
            if step.step_id == "submit_search":
                return wait_for_results()
            index += 1
    except (Error, RuntimeError):
        return finish("handoff", "BROWSER_UNAVAILABLE")

    return finish("handoff", "RESULTS_NOT_VERIFIED")


def select_and_validate_eurostar_round_trip(
    controller: BrowserController,
    tab_id: str,
    search: EurostarSearch,
    *,
    outbound_trip_id: str | None = None,
    inbound_trip_id: str | None = None,
    wait_seconds: float = 8.0,
) -> tuple[
    Literal["verified", "unverified", "mismatch", "no_trips", "sold_out", "read_error", "handoff"],
    EurostarRoundTripValidation | None,
    str | None,
]:
    """Read, select both Standard legs, and validate group total & fees with 0 Groq calls (B19.3-B19.4)."""
    def wait_direction(direction: Literal["outbound", "inbound"]):
        end = monotonic() + wait_seconds
        last = controller.read_eurostar_direction(tab_id, search, direction)
        while last.status == "read_error" and controller.state == SessionState.ACTIVE and monotonic() < end:
            sleep(min(0.25, max(0.0, end - monotonic())))
            last = controller.read_eurostar_direction(tab_id, search, direction)
        return last

    outbound_results = wait_direction("outbound")
    if controller.state != SessionState.ACTIVE:
        return "handoff", None, controller.handoff_reason or "HANDOFF"
    if outbound_results.status != "results":
        return outbound_results.status, None, f"OUTBOUND_{outbound_results.status.upper()}"

    outbound_offer = pick_standard_offer(outbound_results, preferred_trip_id=outbound_trip_id)
    if outbound_offer is None or outbound_offer.details.trip_id is None:
        return "read_error", None, "OUTBOUND_STANDARD_UNAVAILABLE"

    out_decision = controller.select_eurostar_standard_offer(
        tab_id, search, "outbound", outbound_offer.details.trip_id,
    )
    if not out_decision.allowed:
        return "handoff", None, controller.handoff_reason or out_decision.code

    inbound_results = wait_direction("inbound")
    if controller.state != SessionState.ACTIVE:
        return "handoff", None, controller.handoff_reason or "HANDOFF"
    if inbound_results.status != "results":
        return inbound_results.status, None, f"INBOUND_{inbound_results.status.upper()}"

    inbound_offer = pick_standard_offer(inbound_results, preferred_trip_id=inbound_trip_id)
    if inbound_offer is None or inbound_offer.details.trip_id is None:
        return "read_error", None, "INBOUND_STANDARD_UNAVAILABLE"

    in_decision = controller.select_eurostar_standard_offer(
        tab_id, search, "inbound", inbound_offer.details.trip_id,
    )
    if not in_decision.allowed:
        return "handoff", None, controller.handoff_reason or in_decision.code

    summary_end = monotonic() + wait_seconds
    summary: EurostarSummary = controller.read_eurostar_summary(tab_id, search)
    while (
        not summary.present
        and controller.state == SessionState.ACTIVE
        and monotonic() < summary_end
    ):
        sleep(min(0.25, max(0.0, summary_end - monotonic())))
        summary = controller.read_eurostar_summary(tab_id, search)

    if controller.state != SessionState.ACTIVE:
        return "handoff", None, controller.handoff_reason or "HANDOFF"

    validation = validate_eurostar_round_trip(
        search=search,
        outbound=outbound_offer,
        inbound=inbound_offer,
        summary=summary,
    )
    if validation.total_status == "mismatch" or validation.status == "mismatch":
        return "mismatch", validation, "TOTAL_OR_LEG_MISMATCH"
    if validation.total_status == "verified":
        return "verified", validation, None
    return "unverified", validation, "TOTAL_UNVERIFIED"


def verify_eurostar_reopen(
    *,
    search: EurostarSearch,
    probe_clean: Callable[[str], CleanProbeResult],
    original_tab_open: bool,
    original_tab_holds_selection: bool,
    expected_trains: tuple[str | None, str | None] = (None, None),
) -> EurostarReopenOutcome:
    """Classify reopen behavior for the Eurostar result URL according to B13 / B19.5."""
    clean = probe_clean(search.address())
    tab_available = bool(original_tab_open and original_tab_holds_selection)

    if clean.http_status == 403 or clean.blocked:
        return EurostarReopenOutcome(
            reopen_status="unverified",
            clean_http_status=clean.http_status,
            decision=None,
            tab_available=tab_available,
        )

    if (
        clean.http_status == 200 and all(expected_trains)
        and (clean.outbound_train, clean.inbound_train) == expected_trains
    ):
        decision = classify_reopen(
            target="ticket",
            clean_match="full",
            tab_matches=tab_available,
            tab_open=original_tab_open,
        )
        return EurostarReopenOutcome(
            reopen_status="verified",
            clean_http_status=clean.http_status,
            decision=decision,
            tab_available=tab_available,
        )

    if tab_available:
        decision = classify_reopen(
            target="ticket",
            clean_match="none",
            tab_matches=True,
            tab_open=True,
        )
        return EurostarReopenOutcome(
            reopen_status="verified",
            clean_http_status=clean.http_status,
            decision=decision,
            tab_available=True,
        )

    if clean.restores_search_context:
        decision = classify_reopen(
            target="ticket",
            clean_match="none",
            tab_matches=False,
            tab_open=original_tab_open,
        )
        return EurostarReopenOutcome(
            reopen_status="verified",
            clean_http_status=clean.http_status,
            decision=decision,
            tab_available=False,
        )

    decision = classify_reopen(
        target="ticket",
        clean_match="unknown",
        tab_matches=False,
        tab_open=False,
    )
    return EurostarReopenOutcome(
        reopen_status="unverified",
        clean_http_status=clean.http_status,
        decision=decision,
        tab_available=False,
    )


def _selected_standard_train(text: str) -> str | None:
    """Read an explicit Standard fare and a unique train ID from a selected row."""
    train_ids = re.findall(r"\b(?:ER|Eurostar)\s+(\d{4})\b", text, re.IGNORECASE)
    has_standard = any(
        line.strip().casefold() == "eurostar standard" for line in text.splitlines()
    )
    return train_ids[0] if len(train_ids) == 1 and has_standard else None


def probe_eurostar_clean_context(
    browser: Browser,
    search: EurostarSearch,
    *,
    timeout_ms: int = 15000,
) -> Callable[[str], CleanProbeResult]:
    """Build a guarded, read-only clean-session probe for Eurostar B19.5."""
    def _probe(url: str) -> CleanProbeResult:
        if url != search.address():
            return CleanProbeResult(http_status=None, blocked=True)
        http_status: int | None = None
        try:
            with browser.new_context(service_workers="block", accept_downloads=False) as context:
                page = context.new_page()
                response = page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
                http_status = response.status if response is not None else None
                if http_status == 403 or http_status in (401, 429):
                    return CleanProbeResult(http_status=http_status, blocked=True)
                if http_status != 200:
                    return CleanProbeResult(http_status=http_status)
                try:
                    page.locator('[data-testid="search-results-outbound-item"]').first.wait_for(
                        state="visible", timeout=min(timeout_ms, 8000),
                    )
                except Error:
                    pass
                out_results = read_eurostar_results(page, search=search, direction="outbound")
                selected_trains = {}
                if _url_matches_search(page.url, search, direction=None):
                    for direction in ("outbound", "inbound"):
                        row = page.locator(f'[data-testid="search-{direction}-basket-train-item"]:visible')
                        if row.count() == 1:
                            selected_trains[direction] = _selected_standard_train(row.inner_text(timeout=1000))
                restores_search = out_results.status in ("results", "sold_out", "no_trips")
                return CleanProbeResult(
                    http_status=http_status,
                    outbound_train=selected_trains.get("outbound"),
                    inbound_train=selected_trains.get("inbound"),
                    restores_search_context=restores_search,
                    blocked=False,
                )
        except Error:
            return CleanProbeResult(http_status=http_status)

    return _probe


def run_eurostar_b19(
    controller: BrowserController,
    tab_id: str,
    search: EurostarSearch,
    *,
    mode: Literal["auto", "learn", "replay"] = "auto",
    ask: AskModel | None = None,
    guide_root: Path = DEFAULT_GUIDE_ROOT,
    outbound_trip_id: str | None = None,
    inbound_trip_id: str | None = None,
    probe_clean: Callable[[str], CleanProbeResult] | None = None,
    max_model_calls: int = 9,
    max_steps: int = 20,
    timeout: float = 120.0,
) -> EurostarB19Result:
    """Orchestrate Eurostar B19: Guide check -> Learn/Replay -> Select -> Validate -> Reopen -> Save."""
    start = monotonic()
    existing_guide = load_latest_eurostar_guide(root=guide_root)

    resolved_mode: Literal["learn", "replay"]
    if mode == "auto":
        resolved_mode = "replay" if existing_guide is not None else "learn"
    else:
        resolved_mode = mode

    form_result = run_eurostar_form(
        controller,
        tab_id,
        search,
        mode=resolved_mode,
        ask=ask if resolved_mode == "learn" else None,
        guide=existing_guide if resolved_mode == "replay" else None,
        max_model_calls=max_model_calls,
        max_steps=max_steps,
        timeout=timeout,
        keep_active_on_success=True,
    )
    if form_result.status != "verified":
        return EurostarB19Result(
            mode=resolved_mode,
            status=form_result.status,
            steps=form_result.steps,
            model_calls=form_result.model_calls,
            tavily_calls=0,
            seconds=round(monotonic() - start, 2),
            handoff_reason=form_result.handoff_reason,
            tab_open=controller.tab_open,
            step_trace=form_result.step_trace,
        )

    sel_status, validation, sel_reason = select_and_validate_eurostar_round_trip(
        controller,
        tab_id,
        search,
        outbound_trip_id=outbound_trip_id,
        inbound_trip_id=inbound_trip_id,
    )

    reopen_outcome: EurostarReopenOutcome | None = None
    if probe_clean is not None and validation is not None:
        reopen_outcome = verify_eurostar_reopen(
            search=search,
            probe_clean=probe_clean,
            original_tab_open=controller.tab_open,
            original_tab_holds_selection=sel_status == "verified",
            expected_trains=(
                validation.outbound.details.trip_id, validation.inbound.details.trip_id,
            ),
        )

    # Always hand off the open result tab before returning (B07).
    if controller.tab_open and controller.state in (SessionState.ACTIVE, SessionState.STOPPED):
        controller.handoff()

    saved_path: Path | None = None
    if (
        resolved_mode == "learn"
        and sel_status == "verified"
        and validation is not None
        and validation.total_status == "verified"
        and form_result.model_calls <= max_model_calls
        and form_result.recorded_steps
    ):
        version = next_guide_version("eurostar", root=guide_root)
        new_guide = build_eurostar_guide(version=version, steps=form_result.recorded_steps)
        saved_path = save_eurostar_guide(new_guide, root=guide_root)

    return EurostarB19Result(
        mode=resolved_mode,
        status=sel_status,
        steps=form_result.steps,
        model_calls=form_result.model_calls,
        tavily_calls=0,
        seconds=round(monotonic() - start, 2),
        handoff_reason=controller.handoff_reason or sel_reason,
        validation=validation,
        reopen=reopen_outcome,
        guide_path=saved_path,
        tab_open=controller.tab_open,
        step_trace=form_result.step_trace,
    )
