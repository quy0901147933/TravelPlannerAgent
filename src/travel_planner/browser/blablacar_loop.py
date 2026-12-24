"""Run one guarded BlaBlaCar Bus form search with a model, a Guide, or smoke steps.

Boundary: Groq is ONLY ever consulted for form steps and stops immediately
when `submit` is executed. Reading /search results and /trip details is 100%
Python + Policy (0 Groq).
"""

from dataclasses import dataclass
from time import monotonic, sleep
from uuid import uuid4

from playwright.sync_api import Error

from .contracts import BrowserAction, BrowserElement, BrowserObservation
from .controller import BlaBlaCarActionError, BrowserController, SessionState
from .decision import AskModel, InvalidProposal, ModelUnavailable, select_action

DESCRIPTIONS = {
    "origin": "Set and confirm the requested departure city",
    "destination": "Set and confirm the requested destination city",
    "departure_date": "Set the requested departure date",
    "passengers": "Set the requested adult passenger count",
    "submit": "Search bus trips with the verified route, date, and passengers",
}


@dataclass(frozen=True)
class BlaBlaCarRun:
    status: str
    steps: tuple[tuple[str, str], ...]
    model_calls: int
    seconds: float
    reason: str | None = None


def run_blablacar_form(
    controller: BrowserController,
    tab_id: str,
    *,
    ask: AskModel | None = None,
    replay: tuple[str, ...] | None = None,
    max_calls: int = 20,
) -> BlaBlaCarRun:
    if not 1 <= max_calls <= 20 or (ask is not None and replay is not None):
        raise ValueError("Invalid BlaBlaCar search mode")
    start = monotonic()
    deadline = start + 120
    trace: list[tuple[str, str]] = []
    calls = 0

    def finish(status: str, reason: str | None = None) -> BlaBlaCarRun:
        if status != "submitted" and controller.tab_open and controller.state == SessionState.ACTIVE:
            controller.handoff()
        return BlaBlaCarRun(
            status,
            tuple(trace),
            calls,
            round(monotonic() - start, 2),
            controller.handoff_reason or reason,
        )

    wait_until = start + 12
    order = iter(replay or ())
    pending = next(order, None)
    last_step = "init"
    if controller.state != SessionState.ACTIVE:
        return finish("handoff")
    try:
        while monotonic() < deadline and len(trace) < 20:
            steps = controller.blablacar_steps(tab_id)
            if not steps:
                if monotonic() >= wait_until:
                    break
                sleep(0.2)
                continue
            actor = "python"
            if "cookies" in steps:
                step = "cookies"
            elif "partner_accommodation" in steps:
                step = "partner_accommodation"
            elif replay is not None:
                if pending not in steps:
                    if monotonic() < wait_until:
                        sleep(0.2)
                        continue
                    return finish("repair_needed", "GUIDE_STEP_UNAVAILABLE")
                step = pending
                pending = next(order, None)
            elif ask is None:
                step = steps[0]
            else:
                if calls >= max_calls:
                    return finish("limit", "MODEL_BUDGET")
                snapshot = uuid4().hex
                view = BrowserObservation(
                    tab_id,
                    "https://www.blablacar.fr/",
                    snapshot,
                    tuple(BrowserElement(item, "button", DESCRIPTIONS[item]) for item in steps),
                    (),
                )
                offered = tuple(BrowserAction(tab_id, snapshot, "click", item) for item in steps)
                calls += 1
                try:
                    step = select_action(
                        ask,
                        goal={"operation": "Search buses for the validated BlaBlaCar Bus request"},
                        observation=view,
                        allowed=offered,
                        timeout=min(15, deadline - monotonic()),
                    ).element_id
                except InvalidProposal:
                    continue
                actor = "groq"

            last_step = step
            controller.act_blablacar(tab_id, step, deadline=deadline)
            trace.append((step, actor))
            if step == "submit":
                return finish("submitted")
            wait_until = min(deadline, monotonic() + 8)
    except ModelUnavailable:
        return finish("model_unavailable", "MODEL_UNAVAILABLE")
    except BlaBlaCarActionError as exc:
        if controller.state == SessionState.HANDED_OFF:
            return finish("handoff")
        return finish("browser_unavailable", exc.code)
    except (Error, RuntimeError, ValueError) as exc:
        if controller.state == SessionState.HANDED_OFF:
            return finish("handoff")
        return finish("browser_unavailable", f"BLABLACAR_{type(exc).__name__}:{last_step}")
    return finish("repair_needed" if replay is not None else "limit", "CONTROL_OR_TIME_LIMIT")
