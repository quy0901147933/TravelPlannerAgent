"""One read-only BlaBlaCar Bus replay from a versioned workflow."""

import argparse
from datetime import date
from pathlib import Path

from playwright.sync_api import sync_playwright
from pydantic import ValidationError

from travel_planner.browser.replay import replay_public_search
from travel_planner.browser.search_loop import BrowserSearchGoal
from travel_planner.browser.workflow import load_workflow

_ROOT = Path(__file__).resolve().parents[1]
_BASELINE = _ROOT / "data/browser_workflows/blablacar_bus.v1.json"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument("--destination", required=True)
    parser.add_argument("--date", type=date.fromisoformat, required=True)
    parser.add_argument("--adults", type=int, default=2)
    parser.add_argument("--workflow", type=Path, default=_BASELINE)
    parser.add_argument("--headed", action="store_true")
    args = parser.parse_args()
    if args.date <= date.today():
        parser.error("Choose a future departure date")
    try:
        workflow = load_workflow(args.workflow)
        goal = BrowserSearchGoal(
            origin=args.origin, destination=args.destination, departure=args.date, adults=args.adults
        )
    except (OSError, ValidationError):
        parser.error("The workflow or search request is invalid")
    with sync_playwright() as pw, pw.chromium.launch(headless=not args.headed) as browser:
        context = browser.new_context(service_workers="block", accept_downloads=False)
        outcome = replay_public_search(context.new_page(), workflow, goal)
        print(f"Replay v{workflow.version}: {outcome.status}; HTTP {outcome.http_status}; Groq 0; Tavily 0")
        for offer in outcome.results.offers if outcome.results else ():
            amount = "unverified"
            if offer.party_price_cents is not None:
                euros, cents = divmod(offer.party_price_cents, 100)
                amount = f"{euros}.{cents:02d} EUR for {goal.adults} adults"
            print(f"{offer.trip_id} {offer.departure} {offer.label} | {amount} | {offer.availability}")
        if args.headed:
            try:
                input("Press Enter to close the browser. ")
            except EOFError:
                pass
    return 0 if outcome.status in {"results", "no_trips", "sold_out"} else 2


if __name__ == "__main__":
    raise SystemExit(main())
