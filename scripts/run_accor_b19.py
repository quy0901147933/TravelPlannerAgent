"""Learn or replay an allowlisted Accor search in Edge."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path

from run_accor_b18 import arguments, model
from playwright.sync_api import Error

from travel_planner.browser.accor import extract_accor_hotel
from travel_planner.browser.accor_workflow import run_accor_b19
from travel_planner.browser.guide_storage import DEFAULT_GUIDE_ROOT, load_accor_guide
from travel_planner.research_models import ResearchSource, StayCandidate


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    arguments(parser)
    parser.add_argument("--stay-json", type=Path)
    parser.add_argument("--hotel-name", help="Expected property name for a manually supplied URL")
    parser.add_argument("--mode", choices=("learn", "replay", "auto"), default="auto")
    parser.add_argument("--guide-dir", type=Path, default=DEFAULT_GUIDE_ROOT)
    parser.add_argument("--guide-version", type=int)
    args = parser.parse_args()
    if bool(args.stay_json) == bool(args.hotel_url):
        parser.error("Provide exactly one of --hotel-url or --stay-json")
    try:
        if args.stay_json:
            candidate = StayCandidate.model_validate_json(args.stay_json.read_bytes())
        else:
            hotel = extract_accor_hotel(args.hotel_url)
            name = args.hotel_name or ({
                "1937": "ibis Paris Gare de Lyon Ledru Rollin 12th",
            }.get(hotel.hotel_id))
            if not name:
                parser.error("--hotel-name is required for this property")
            candidate = StayCandidate(name=name, source=ResearchSource(
                source_id="manual", url=hotel.property_url, searched_at=datetime.now(timezone.utc),
            ))
        needs_model = args.mode == "learn" or (
            args.mode == "auto" and load_accor_guide(root=args.guide_dir, version=args.guide_version) is None
        )
        ask = model() if needs_model else None
        result = run_accor_b19(
            args.endpoint, candidate, check_in=args.check_in, check_out=args.check_out,
            adults=args.adults, rooms=args.rooms, mode=args.mode, ask=ask,
            guide_root=args.guide_dir, version=args.guide_version, new_tab=args.tab == "new",
        )
        result["prompt_tokens"] = ask.prompt_tokens if ask else 0
        result["completion_tokens"] = ask.completion_tokens if ask else 0
        result["model_error"] = ask.last_error if ask else None
        print(json.dumps(result))
        return 0 if result["status"] == "verified" else 1
    except (Error, OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
