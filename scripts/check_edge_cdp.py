"""Observe an approved tab on the Windows Edge CDP endpoint."""

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from playwright.sync_api import Error

from travel_planner.browser.controller import BrowserController


def main() -> int:
    if "--check-form" in sys.argv[1:]:
        if len(sys.argv) < 3 or sys.argv[2] not in ("accor", "blablacar"):
            print("--check-form requires the accor or blablacar provider", file=sys.stderr)
            return 2
        provider = sys.argv[2]
        del sys.argv[2]
        if provider == "accor":
            from run_accor_b18 import main as provider_main
        else:
            from run_blablacar_b18 import main as provider_main
        return provider_main()

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint")
    parser.add_argument("provider", choices=("blablacar", "eurostar", "accor"))
    parser.add_argument("--hotel-url")
    args = parser.parse_args()
    with BrowserController() as controller:
        try:
            tab_id = controller.attach_provider(args.endpoint, args.provider, hotel_url=args.hotel_url)
            view = controller.observe(tab_id)
        except (ValueError, RuntimeError, Error) as exc:
            print(f"{args.provider} CDP check failed ({type(exc).__name__})", file=sys.stderr)
            return 1
        print(f"{args.provider} state={controller.state.value} "
              f"controls={len(view.elements)} handoff={controller.handoff_reason or 'none'} "
              f"tab_open={controller.tab_open}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
