"""Validate one model proposal against the operations supplied by Python."""

from collections.abc import Callable, Sequence
import json
from typing import Literal

from pydantic import BaseModel, ConfigDict

from ..prompts.browser_decide import BROWSER_DECISION_PROMPT
from .contracts import BrowserAction, BrowserObservation
from .sanitizer import serialize_observation

Messages = list[dict[str, str]]
AskModel = Callable[[Messages, float], str]


class InvalidProposal(ValueError):
    """The response did not identify a permitted operation."""


class ModelUnavailable(RuntimeError):
    """The model did not return a usable response."""


class _Proposal(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["fill", "click"]
    element_id: str


def select_action(
    ask: AskModel,
    *,
    goal: dict[str, str],
    observation: BrowserObservation,
    allowed: Sequence[BrowserAction],
    timeout: float,
) -> BrowserAction:
    if not allowed or timeout <= 0:
        raise ValueError("An offered action and positive timeout are required")
    payload = {
        "goal": goal,
        "observation": serialize_observation(observation),
        "allowed_actions": [
            {"kind": action.kind, "element_id": action.element_id, "value": action.value}
            for action in allowed
        ],
    }
    messages = [
        {"role": "system", "content": BROWSER_DECISION_PROMPT},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]
    reply = ask(messages, timeout)
    if not isinstance(reply, str) or len(reply) > 4096:
        raise InvalidProposal("Invalid model response")
    try:
        # Keep duplicate keys from silently overriding earlier choices.
        payload = json.loads(reply, object_pairs_hook=_unique_keys)
        proposal = _Proposal.model_validate(payload)
    except (ValueError, RecursionError):
        raise InvalidProposal("Invalid model response") from None
    for action in allowed:
        if action.kind == proposal.kind and action.element_id == proposal.element_id:
            return action
    raise InvalidProposal("The proposal was not offered")


def _unique_keys(items: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in items:
        if key in result:
            raise ValueError("Duplicate response key")
        result[key] = value
    return result
