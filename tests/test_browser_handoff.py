from dataclasses import FrozenInstanceError
import unittest

from travel_planner.browser.contracts import BrowserElement, BrowserObservation
from travel_planner.browser.handoff import (
    HANDOFF_PRIORITY,
    HandoffNotice,
    build_handoff_notice,
    handoff_reason,
)


def _obs(
    *signals: str,
    tab_id: str = "tab-1",
    url: str = "https://www.blablacar.fr/search",
    elements: tuple[BrowserElement, ...] = (),
) -> BrowserObservation:
    return BrowserObservation(
        tab_id=tab_id,
        url=url,
        snapshot_id="snap-1",
        elements=elements,
        results=(),
        handoff_signals=signals,  # type: ignore[arg-type]
    )


class BrowserHandoffTests(unittest.TestCase):
    def test_handoff_reason_returns_none_when_empty(self) -> None:
        self.assertIsNone(handoff_reason(_obs()))

    def test_handoff_reason_respects_priority_order(self) -> None:
        self.assertEqual(
            HANDOFF_PRIORITY,
            ("payment", "captcha", "2fa", "login", "sensitive_input"),
        )
        cases = (
            (("sensitive_input", "login", "2fa", "captcha", "payment"), "payment"),
            (("sensitive_input", "login", "2fa", "captcha"), "captcha"),
            (("sensitive_input", "login", "2fa"), "2fa"),
            (("sensitive_input", "login"), "login"),
            (("sensitive_input",), "sensitive_input"),
        )
        for signals, expected in cases:
            with self.subTest(signals=signals):
                self.assertEqual(handoff_reason(_obs(*signals)), expected)

    def test_build_handoff_notice_terminal_only_for_payment(self) -> None:
        for reason in HANDOFF_PRIORITY:
            with self.subTest(reason=reason):
                notice = build_handoff_notice(_obs(reason, tab_id="tab-42"), reason)
                self.assertIsInstance(notice, HandoffNotice)
                self.assertEqual(notice.tab_id, "tab-42")
                self.assertEqual(notice.reason, reason)
                self.assertEqual(notice.terminal, reason == "payment")
                self.assertIsNone(notice.screenshot_png)
                self.assertTrue(notice.message.strip())

    def test_screenshot_bytes_hidden_from_repr_and_notice_is_frozen(self) -> None:
        fake_png = b"\x89PNG\r\n\x1a\nFAKE_SAFE_CARD_CANARY"
        notice = build_handoff_notice(
            _obs(
                "login",
                elements=(BrowserElement("el-1", "textbox", "Điểm đi", value="VALUE_CANARY"),),
            ),
            "login",
            screenshot_png=fake_png,
        )
        self.assertEqual(notice.screenshot_png, fake_png)
        self.assertNotIn("FAKE_SAFE_CARD_CANARY", repr(notice))
        self.assertNotIn("VALUE_CANARY", notice.message)
        self.assertNotIn("blablacar.fr", notice.message)

        with self.assertRaises(FrozenInstanceError):
            notice.reason = "captcha"  # type: ignore[misc]

    def test_validation_rejects_invalid_reason_terminal_or_screenshot_type(self) -> None:
        with self.assertRaises(ValueError):
            build_handoff_notice(_obs("unknown"), "unknown")  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            build_handoff_notice(_obs("login"), "login", screenshot_png="not-bytes")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            HandoffNotice(tab_id="tab-1", reason="login", terminal=True, message="Invalid")
        with self.assertRaises(ValueError):
            HandoffNotice(tab_id="tab-1", reason="payment", terminal=False, message="Invalid")
