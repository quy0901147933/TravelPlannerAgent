"""Run one guarded Accor search with a model, a Guide, or fixed smoke steps."""

from dataclasses import dataclass
from time import monotonic, sleep
from uuid import uuid4

from playwright.sync_api import Error

from .contracts import BrowserAction, BrowserElement, BrowserObservation
from .controller import AccorActionError, BrowserController, SessionState
from .decision import AskModel, InvalidProposal, ModelUnavailable, select_action


DESCRIPTIONS = {
    "check_in": "Set the requested check-in date",
    "check_out": "Set the requested check-out date",
    "party": "Set the requested room occupancy",
    "submit": "Search with the verified dates and occupancy",
}


@dataclass(frozen=True)
class AccorRun:
    status: str
    steps: tuple[tuple[str, str], ...]
    model_calls: int
    seconds: float
    reason: str | None = None


def run_accor_form(
    controller: BrowserController, tab_id: str, *, ask: AskModel | None = None,
    replay: tuple[str, ...] | None = None, max_calls: int = 20,
) -> AccorRun:
    if not 1 <= max_calls <= 20 or (ask is not None and replay is not None):
        raise ValueError("Invalid Accor search mode")
    start = monotonic()
    deadline = start + 120
    trace: list[tuple[str, str]] = []
    calls = 0

    def finish(status: str, reason: str | None = None) -> AccorRun:
        if status != "submitted" and controller.tab_open and controller.state == SessionState.ACTIVE:
            controller.handoff()
        return AccorRun(status, tuple(trace), calls, round(monotonic() - start, 2),
                        controller.handoff_reason or reason)

    wait_until = start + 12
    order = iter(replay or ())
    pending = next(order, None)
    last_step = "init"
    if controller.state != SessionState.ACTIVE:
        return finish("handoff")
    try:
        while monotonic() < deadline and len(trace) < 20:
            steps = controller.accor_steps(tab_id)
            if not steps:
                if monotonic() >= wait_until:
                    break
                sleep(0.2)
                continue
            actor = "python"
            if "cookies" in steps:
                step = "cookies"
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
                view = BrowserObservation(tab_id, "https://all.accor.com/", snapshot, tuple(
                    BrowserElement(step, "button", DESCRIPTIONS[step]) for step in steps
                ), ())
                offered = tuple(BrowserAction(tab_id, snapshot, "click", step) for step in steps)
                calls += 1
                try:
                    step = select_action(
                        ask, goal={"operation": "Search rooms for the validated Accor request"},
                        observation=view, allowed=offered, timeout=min(15, deadline - monotonic()),
                    ).element_id
                except InvalidProposal:
                    continue
                actor = "groq"

            last_step = step
            controller.act_accor(tab_id, step, deadline=deadline)
            trace.append((step, actor))
            if step == "submit":
                return finish("submitted")
            wait_until = min(deadline, monotonic() + 8)
    except ModelUnavailable:
        return finish("model_unavailable", "MODEL_UNAVAILABLE")
    except AccorActionError as exc:
        if controller.state == SessionState.HANDED_OFF:
            return finish("handoff")
        return finish("browser_unavailable", exc.code)
    except (Error, RuntimeError, ValueError) as exc:
        if controller.state == SessionState.HANDED_OFF:
            return finish("handoff")
        return finish("browser_unavailable", f"ACCOR_{type(exc).__name__}:{last_step}")
    return finish("repair_needed" if replay is not None else "limit", "CONTROL_OR_TIME_LIMIT")
