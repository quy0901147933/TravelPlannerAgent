"""Run the B16 provider smoke check from the project's Python environment."""

import argparse
import sys
from time import monotonic, sleep

from playwright.sync_api import Error

from travel_planner.browser.contracts import BrowserAction
from travel_planner.browser.controller import BrowserController, SessionState


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("provider", choices=("blablacar", "eurostar", "accor"))
    parser.add_argument("--hotel-url")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--auto-close", action="store_true")
    parser.add_argument("--fill-label", help="Exact label of an approved city field")
    parser.add_argument("--value", help="City to enter for the fill check")
    parser.add_argument("--click-label", action="append", default=[],
                        help="Exact label of an approved button. May be repeated.")
    args = parser.parse_args()
    if (args.fill_label is None) != (args.value is None):
        parser.error("--fill-label and --value must be provided together")

    with BrowserController(headless=args.headless) as controller:
        try:
            tab_id = controller.open_provider(args.provider, hotel_url=args.hotel_url)
        except (ValueError, Error) as exc:
            print(f"{args.provider} OPEN_FAILED ({type(exc).__name__})", file=sys.stderr)
            return 1
        result = controller.load_result
        assert result is not None
        print(f"{args.provider} navigate {result.code}")
        ok = result.allowed
        try:
            if result.allowed:
                snapshot = controller.observe(tab_id)
                print(f"observe {len(snapshot.elements)} controls, signals={snapshot.handoff_signals}")
                actions = [("fill", args.fill_label)]
                actions.extend(("click", label) for label in args.click_label)
                for kind, label in actions:
                    if label is None or controller.state != SessionState.ACTIVE:
                        continue
                    deadline = monotonic() + 5
                    while True:
                        matches = [
                            element for element in snapshot.elements
                            if element.label == label and not element.disabled
                        ]
                        if matches or monotonic() >= deadline or controller.state != SessionState.ACTIVE:
                            break
                        sleep(0.25)
                        snapshot = controller.observe(tab_id)
                    if len(matches) != 1:
                        print(f"{kind} CONTROL_NOT_UNIQUE count={len(matches)}")
                        ok = False
                        continue
                    decision = controller.act(BrowserAction(
                        tab_id, snapshot.snapshot_id, kind,
                        element_id=matches[0].element_id, value=args.value if kind == "fill" else None,
                    ))
                    print(f"{kind} {decision.code}")
                    ok = ok and decision.allowed
                    if controller.state == SessionState.ACTIVE:
                        snapshot = controller.observe(tab_id)
                if snapshot.handoff_signals:
                    print(f"final signals={snapshot.handoff_signals}")
                if controller.state != SessionState.ACTIVE:
                    ok = False
        except RuntimeError as exc:
            print(f"observe FAILED ({exc})")
            ok = False
        finally:
            if controller.state == SessionState.ACTIVE:
                controller.stop()
                print(f"stop tab_open={controller.tab_open}")
            if controller.tab_open:
                controller.handoff()
                print(f"handoff tab_open={controller.tab_open} state={controller.state.value}")
                if not args.auto_close and not args.headless:
                    try:
                        input("Tab is yours. Press Enter to close the session. ")
                    except EOFError:
                        pass
        controller.close()
        print(f"close tab_open={controller.tab_open}")
        return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
