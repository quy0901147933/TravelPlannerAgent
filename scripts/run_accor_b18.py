"""Run Accor's guarded live search with Groq or deterministic smoke steps."""

import argparse
from dataclasses import asdict
from datetime import date
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
for site_packages in (PROJECT / ".venv" / "lib").glob("python*/site-packages"):
    sys.path.append(str(site_packages))

from playwright.sync_api import Error

from travel_planner.browser.accor import build_accor_search
from travel_planner.browser.accor_loop import run_accor_form
from travel_planner.browser.controller import BrowserController, SessionState


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("endpoint")
    parser.add_argument("--hotel-url")
    parser.add_argument("--check-in", required=True, type=date.fromisoformat)
    parser.add_argument("--check-out", required=True, type=date.fromisoformat)
    parser.add_argument("--adults", default=2, type=int)
    parser.add_argument("--rooms", default=1, type=int)
    parser.add_argument("--tab", choices=("new", "attach"), default="new")


def model():
    from dotenv import load_dotenv
    from groq import Groq
    from travel_planner.integrations.groq_browser import GroqBrowserDecider

    load_dotenv(PROJECT / ".env")
    return GroqBrowserDecider(Groq(max_retries=0))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument("--check-form", action="store_true")
    args = parser.parse_args()
    if not args.hotel_url:
        parser.error("--hotel-url is required")
    with BrowserController() as controller:
        try:
            request = build_accor_search(
                args.hotel_url, check_in=args.check_in, check_out=args.check_out,
                adults=args.adults, rooms=args.rooms,
            )
            ask = None if args.check_form else model()
            tab = controller.attach_accor(args.endpoint, request, new_tab=args.tab == "new")
            result = run_accor_form(controller, tab, ask=ask)
            verified = result.status == "submitted" and controller.wait_accor_summary(tab, require_results=True)
            if controller.state == SessionState.ACTIVE:
                controller.handoff()
            print(json.dumps({
                **asdict(result), "result_matches": verified, "tab_open": controller.tab_open,
                "tavily_calls": 0, "prompt_tokens": ask.prompt_tokens if ask else 0,
                "completion_tokens": ask.completion_tokens if ask else 0,
                "model_error": ask.last_error if ask else None,
            }))
            return 0 if verified else 1
        except (Error, RuntimeError, ValueError) as exc:
            print(json.dumps({"status": "failed", "error": type(exc).__name__, "tab_open": controller.tab_open}))
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
