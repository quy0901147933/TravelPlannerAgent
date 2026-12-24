"""Learn or replay the BlaBlaCar Bus B19 round-trip workflow in Edge CDP."""

import argparse
from datetime import date
import json
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
for site_packages in (PROJECT / ".venv" / "lib").glob("python*/site-packages"):
    sys.path.append(str(site_packages))

from playwright.sync_api import Error

from travel_planner.browser.blablacar_controls import APPROVED_CITIES
from travel_planner.browser.blablacar_workflow import run_blablacar_b19
from travel_planner.browser.guide_storage import DEFAULT_GUIDE_ROOT, load_blablacar_guide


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
    parser.add_argument("--outbound", required=True, type=date.fromisoformat)
    parser.add_argument("--inbound", required=True, type=date.fromisoformat)
    parser.add_argument("--adults", type=int, default=2)
    parser.add_argument("--mode", choices=("auto", "learn", "replay"), default="auto")
    parser.add_argument("--guide-dir", type=Path, default=DEFAULT_GUIDE_ROOT)
    parser.add_argument("--guide-version", type=int)
    parser.add_argument("--tab", choices=("new", "attach"), default="new")
    args = parser.parse_args()
    try:
        needs_model = args.mode == "learn" or (
            args.mode == "auto" and load_blablacar_guide(root=args.guide_dir, version=args.guide_version) is None
        )
        ask = model() if needs_model else None
        result = run_blablacar_b19(
            args.endpoint,
            origin=args.origin,
            destination=args.destination,
            outbound=args.outbound,
            inbound=args.inbound,
            adults=args.adults,
            mode=args.mode,
            ask=ask,
            guide_root=args.guide_dir,
            version=args.guide_version,
            new_tab=args.tab == "new",
        )
        result["prompt_tokens"] = ask.prompt_tokens if ask else 0
        result["completion_tokens"] = ask.completion_tokens if ask else 0
        result["model_error"] = ask.last_error if ask else None
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "verified" else 1
    except (Error, OSError, RuntimeError, ValueError) as exc:
        print(json.dumps({"status": "failed", "error": type(exc).__name__}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
