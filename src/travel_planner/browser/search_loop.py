"""Bounded Browser Agent loop for the search fixture."""

from dataclasses import dataclass
from datetime import date
import math
from time import monotonic
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .contracts import BrowserAction, BrowserElement, BrowserObservation, PermissionDecision
from .decision import AskModel, InvalidProposal, ModelUnavailable, select_action
from .handoff import HandoffNotice, build_handoff_notice, handoff_reason

_SearchStatus = Literal[
    "verified", "invalid_proposal", "model_unavailable", "observation_failed",
    "verification_failed", "action_denied", "repeated_state", "step_limit",
    "timeout", "handoff", "payment",
]


class BrowserSearchGoal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    origin: str = Field(min_length=1, max_length=80)
    destination: str = Field(min_length=1, max_length=80)
    departure: date
    adults: int = Field(ge=1, le=9)
    return_date: date | None = None

    @model_validator(mode="after")
    def check_route(self) -> "BrowserSearchGoal":
        if self.origin.casefold() == self.destination.casefold():
            raise ValueError("Origin and destination must differ")
        if self.return_date is not None and self.return_date < self.departure:
            raise ValueError("Return date cannot precede departure")
        return self

    def fields(self) -> dict[str, str]:
        return {
            "Điểm đi": self.origin,
            "Điểm đến": self.destination,
            "Ngày đi": self.departure.isoformat(),
            "Ngày về": self.return_date.isoformat() if self.return_date else "",
            "Người lớn": str(self.adults),
        }


class SearchController(Protocol):
    def observe(self, tab_id: str) -> BrowserObservation: ...
    def preview_action(self, action: BrowserAction) -> PermissionDecision: ...
    def act(self, action: BrowserAction) -> PermissionDecision: ...
    def search_is_confirmed(self, tab_id: str, adults: int) -> bool: ...
    def stop(self) -> None: ...
    def handoff(self, *, terminal: bool = False) -> None: ...
    def capture_handoff_summary(self, message: str) -> bytes: ...


@dataclass(frozen=True)
class SearchRun:
    status: _SearchStatus
    steps: int
    model_calls: int
    observation: BrowserObservation | None = None
    handoff: HandoffNotice | None = None


def _find_field(observation: BrowserObservation, label: str, roles: set[str]) -> BrowserElement | None:
    matching = [item for item in observation.elements if item.label == label and item.role in roles]
    if len(matching) != 1 or matching[0].disabled:
        return None
    return matching[0]


def run_fixture_search(
    controller: SearchController,
    tab_id: str,
    goal: BrowserSearchGoal,
    ask_model: AskModel | None,
    *,
    max_steps: int = 8,
    timeout: float = 30,
    control_labels: dict[str, str] | None = None,
) -> SearchRun:
    """Verify each write against a new snapshot before exposing search."""
    if max_steps < 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("Step and time budgets must be positive")
    deadline = monotonic() + timeout
    labels = control_labels or {}
    fields = {labels.get(name, name): value for name, value in goal.fields().items()}
    submit_label = labels.get("Tìm chuyến", "Tìm chuyến")
    seen: set[tuple[str | None, ...]] = set()
    observation = None
    steps = model_calls = 0

    def done(status: _SearchStatus, handoff: HandoffNotice | None = None) -> SearchRun:
        if status != "verified" and handoff is None:
            try:
                controller.stop()
            except RuntimeError:
                pass  # The controller may already have stopped or lost its tab.
        return SearchRun(status, steps, model_calls, observation, handoff)

    def needs_handoff(snapshot: BrowserObservation) -> SearchRun | None:
        reason = handoff_reason(snapshot)
        if reason is None:
            return None
        notice = build_handoff_notice(snapshot, reason)
        controller.handoff(terminal=notice.terminal)
        try:
            screenshot = controller.capture_handoff_summary(notice.message)
        except RuntimeError:
            screenshot = None
        return done(
            "payment" if notice.terminal else "handoff",
            build_handoff_notice(snapshot, reason, screenshot_png=screenshot),
        )

    try:
        observation = controller.observe(tab_id)
        for _ in range(max_steps):
            handoff = needs_handoff(observation)
            if handoff:
                return handoff
            if monotonic() >= deadline:
                return done("timeout")

            inputs = {
                name: _find_field(observation, name, {"textbox", "searchbox", "spinbutton"})
                for name in fields
            }
            if any(field is None for field in inputs.values()):
                return done("observation_failed")
            state = tuple(field.value for field in inputs.values() if field is not None)
            if state in seen:
                return done("repeated_state")
            seen.add(state)

            proposals = [
                BrowserAction(tab_id, observation.snapshot_id, "fill", field.element_id, fields[name])
                for name, field in inputs.items()
                if field is not None and field.value != fields[name]
            ]
            if not proposals:
                submit = _find_field(observation, submit_label, {"button"})
                if submit is None:
                    return done("observation_failed")
                proposals.append(BrowserAction(tab_id, observation.snapshot_id, "click", submit.element_id))
            allowed = [action for action in proposals if controller.preview_action(action).allowed]
            if not allowed:
                return done("action_denied")
            remaining = deadline - monotonic()
            if remaining <= 0:
                return done("timeout")
            action = allowed[0]
            if ask_model is not None:
                model_calls += 1
                try:
                    action = select_action(
                        ask_model, goal=fields, observation=observation, allowed=allowed, timeout=remaining
                    )
                except InvalidProposal:
                    return done("invalid_proposal")
                except ModelUnavailable:
                    return done("timeout" if monotonic() >= deadline else "model_unavailable")
            if monotonic() >= deadline:
                return done("timeout")

            steps += 1
            if not controller.act(action).allowed:
                return done("action_denied")
            before = observation
            observation = controller.observe(tab_id)
            handoff = needs_handoff(observation)
            if handoff:
                return handoff
            if monotonic() >= deadline:
                return done("timeout")
            if action.kind == "click":
                still_correct = all(
                    (field := _find_field(observation, label, {"textbox", "searchbox", "spinbutton"}))
                    is not None and field.value == value
                    for label, value in fields.items()
                )
                confirmed = still_correct and controller.search_is_confirmed(tab_id, goal.adults)
                if monotonic() >= deadline:
                    return done("timeout")
                return done("verified" if confirmed else "verification_failed")
            acted_field = next(item for item in before.elements if item.element_id == action.element_id)
            observed_field = _find_field(observation, acted_field.label, {acted_field.role})
            if observed_field is None or observed_field.value != action.value:
                return done("verification_failed")
    except RuntimeError:
        return done("observation_failed")
    return done("step_limit")
