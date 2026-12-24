"""Pure reopen classification for Browser Agent (B13).

Callers verify links in a fresh Playwright BrowserContext and supply the
resulting match state. This module never logs DOM/URLs or clicks booking buttons.
"""

from dataclasses import dataclass
from typing import Literal

ReopenTarget = Literal["ticket", "room"]
CleanMatch = Literal["full", "identity", "none", "unknown"]
ReopenKind = Literal["booking", "current_tab", "search"]

LABEL_BOOK_TICKET = "Đặt vé"
LABEL_BOOK_ROOM = "Đặt phòng"
LABEL_CONTINUE_CURRENT_TAB = "Tiếp tục trong tab đang mở"
LABEL_SEARCH = "Tra cứu"

_VALID_TARGETS = frozenset({"ticket", "room"})
_VALID_CLEAN_MATCHES = frozenset({"full", "identity", "none", "unknown"})
_VALID_KINDS = frozenset({"booking", "current_tab", "search"})


def _normalize_reselection(reselection: tuple[str, ...]) -> tuple[str, ...]:
    if not isinstance(reselection, tuple):
        raise TypeError("reselection must be a tuple of strings")
    cleaned: list[str] = []
    for item in reselection:
        if not isinstance(item, str):
            raise TypeError("reselection entries must be strings")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in item):
            raise ValueError("reselection entries must not contain control characters")
        if "://" in item:
            raise ValueError("reselection entries must not contain URLs")
        normalized = " ".join(item.split())
        if not normalized:
            raise ValueError("reselection entries must be non-empty")
        cleaned.append(normalized)
    return tuple(dict.fromkeys(cleaned))


@dataclass(frozen=True)
class ReopenDecision:
    kind: ReopenKind
    label: str
    reselection: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if self.kind not in _VALID_KINDS:
            raise ValueError("Unsupported reopen decision kind")
        if not isinstance(self.label, str):
            raise TypeError("label must be a string")
        if self.kind == "booking" and self.label not in (LABEL_BOOK_TICKET, LABEL_BOOK_ROOM):
            raise ValueError("Invalid label for booking reopen decision")
        if self.kind == "current_tab" and self.label != LABEL_CONTINUE_CURRENT_TAB:
            raise ValueError("Invalid label for current_tab reopen decision")
        if self.kind == "search" and self.label != LABEL_SEARCH:
            raise ValueError("Invalid label for search reopen decision")
        cleaned = _normalize_reselection(self.reselection)
        if cleaned != self.reselection:
            raise ValueError("reselection entries must be normalized and unique")
        if self.kind != "booking" and self.reselection:
            raise ValueError("Only booking decisions may carry reselection conditions")


def classify_reopen(
    *,
    target: ReopenTarget,
    clean_match: CleanMatch,
    tab_matches: bool,
    tab_open: bool,
    reselection: tuple[str, ...] = (),
) -> ReopenDecision:
    """Classify the safest reopen action from clean-session and tab verification."""
    if target not in _VALID_TARGETS:
        raise ValueError("target must be 'ticket' or 'room'")
    if clean_match not in _VALID_CLEAN_MATCHES:
        raise ValueError("clean_match must be 'full', 'identity', 'none', or 'unknown'")
    if not isinstance(tab_matches, bool) or not isinstance(tab_open, bool):
        raise TypeError("tab_matches and tab_open must be booleans")

    cleaned_reselection = _normalize_reselection(reselection)
    if clean_match == "full" and cleaned_reselection:
        raise ValueError("clean_match='full' cannot require reselection")

    booking_label = LABEL_BOOK_TICKET if target == "ticket" else LABEL_BOOK_ROOM

    if clean_match == "full":
        return ReopenDecision(kind="booking", label=booking_label, reselection=())

    if tab_open and tab_matches:
        return ReopenDecision(
            kind="current_tab",
            label=LABEL_CONTINUE_CURRENT_TAB,
            reselection=(),
        )

    if clean_match == "identity" and cleaned_reselection:
        return ReopenDecision(
            kind="booking",
            label=booking_label,
            reselection=cleaned_reselection,
        )

    return ReopenDecision(kind="search", label=LABEL_SEARCH, reselection=())
