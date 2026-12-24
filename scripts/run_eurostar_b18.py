"""Run the Eurostar Browser Agent on an approved Edge CDP tab."""

import argparse
from dataclasses import asdict
from datetime import date
import json
import os
from pathlib import Path
import sys

from dotenv import load_dotenv
from groq import Groq
from playwright.sync_api import Error

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

from travel_planner.browser.controller import BrowserController
from travel_planner.browser.eurostar_loop import run_eurostar_search
from travel_planner.integrations.groq_browser import GroqBrowserDecider


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint")
    parser.add_argument("departure", type=date.fromisoformat)
    parser.add_argument("--resume-submit", action="store_true", help="Verify and submit the prepared form")
    args = parser.parse_args()
    load_dotenv(PROJECT / ".env")
    if not os.getenv("GROQ_API_KEY"):
        parser.error("Configure GROQ_API_KEY in the environment or project .env")
    if args.departure < date.today():
        parser.error("Departure must be today or later")

    with Groq() as client:
        ask = GroqBrowserDecider(client)
        with BrowserController() as controller:
            try:
                tab = controller.attach_provider(
                    args.endpoint, "eurostar", allow_actions=True, departure=args.departure,
                )
            except (Error, RuntimeError, ValueError):
                print(json.dumps({"status": "attach_failed"}))
                return 1
            result = run_eurostar_search(
                controller, tab, args.departure, ask, resume_submit=args.resume_submit,
            )
            print(json.dumps({
                **asdict(result), "prompt_tokens": ask.prompt_tokens,
                "completion_tokens": ask.completion_tokens, "tab_open": controller.tab_open,
                "model_error": ask.last_error,
            }))
    return 0 if result.status == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
