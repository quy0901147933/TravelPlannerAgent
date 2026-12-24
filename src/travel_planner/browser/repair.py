"""Propose one fixture label change and publish only after verification."""

from collections.abc import Callable
from dataclasses import dataclass
import os
from time import monotonic
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Literal

from .controller import BrowserController
from .decision import AskModel, ModelUnavailable
from .handoff import handoff_reason
from .repair_decision import InvalidRepairProposal, propose_repair_label
from .replay import fixture_labels, replay_fixture
from .search_loop import BrowserSearchGoal, run_fixture_search
from .workflow import BlaBlaCarWorkflow


@dataclass(frozen=True)
class RepairResult:
    status: Literal["published", "no_drift", "handoff"]
    workflow: BlaBlaCarWorkflow
    model_calls: int
    version_path: Path | None = None


def _publish_version(workflow: BlaBlaCarWorkflow, directory: Path) -> Path:
    destination = directory / f"{workflow.provider}.v{workflow.version}.json"
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(workflow.model_dump_json(indent=2) + "\n")
            handle.flush()
            # Publish atomically and fail if this version already exists.
            os.link(temp, destination)
        finally:
            temp.unlink(missing_ok=True)
    return destination


def repair_fixture(
    baseline: BlaBlaCarWorkflow,
    controller: BrowserController,
    tab_id: str,
    goal: BrowserSearchGoal,
    ask_model: AskModel,
    *,
    regression_passes: Callable[[BlaBlaCarWorkflow], bool],
    directory: Path,
    timeout: float = 15,
) -> RepairResult:
    """Only repair a single renamed control on a new, healthy fixture tab."""
    model_calls = 0

    def stop_for_user() -> RepairResult:
        if controller.tab_open:
            controller.handoff()
        return RepairResult("handoff", baseline, model_calls)

    observation = controller.observe(tab_id)
    if handoff_reason(observation) is not None:
        run_fixture_search(controller, tab_id, goal, None)
        return RepairResult("handoff", baseline, model_calls)

    labels = fixture_labels(controller, tab_id)
    drift = [(key, label) for key, label in labels.items() if label not in baseline.fixture_labels[key]]
    if not drift:
        return RepairResult("no_drift", baseline, model_calls)
    if len(drift) != 1 or len(labels) != len(baseline.fixture_labels) or drift[0][1] is None:
        return stop_for_user()

    step_id, observed_label = drift[0]
    assert observed_label is not None
    try:
        deadline = monotonic() + timeout
        model_calls += 1
        label = propose_repair_label(
            ask_model, step_id=step_id, old_label=baseline.fixture_labels[step_id][-1],
            allowed_labels=(observed_label,), timeout=timeout,
        )
        if label != observed_label or monotonic() >= deadline:
            return stop_for_user()
        update = baseline.model_dump()
        update["version"] += 1
        update["fixture_labels"][step_id] += (label,)
        candidate = BlaBlaCarWorkflow.model_validate(update)
        replay = replay_fixture(candidate, controller, tab_id, goal)
        if replay.status != "verified" or not regression_passes(candidate):
            return stop_for_user()
        path = _publish_version(candidate, directory)
    except (InvalidRepairProposal, ModelUnavailable, RuntimeError, ValueError, OSError):
        return stop_for_user()
    return RepairResult("published", candidate, model_calls, path)
