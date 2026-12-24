"""Run one guarded BlaBlaCar Bus search with Groq or deterministic smoke steps (--check-form)."""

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

from travel_planner.browser.blablacar_controls import APPROVED_CITIES, BlaBlaCarSearchRequest
from travel_planner.browser.blablacar_loop import run_blablacar_form
from travel_planner.browser.blablacar_workflow import validate_blablacar_leg
from travel_planner.browser.controller import BrowserController, SessionState


def model():
    from dotenv import load_dotenv
    from groq import Groq
    from travel_planner.integrations.groq_browser import GroqBrowserDecider

    load_dotenv(PROJECT / ".env")
    return GroqBrowserDecider(Groq(max_retries=0))


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint")
    parser.add_argument("--origin", default="Bruxelles", choices=APPROVED_CITIES)
    parser.add_argument("--destination", default="Paris", choices=APPROVED_CITIES)
    parser.add_argument("--date", required=True, type=date.fromisoformat)
    parser.add_argument("--adults", default=2, type=int)
    parser.add_argument("--tab", choices=("new", "attach"), default="new")
    parser.add_argument("--check-form", action="store_true")
    args = parser.parse_args()
    with BrowserController() as controller:
        try:
            goal = BlaBlaCarSearchRequest(
                origin=args.origin, destination=args.destination,
                departure=args.date, adults=args.adults,
            )
            ask = None if args.check_form else model()
            tab = controller.attach_blablacar(args.endpoint, goal, new_tab=args.tab == "new")
            result = run_blablacar_form(controller, tab, ask=ask)
            payload = {
                **asdict(result),
                "tab_open": controller.tab_open,
                "tavily_calls": 0,
                "prompt_tokens": ask.prompt_tokens if ask else 0,
                "completion_tokens": ask.completion_tokens if ask else 0,
                "model_error": ask.last_error if ask else None,
            }
            if result.status == "submitted":
                leg = controller.read_blablacar_leg(tab)
                if leg["status"] == "detail_read":
                    validated = validate_blablacar_leg(goal, leg)
                    payload["result_matches"] = validated["status"] == "verified"
                    payload["leg"] = validated
                else:
                    payload["result_matches"] = False
                    payload["leg"] = leg
            else:
                payload["result_matches"] = False
            if controller.state == SessionState.ACTIVE:
                controller.handoff()
            payload["tab_open"] = controller.tab_open
            print(json.dumps(payload, ensure_ascii=False, indent=2))
            return 0 if payload.get("result_matches") else 1
        except (Error, RuntimeError, ValueError) as exc:
            print(json.dumps({"status": "failed", "error": type(exc).__name__, "tab_open": controller.tab_open}))
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
