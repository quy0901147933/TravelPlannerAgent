"""Pure safe-handoff helpers for Browser Agent (B07).

Callers capture ONLY a summary card built from safe enums/values on a separate
blank page. Never pass or send raw DOM screenshots containing sensitive data.
"""

from dataclasses import dataclass, field

from .contracts import BrowserObservation, HandoffSignal

HANDOFF_PRIORITY: tuple[HandoffSignal, ...] = (
    "payment",
    "captcha",
    "2fa",
    "login",
    "sensitive_input",
)

_HANDOFF_MESSAGES: dict[HandoffSignal, str] = {
    "payment": (
        "Đã dừng phiên tại bước thanh toán. "
        "Người dùng tự kiểm tra và hoàn tất trên tab đang mở."
    ),
    "captcha": (
        "Phát hiện CAPTCHA. Đã tạm dừng thao tác; "
        "vui lòng hoàn tất xác minh rồi trả quyền để tiếp tục."
    ),
    "2fa": (
        "Phát hiện bước xác thực 2FA/OTP. Đã tạm dừng thao tác; "
        "vui lòng tự xác thực rồi trả quyền để tiếp tục."
    ),
    "login": (
        "Phát hiện bước đăng nhập. Đã tạm dừng thao tác; "
        "vui lòng tự đăng nhập rồi trả quyền để tiếp tục."
    ),
    "sensitive_input": (
        "Phát hiện trường dữ liệu nhạy cảm. Đã tạm dừng thao tác; "
        "vui lòng tự nhập rồi trả quyền để tiếp tục."
    ),
}


@dataclass(frozen=True)
class HandoffNotice:
    tab_id: str
    reason: HandoffSignal
    terminal: bool
    screenshot_png: bytes | None = field(default=None, repr=False)
    message: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.tab_id, str) or not self.tab_id.strip():
            raise ValueError("tab_id must be a non-empty string")
        if self.reason not in _HANDOFF_MESSAGES:
            raise ValueError("Unsupported handoff reason")
        expected_terminal = self.reason == "payment"
        if not isinstance(self.terminal, bool) or self.terminal != expected_terminal:
            raise ValueError("terminal must be True if and only if reason is 'payment'")
        if self.screenshot_png is not None and not isinstance(self.screenshot_png, bytes):
            raise TypeError("screenshot_png must be bytes or None")
        if not isinstance(self.message, str) or not self.message.strip():
            raise ValueError("message must be a non-empty string")


def handoff_reason(observation: BrowserObservation) -> HandoffSignal | None:
    """Return the highest-priority handoff signal present in the observation."""
    present = set(observation.handoff_signals)
    for signal in HANDOFF_PRIORITY:
        if signal in present:
            return signal
    return None


def build_handoff_notice(
    observation: BrowserObservation,
    reason: HandoffSignal,
    *,
    screenshot_png: bytes | None = None,
) -> HandoffNotice:
    """Build an immutable handoff notice from safe enum metadata only."""
    if reason not in _HANDOFF_MESSAGES:
        raise ValueError("Unsupported handoff reason")
    if screenshot_png is not None and not isinstance(screenshot_png, bytes):
        raise TypeError("screenshot_png must be bytes or None")
    return HandoffNotice(
        tab_id=observation.tab_id,
        reason=reason,
        terminal=reason == "payment",
        screenshot_png=screenshot_png,
        message=_HANDOFF_MESSAGES[reason],
    )
