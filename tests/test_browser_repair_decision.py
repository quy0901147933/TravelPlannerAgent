import json
import unittest

from travel_planner.browser.repair_decision import (
    MAX_REPAIR_RESPONSE_CHARS,
    InvalidRepairProposal,
    propose_repair_label,
)


class RepairDecisionTests(unittest.TestCase):
    def test_selects_valid_allowed_label_and_frames_untrusted_data(self) -> None:
        captured: dict[str, object] = {}

        def fake_ask(messages: list[dict[str, str]], timeout: float) -> str:
            captured["messages"] = messages
            captured["timeout"] = timeout
            return '{"label": "Tìm vé xe"}'

        result = propose_repair_label(
            fake_ask,
            step_id="submit-search",
            old_label="Tìm chuyến",
            allowed_labels=("Tìm chuyến", "Tìm vé xe", "Tra cứu"),
            timeout=5.0,
        )

        self.assertEqual(result, "Tìm vé xe")
        self.assertEqual(captured["timeout"], 5.0)
        messages = captured["messages"]
        self.assertIsInstance(messages, list)
        self.assertEqual(messages[0]["role"], "system")
        self.assertIn("untrusted data", messages[0]["content"].lower())
        user_payload = json.loads(messages[1]["content"])
        self.assertEqual(user_payload["step_id"], "submit-search")
        self.assertEqual(user_payload["old_label"], "Tìm chuyến")
        self.assertEqual(user_payload["allowed_labels"], ["Tìm vé xe", "Tra cứu"])

    def test_rejects_invalid_model_responses_without_leaking_output(self) -> None:
        cases = (
            ("outside_allowlist", '{"label": "Thanh toán ngay"}', "Thanh toán ngay"),
            ("extra_key", '{"label": "Tìm vé xe", "permission": "SECRET_GRANT"}', "SECRET_GRANT"),
            ("duplicate_key", '{"label": "Tìm vé xe", "label": "Tra cứu"}', "Tìm vé xe"),
            ("malformed_json", "not json SECRET_RAW_REPLY", "SECRET_RAW_REPLY"),
            ("markdown_wrapped", '```json\n{"label": "Tìm vé xe"}\n```', "Tìm vé xe"),
            ("non_object", '["Tìm vé xe"]', "Tìm vé xe"),
            ("non_string_label", '{"label": 123}', "123"),
            ("old_label", '{"label": "Tìm chuyến"}', "Tìm chuyến"),
            ("empty_response", "   ", ""),
            (
                "too_long",
                json.dumps({"label": "X" * (MAX_REPAIR_RESPONSE_CHARS + 20)}),
                "XXXXXXXX",
            ),
        )
        for name, raw_reply, canary in cases:
            with self.subTest(case=name):
                with self.assertRaises(InvalidRepairProposal) as ctx:
                    propose_repair_label(
                        lambda _msgs, _timeout, r=raw_reply: r,
                        step_id="submit-search",
                        old_label="Tìm chuyến",
                        allowed_labels=("Tìm vé xe", "Tra cứu"),
                        timeout=3.0,
                    )
                self.assertIsInstance(ctx.exception, ValueError)
                if canary and canary not in ("Tìm vé xe", "Tìm chuyến"):
                    self.assertNotIn(canary, str(ctx.exception))

    def test_rejects_no_choices_or_only_old_label_before_calling_model(self) -> None:
        called = False

        def should_not_call(_msgs: list[dict[str, str]], _timeout: float) -> str:
            nonlocal called
            called = True
            return '{"label": "Tra cứu"}'

        for labels in ((), ("Tìm chuyến",)):
            with self.subTest(labels=labels):
                with self.assertRaises(InvalidRepairProposal):
                    propose_repair_label(
                        should_not_call,
                        step_id="submit-search",
                        old_label="Tìm chuyến",
                        allowed_labels=labels,
                        timeout=3.0,
                    )
        self.assertFalse(called)
