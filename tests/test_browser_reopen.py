from dataclasses import FrozenInstanceError
import unittest

from travel_planner.browser.reopen import (
    LABEL_BOOK_ROOM,
    LABEL_BOOK_TICKET,
    LABEL_CONTINUE_CURRENT_TAB,
    LABEL_SEARCH,
    ReopenDecision,
    classify_reopen,
)


class BrowserReopenTests(unittest.TestCase):
    def test_full_clean_match_always_returns_booking_for_ticket_and_room(self) -> None:
        for target, expected_label in (("ticket", LABEL_BOOK_TICKET), ("room", LABEL_BOOK_ROOM)):
            for tab_open, tab_matches in ((True, True), (False, False), (False, True)):
                with self.subTest(target=target, tab_open=tab_open, tab_matches=tab_matches):
                    decision = classify_reopen(
                        target=target,
                        clean_match="full",
                        tab_matches=tab_matches,
                        tab_open=tab_open,
                    )
                    self.assertEqual(
                        decision,
                        ReopenDecision(kind="booking", label=expected_label, reselection=()),
                    )

    def test_identity_match_prefers_open_matching_tab_over_booking_with_reselection(self) -> None:
        decision = classify_reopen(
            target="room",
            clean_match="identity",
            tab_matches=True,
            tab_open=True,
            reselection=("ngày nhận phòng", "số khách"),
        )
        self.assertEqual(
            decision,
            ReopenDecision(kind="current_tab", label=LABEL_CONTINUE_CURRENT_TAB, reselection=()),
        )

    def test_identity_match_with_reselection_returns_booking_when_tab_unavailable(self) -> None:
        for target, expected_label in (("ticket", LABEL_BOOK_TICKET), ("room", LABEL_BOOK_ROOM)):
            for tab_open, tab_matches in ((False, False), (False, True), (True, False)):
                with self.subTest(target=target, tab_open=tab_open, tab_matches=tab_matches):
                    decision = classify_reopen(
                        target=target,
                        clean_match="identity",
                        tab_matches=tab_matches,
                        tab_open=tab_open,
                        reselection=("  ngày đi ", "số khách", "ngày đi"),
                    )
                    self.assertEqual(
                        decision,
                        ReopenDecision(
                            kind="booking",
                            label=expected_label,
                            reselection=("ngày đi", "số khách"),
                        ),
                    )

    def test_identity_without_reselection_or_matching_tab_falls_back_to_search(self) -> None:
        for tab_open, tab_matches in ((False, False), (False, True), (True, False)):
            with self.subTest(tab_open=tab_open, tab_matches=tab_matches):
                decision = classify_reopen(
                    target="ticket",
                    clean_match="identity",
                    tab_matches=tab_matches,
                    tab_open=tab_open,
                    reselection=(),
                )
                self.assertEqual(
                    decision,
                    ReopenDecision(kind="search", label=LABEL_SEARCH, reselection=()),
                )

    def test_none_and_unknown_never_grant_booking_and_respect_tab_state(self) -> None:
        for clean_match in ("none", "unknown"):
            with self.subTest(clean_match=clean_match, case="open_matching_tab"):
                decision = classify_reopen(
                    target="ticket",
                    clean_match=clean_match,
                    tab_matches=True,
                    tab_open=True,
                    reselection=("ngày đi",),
                )
                self.assertEqual(
                    decision,
                    ReopenDecision(
                        kind="current_tab",
                        label=LABEL_CONTINUE_CURRENT_TAB,
                        reselection=(),
                    ),
                )
            for tab_open, tab_matches in ((False, True), (True, False), (False, False)):
                with self.subTest(
                    clean_match=clean_match, tab_open=tab_open, tab_matches=tab_matches
                ):
                    decision = classify_reopen(
                        target="room",
                        clean_match=clean_match,
                        tab_matches=tab_matches,
                        tab_open=tab_open,
                        reselection=("ngày nhận phòng",),
                    )
                    self.assertEqual(
                        decision,
                        ReopenDecision(kind="search", label=LABEL_SEARCH, reselection=()),
                    )

    def test_validation_and_immutability(self) -> None:
        with self.assertRaises(ValueError):
            classify_reopen(
                target="flight",  # type: ignore[arg-type]
                clean_match="full",
                tab_matches=False,
                tab_open=False,
            )
        with self.assertRaises(ValueError):
            classify_reopen(
                target="ticket",
                clean_match="partial",  # type: ignore[arg-type]
                tab_matches=False,
                tab_open=False,
            )
        with self.assertRaises(TypeError):
            classify_reopen(
                target="ticket",
                clean_match="none",
                tab_matches=1,  # type: ignore[arg-type]
                tab_open=True,
            )
        with self.assertRaises(TypeError):
            classify_reopen(
                target="ticket",
                clean_match="identity",
                tab_matches=False,
                tab_open=False,
                reselection=["ngày đi"],  # type: ignore[arg-type]
            )
        with self.assertRaises(ValueError):
            classify_reopen(
                target="ticket",
                clean_match="full",
                tab_matches=False,
                tab_open=False,
                reselection=("ngày đi",),
            )
        for bad_item in ("", "   ", "ngày\nđi", "https://all.accor.com/hotel/1937"):
            with self.subTest(bad_item=bad_item):
                with self.assertRaises(ValueError):
                    classify_reopen(
                        target="room",
                        clean_match="identity",
                        tab_matches=False,
                        tab_open=False,
                        reselection=(bad_item,),
                    )

        decision = classify_reopen(
            target="room",
            clean_match="full",
            tab_matches=False,
            tab_open=False,
        )
        with self.assertRaises(FrozenInstanceError):
            decision.kind = "search"  # type: ignore[misc]
