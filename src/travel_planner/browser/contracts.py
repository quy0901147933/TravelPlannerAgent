"""Shared Browser Agent types. Controller and DOM metadata stay internal."""

from dataclasses import dataclass
from typing import Literal

ActionKind = Literal["navigate", "click", "fill"]
HandoffSignal = Literal["login", "2fa", "captcha", "payment", "sensitive_input"]


@dataclass(frozen=True)
class BrowserElement:
    element_id: str
    role: str
    label: str
    value: str | None = None
    disabled: bool = False
    checked: bool | None = None
    result_id: str | None = None


@dataclass(frozen=True)
class BrowserResultCard:
    result_id: str
    title: str
    price_text: str | None = None
    details: str = ""
    action_element_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class BrowserObservation:
    """Sanitized data only. Element IDs belong to this tab and snapshot."""

    tab_id: str
    url: str
    snapshot_id: str
    elements: tuple[BrowserElement, ...]
    results: tuple[BrowserResultCard, ...]
    handoff_signals: tuple[HandoffSignal, ...] = ()
    redacted_field_count: int = 0


@dataclass(frozen=True)
class BrowserAction:
    tab_id: str
    snapshot_id: str
    kind: ActionKind
    element_id: str | None = None
    value: str | None = None
    url: str | None = None

    def __post_init__(self) -> None:
        if not self._has_text(self.tab_id) or not self._has_text(self.snapshot_id):
            raise ValueError("A tab and snapshot are required")
        if self.kind == "navigate":
            if not self._has_text(self.url) or self.element_id is not None or self.value is not None:
                raise ValueError("Navigate requires only a URL")
            return
        if self.kind not in ("click", "fill"):
            raise ValueError("Unsupported action kind")
        if not self._has_text(self.element_id) or self.url is not None:
            raise ValueError("Click or fill requires an element ID and no URL")
        if self.kind == "fill" and not isinstance(self.value, str):
            raise ValueError("Fill requires a string value")
        if self.kind == "click" and self.value is not None:
            raise ValueError("Click takes no value")

    @staticmethod
    def _has_text(value: object) -> bool:
        return isinstance(value, str) and bool(value.strip())


@dataclass(frozen=True)
class PermissionDecision:
    allowed: bool
    code: str
    reason: str
