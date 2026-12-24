"""Versioned Guide Storage for Browser Agent workflows (B19.1)."""

from __future__ import annotations

import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EUROSTAR_STATIONS: dict[str, str] = {
    "Bruxelles-Midi": "8814001",
    "Paris Gare du Nord": "8727100",
}

EUROSTAR_STATION_QUERIES: dict[str, str] = {
    "Bruxelles-Midi": "Bruxelles",
    "Paris Gare du Nord": "Paris",
}

DEFAULT_GUIDE_ROOT = Path(__file__).resolve().parents[3] / "guide_storage"

_VERSION_FILE = re.compile(r"^workflow_v([1-9][0-9]*)\.json$")
_FORBIDDEN_SUBSTRINGS = (
    "cookie",
    "token",
    "session",
    "password",
    "authorization",
    "bearer ",
    "javascript:",
    "<script",
    "eval(",
    "exec(",
    "__import__",
    "http://",
    "https://",
)
_FORBIDDEN_ACTION_WORDS = (
    "payer",
    "payment",
    "checkout",
    "carte bancaire",
    "credit card",
    "cvv",
    "passager",
    "passenger details",
    "continuer vers le paiement",
)

SafeShortText = Annotated[str, Field(min_length=1, max_length=120)]
SafePrefix = Annotated[str, Field(max_length=120)]
InputKey = Literal["origin", "destination", "outbound", "inbound", "adults"]
ProviderName = Literal["eurostar", "accor", "blablacar"]
ControlRole = Literal["combobox", "button", "option", "textbox"]
StepSource = Literal["groq", "python"]


def _check_safe_text(value: str, *, field_name: str) -> None:
    if any(not ch.isprintable() for ch in value):
        raise ValueError(f"{field_name} contains non-printable characters")
    lowered = value.casefold()
    if any(marker in lowered for marker in _FORBIDDEN_SUBSTRINGS):
        raise ValueError(f"{field_name} contains forbidden secret, URL, or code content")
    if any(word in lowered for word in _FORBIDDEN_ACTION_WORDS):
        raise ValueError(f"{field_name} references a forbidden payment or booking step")


class GuideStep(BaseModel):
    """One declarative UI step in a provider Guide (never grants policy authority)."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    step_id: SafeShortText
    action: Literal["fill", "click"]
    role: ControlRole = "button"
    label_prefix: SafePrefix
    input_key: InputKey | None = None
    description: SafeShortText
    deterministic: bool = False
    learned_by: StepSource = "groq"

    @model_validator(mode="after")
    def validate_step_safety(self) -> "GuideStep":
        _check_safe_text(self.step_id, field_name="step_id")
        _check_safe_text(self.label_prefix, field_name="label_prefix")
        _check_safe_text(self.description, field_name="description")
        if self.action == "fill" and self.input_key not in ("origin", "destination"):
            raise ValueError("Fill steps must bind to an approved route input")
        if self.deterministic and self.learned_by != "python":
            raise ValueError("Deterministic follow-up steps must be marked learned_by='python'")
        return self


DEFAULT_EUROSTAR_STEPS: tuple[GuideStep, ...] = (
    GuideStep(
        step_id="enter_origin",
        action="fill",
        role="combobox",
        label_prefix="origin",
        input_key="origin",
        description="Enter origin city in origin field",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="select_origin",
        action="click",
        role="option",
        label_prefix="",
        input_key="origin",
        description="Select verified origin station suggestion",
        deterministic=True,
        learned_by="python",
    ),
    GuideStep(
        step_id="enter_destination",
        action="fill",
        role="combobox",
        label_prefix="destination",
        input_key="destination",
        description="Enter destination city in destination field",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="select_destination",
        action="click",
        role="option",
        label_prefix="",
        input_key="destination",
        description="Select verified destination station suggestion",
        deterministic=True,
        learned_by="python",
    ),
    GuideStep(
        step_id="open_outbound_calendar",
        action="click",
        role="button",
        label_prefix="Date du trajet aller,",
        input_key="outbound",
        description="Open departure calendar",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="select_outbound_date",
        action="click",
        role="button",
        label_prefix="",
        input_key="outbound",
        description="Select verified outbound travel date",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="open_inbound_calendar",
        action="click",
        role="button",
        label_prefix="Ajouter une date retour,",
        input_key="inbound",
        description="Open return calendar if needed",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="select_inbound_date",
        action="click",
        role="button",
        label_prefix="",
        input_key="inbound",
        description="Select verified return travel date",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="confirm_dates",
        action="click",
        role="button",
        label_prefix="OK",
        input_key="inbound",
        description="Confirm selected travel dates",
        deterministic=True,
        learned_by="python",
    ),
    GuideStep(
        step_id="open_passengers",
        action="click",
        role="button",
        label_prefix="1 adulte,",
        input_key="adults",
        description="Open passenger selector",
        deterministic=False,
        learned_by="groq",
    ),
    GuideStep(
        step_id="add_adult",
        action="click",
        role="button",
        label_prefix="Ajouter un adulte",
        input_key="adults",
        description="Increase adult passenger count",
        deterministic=True,
        learned_by="python",
    ),
    GuideStep(
        step_id="confirm_passengers",
        action="click",
        role="button",
        label_prefix="OK",
        input_key="adults",
        description="Confirm passenger count",
        deterministic=True,
        learned_by="python",
    ),
    GuideStep(
        step_id="submit_search",
        action="click",
        role="button",
        label_prefix="Rechercher",
        input_key=None,
        description="Submit verified round-trip search",
        deterministic=False,
        learned_by="groq",
    ),
)


class EurostarGuide(BaseModel):
    """Versioned, sanitized Guide for Eurostar round-trip search and reading.

    A Guide records verified UI interactions and validation rules. It never
    stores cookies, tokens, passenger data, or executable code, and cannot
    expand BrowserPolicy permissions.
    """

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    provider: Literal["eurostar"] = "eurostar"
    version: int = Field(ge=1)
    entry_url: Literal["https://www.eurostar.com/fr-fr"] = "https://www.eurostar.com/fr-fr"
    search_path: Literal["/search/fr-fr"] = "/search/fr-fr"
    supported_stations: dict[str, str] = Field(default_factory=lambda: dict(EUROSTAR_STATIONS))
    inputs: tuple[
        Literal["origin"],
        Literal["destination"],
        Literal["outbound"],
        Literal["inbound"],
        Literal["adults"],
    ] = ("origin", "destination", "outbound", "inbound", "adults")
    steps: tuple[GuideStep, ...] = DEFAULT_EUROSTAR_STEPS
    fare_class: Literal["Eurostar Standard"] = "Eurostar Standard"
    direct_only: bool = True
    price_unit: Literal["per_adult"] = "per_adult"
    stop_path: Literal["/search/fr-fr"] = "/search/fr-fr"

    @model_validator(mode="after")
    def validate_guide(self) -> "EurostarGuide":
        if self.supported_stations != EUROSTAR_STATIONS:
            raise ValueError("Guide stations must match the approved Eurostar station allowlist")
        if not self.steps:
            raise ValueError("Guide must define at least one step")
        step_ids = [step.step_id for step in self.steps]
        if len(set(step_ids)) != len(step_ids):
            raise ValueError("Guide step_ids must be unique")
        if self.steps[-1].step_id != "submit_search":
            raise ValueError("Guide must end with submit_search")
        return self


def build_eurostar_guide(
    *,
    version: int = 1,
    steps: tuple[GuideStep, ...] = DEFAULT_EUROSTAR_STEPS,
) -> EurostarGuide:
    return EurostarGuide(version=version, steps=steps)


def guide_path(
    provider: ProviderName,
    version: int,
    *,
    root: Path = DEFAULT_GUIDE_ROOT,
) -> Path:
    if provider not in ("eurostar", "accor", "blablacar"):
        raise ValueError("Unsupported guide provider")
    if type(version) is not int or version < 1:
        raise ValueError("Guide version must be a positive integer")
    return root / provider / f"workflow_v{version}.json"


def next_guide_version(
    provider: ProviderName,
    *,
    root: Path = DEFAULT_GUIDE_ROOT,
) -> int:
    directory = root / provider
    if not directory.is_dir():
        return 1
    versions = []
    for entry in directory.iterdir():
        match = _VERSION_FILE.fullmatch(entry.name)
        if match is not None and entry.is_file():
            versions.append(int(match.group(1)))
    return max(versions, default=0) + 1


def load_eurostar_guide(path: Path) -> EurostarGuide:
    return EurostarGuide.model_validate_json(path.read_bytes())


def _latest_path(provider: ProviderName, root: Path) -> Path | None:
    directory = guide_path(provider, 1, root=root).parent
    if not directory.is_dir():
        return None
    candidates = [
        (int(match.group(1)), entry)
        for entry in directory.iterdir()
        if (match := _VERSION_FILE.fullmatch(entry.name)) and entry.is_file()
    ]
    return max(candidates)[1] if candidates else None


class AccorStep(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    action: Literal["check_in", "check_out", "party", "submit"]
    learned_by: Literal["groq", "python"]


class AccorGuide(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    provider: Literal["accor"] = "accor"
    version: Annotated[int, Field(ge=1)]
    steps: tuple[AccorStep, ...]

    @model_validator(mode="after")
    def check_order(self) -> "AccorGuide":
        actions = tuple(step.action for step in self.steps)
        if set(actions) != {"check_in", "check_out", "party", "submit"} or len(actions) != 4:
            raise ValueError("An Accor Guide requires exactly one step per operation")
        if actions[-1] != "submit" or actions.index("check_in") > actions.index("check_out"):
            raise ValueError("Accor dates and submit are out of sequence")
        return self


def load_accor_guide(*, root: Path = DEFAULT_GUIDE_ROOT, version: int | None = None) -> AccorGuide | None:
    path = _latest_path("accor", root) if version is None else guide_path("accor", version, root=root)
    if path is None:
        return None
    guide = AccorGuide.model_validate_json(path.read_bytes())
    if path != guide_path("accor", guide.version, root=root):
        raise ValueError("Accor Guide version does not match the filename")
    return guide


def save_accor_guide(guide: AccorGuide, *, root: Path = DEFAULT_GUIDE_ROOT) -> Path:
    destination = guide_path("accor", guide.version, root=root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    # A reservation keeps cooperating writers from replacing this version. The
    # published filename is visible only after the complete payload is closed.
    reservation = destination.with_suffix(".lock")
    fd = os.open(reservation, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        if destination.exists():
            raise FileExistsError(destination)
        return _publish_guide(destination, (guide.model_dump_json(indent=2) + "\n").encode("utf-8"))
    finally:
        reservation.unlink()


class BlaBlaCarStep(BaseModel):
    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    action: Literal["origin", "destination", "departure_date", "passengers", "submit"]
    learned_by: Literal["groq", "python"]


class BlaBlaCarGuide(BaseModel):
    """Versioned, sanitized Guide for BlaBlaCar Bus single-leg form workflow."""

    model_config = ConfigDict(strict=True, frozen=True, extra="forbid")
    provider: Literal["blablacar"] = "blablacar"
    version: Annotated[int, Field(ge=1)]
    steps: tuple[BlaBlaCarStep, ...]

    @model_validator(mode="after")
    def check_order(self) -> "BlaBlaCarGuide":
        actions = tuple(step.action for step in self.steps)
        required = {"origin", "destination", "departure_date", "passengers", "submit"}
        if set(actions) != required or len(actions) != len(required):
            raise ValueError("A BlaBlaCar Guide requires exactly one step per form operation")
        if actions[-1] != "submit":
            raise ValueError("BlaBlaCar Guide must end with submit")
        return self


def load_blablacar_guide(*, root: Path = DEFAULT_GUIDE_ROOT, version: int | None = None) -> BlaBlaCarGuide | None:
    path = _latest_path("blablacar", root) if version is None else guide_path("blablacar", version, root=root)
    if path is None:
        return None
    guide = BlaBlaCarGuide.model_validate_json(path.read_bytes())
    if path != guide_path("blablacar", guide.version, root=root):
        raise ValueError("BlaBlaCar Guide version does not match the filename")
    return guide


def save_blablacar_guide(guide: BlaBlaCarGuide, *, root: Path = DEFAULT_GUIDE_ROOT) -> Path:
    destination = guide_path("blablacar", guide.version, root=root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    reservation = destination.with_suffix(".lock")
    fd = os.open(reservation, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(fd)
    try:
        if destination.exists():
            raise FileExistsError(destination)
        return _publish_guide(destination, (guide.model_dump_json(indent=2) + "\n").encode("utf-8"))
    finally:
        reservation.unlink()


def load_latest_eurostar_guide(
    *,
    root: Path = DEFAULT_GUIDE_ROOT,
) -> EurostarGuide | None:
    path = _latest_path("eurostar", root)
    return load_eurostar_guide(path) if path is not None else None


def save_eurostar_guide(
    guide: EurostarGuide,
    *,
    root: Path = DEFAULT_GUIDE_ROOT,
    overwrite: bool = False,
) -> Path:
    """Persist a verified Eurostar Guide safely across Linux, Windows, and WSL UNC paths."""
    destination = guide_path("eurostar", guide.version, root=root)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = (guide.model_dump_json(indent=2) + "\n").encode("utf-8")
    if not overwrite:
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_BINARY"):
            flags |= os.O_BINARY
        fd = os.open(destination, flags, 0o600)
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
        except BaseException:
            destination.unlink(missing_ok=True)
            raise
        return destination

    return _publish_guide(destination, payload)


def _publish_guide(destination: Path, payload: bytes) -> Path:
    handle = NamedTemporaryFile(mode="wb", dir=destination.parent, delete=False)
    temp = Path(handle.name)
    try:
        try:
            handle.write(payload)
            handle.flush()
        finally:
            handle.close()
        os.replace(temp, destination)
    finally:
        temp.unlink(missing_ok=True)
    return destination
