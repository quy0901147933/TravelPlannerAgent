"""Run Eurostar B19 Learn / Replay round-trip workflow on an approved Edge CDP tab."""

from __future__ import annotations

import argparse
from datetime import date
import json
import os
from pathlib import Path
import sys

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))
for _venv_sp in sorted((PROJECT / ".venv" / "lib").glob("python*/site-packages")):
    if str(_venv_sp) not in sys.path:
        sys.path.append(str(_venv_sp))

from dotenv import load_dotenv
from groq import Groq
from playwright.sync_api import Error

from travel_planner.browser.controller import BrowserController
from travel_planner.browser.eurostar import EurostarSearch
from travel_planner.browser.eurostar_workflow import (
    probe_eurostar_clean_context,
    run_eurostar_b19,
)
from travel_planner.browser.guide_storage import (
    DEFAULT_GUIDE_ROOT,
    load_latest_eurostar_guide,
)
from travel_planner.integrations.groq_browser import GroqBrowserDecider


def _serialize_result(result, *, prompt_tokens: int, completion_tokens: int, model_error: str | None) -> dict:
    payload: dict = {
        "mode": result.mode,
        "status": result.status,
        "steps": result.steps,
        "model_calls": result.model_calls,
        "tavily_calls": result.tavily_calls,
        "seconds": result.seconds,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "model_error": model_error,
        "handoff_reason": result.handoff_reason,
        "guide_path": str(result.guide_path) if result.guide_path else None,
        "tab_open": result.tab_open,
        "step_trace": list(result.step_trace),
    }
    if result.validation is not None:
        v = result.validation
        payload["validation"] = {
            "status": v.status,
            "total_status": v.total_status,
            "fees_status": v.fees_status,
            "outbound_trip_id": v.outbound.details.trip_id,
            "outbound_per_adult": str(v.outbound.validation.quote.amount),
            "outbound_group": str(v.outbound_group_amount),
            "inbound_trip_id": v.inbound.details.trip_id,
            "inbound_per_adult": str(v.inbound.validation.quote.amount),
            "inbound_group": str(v.inbound_group_amount),
            "computed_total": str(v.computed_total),
            "displayed_total": str(v.displayed_total),
            "conditional_fees": list(v.conditional_fees),
            "checks": dict(v.checks),
        }
    if result.reopen is not None:
        r = result.reopen
        payload["reopen"] = {
            "reopen_status": r.reopen_status,
            "clean_http_status": r.clean_http_status,
            "decision_kind": r.decision.kind if r.decision else None,
            "decision_label": r.decision.label if r.decision else None,
            "tab_available": r.tab_available,
        }
    return payload


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("endpoint", help="Local Edge CDP endpoint, e.g. http://127.0.0.1:9222")
    parser.add_argument("--origin", default="Bruxelles-Midi")
    parser.add_argument("--destination", default="Paris Gare du Nord")
    parser.add_argument("--outbound", required=True, type=date.fromisoformat)
    parser.add_argument("--inbound", required=True, type=date.fromisoformat)
    parser.add_argument("--adults", type=int, default=2)
    parser.add_argument("--mode", choices=("auto", "learn", "replay"), default="auto")
    parser.add_argument("--guide-dir", type=Path, default=DEFAULT_GUIDE_ROOT)
    parser.add_argument("--outbound-train", default=None)
    parser.add_argument("--inbound-train", default=None)
    parser.add_argument("--skip-reopen", action="store_true")
    args = parser.parse_args()

    if args.outbound < date.today():
        parser.error("Outbound date must be today or later")
    search = EurostarSearch(
        outbound=args.outbound,
        inbound=args.inbound,
        adults=args.adults,
        origin=args.origin,
        destination=args.destination,
    )

    existing_guide = load_latest_eurostar_guide(root=args.guide_dir)
    needs_model = args.mode == "learn" or (args.mode == "auto" and existing_guide is None)
    if args.mode == "replay" and existing_guide is None:
        print(json.dumps({"status": "missing_guide", "guide_dir": str(args.guide_dir)}))
        return 1

    ask = None
    client = None
    if needs_model:
        load_dotenv(PROJECT / ".env")
        if not os.getenv("GROQ_API_KEY"):
            parser.error("Configure GROQ_API_KEY in the environment or project .env for Learn mode")
        client = Groq()
        ask = GroqBrowserDecider(client)

    try:
        with BrowserController() as controller:
            try:
                tab = controller.attach_provider(
                    args.endpoint,
                    "eurostar",
                    allow_actions=True,
                    departure=search.outbound,
                    return_date=search.inbound,
                    origin=search.origin,
                    destination=search.destination,
                    adults=search.adults,
                )
            except (Error, RuntimeError, ValueError) as exc:
                print(json.dumps({"status": "attach_failed", "detail": type(exc).__name__}))
                return 1

            probe_clean = None
            if not args.skip_reopen and controller._page is not None and controller._page.context.browser is not None:
                probe_clean = probe_eurostar_clean_context(controller._page.context.browser, search)

            result = run_eurostar_b19(
                controller,
                tab,
                search,
                mode=args.mode,
                ask=ask,
                guide_root=args.guide_dir,
                outbound_trip_id=args.outbound_train,
                inbound_trip_id=args.inbound_train,
                probe_clean=probe_clean,
            )
            print(
                json.dumps(
                    _serialize_result(
                        result,
                        prompt_tokens=ask.prompt_tokens if ask else 0,
                        completion_tokens=ask.completion_tokens if ask else 0,
                        model_error=ask.last_error if ask else None,
                    ),
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0 if result.status == "verified" else 1
    finally:
        if client is not None:
            client.close()


if __name__ == "__main__":
    raise SystemExit(main())
