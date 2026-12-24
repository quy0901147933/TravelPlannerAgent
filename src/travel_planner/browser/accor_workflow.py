"""Learn and replay the Accor room-search workflow."""

from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
import re

from playwright.sync_api import Error

from ..research_models import ResearchSource, StayCandidate
from .accor import build_accor_search
from .accor_loop import run_accor_form
from .controller import BrowserController, SessionState
from .decision import AskModel
from .guide_storage import (
    DEFAULT_GUIDE_ROOT, AccorGuide, AccorStep, load_accor_guide, next_guide_version, save_accor_guide,
)
from .reopen import classify_reopen
from .validation import OfferFee, OfferQuote, StayDetails, validate_stay


def _property_name(name: str) -> str:
    name = " ".join(name.split())
    title, separator, suffix = name.partition(" - ")
    if separator and re.fullmatch(r"(?:[1-5]-Sterne-)?ALL-Hotel|ALL Accor", suffix, re.I):
        name = title
    return re.sub(r" (?:[1-9]|1[0-9]|20)(?:st|nd|rd|th|ère|er|ème|eme)$", "", name, flags=re.I)


def run_accor_b19(
    endpoint: str, candidate: StayCandidate, *, check_in: date, check_out: date,
    adults: int, rooms: int, mode: str, ask: AskModel | None = None,
    guide_root: Path = DEFAULT_GUIDE_ROOT, version: int | None = None, new_tab: bool = True,
    expected_hotel: str | None = None,
    repair_regression: Callable[[AccorGuide], tuple[bool, bool]] | None = None,
) -> dict:
    if mode not in ("auto", "learn", "replay", "repair") or (version is not None and mode == "learn"):
        raise ValueError("Invalid Accor workflow mode")
    goal = build_accor_search(
        str(candidate.source.url), check_in=check_in, check_out=check_out, adults=adults, rooms=rooms, locale="en",
    )
    guide = None if mode == "learn" else load_accor_guide(root=guide_root, version=version)
    if mode == "auto":
        mode = "replay" if guide else "learn"
    if mode == "repair" and repair_regression is None:
        raise ValueError("Repair requires regression verification on both supported layouts")
    if mode in ("replay", "repair") and guide is None:
        return {"mode": mode, "status": "missing_guide", "model_calls": 0, "tavily_calls": 0}
    learning = mode in ("learn", "repair")
    if learning and ask is None:
        raise ValueError("Learn and Repair require a model")
    with BrowserController() as controller:
        tab = controller.attach_accor(endpoint, goal, new_tab=new_tab)
        run = run_accor_form(
            controller, tab, ask=ask if learning else None,
            replay=tuple(step.action for step in guide.steps) if mode == "replay" and guide else None, max_calls=9,
        )
        result = {
            **asdict(run), "mode": mode, "tavily_calls": 0, "tab_open": controller.tab_open,
            "guide_version": guide.version if guide else None, "url": goal.booking_url,
            "check_in": check_in.isoformat(), "check_out": check_out.isoformat(),
            "adults": adults, "rooms": rooms,
        }
        if run.status != "submitted":
            return result
        try:
            offer = controller.read_accor_offer(tab)
            result["offer"] = offer
            result["status"] = offer["status"]
            if offer.get("public_total") is not None:
                party = dict(check_in=check_in, check_out=check_out, guests=adults, rooms=rooms)
                identity = _property_name(expected_hotel or candidate.name)
                observed_name = _property_name(offer["hotel"])
                fee_details = offer["fee_details"]
                included = any(text.casefold().rstrip(".") == "taxes and fees included" for text in fee_details)
                quote = OfferQuote(
                    source=ResearchSource(
                        source_id=candidate.source.source_id, url=goal.booking_url, searched_at=datetime.now(timezone.utc),
                    ),
                    amount=Decimal(offer["public_total"]), currency="EUR", unit="per_stay",
                    availability="available",
                    fees=(OfferFee(name="Taxes and fees", included=True),) if included else None,
                )
                validation = validate_stay(
                    StayDetails(name=identity, **party), StayDetails(name=observed_name, **party), quote,
                )
                result["b12"] = validation.model_dump(mode="json")
                result["b12_status"] = validation.status
                if validation.status == "mismatch":
                    result["status"] = "mismatch"
                elif result["status"] == "verified" and not included:
                    result["status"] = "fees_unverified"
            if controller.state == SessionState.ACTIVE:
                reopen = controller.probe_accor_reopen(tab)
                tab_matches = result["status"] == "verified" and controller.accor_detail_matches(tab, offer)
                decision = classify_reopen(
                    target="room", clean_match="identity" if reopen == "search_verified" else "unknown",
                    tab_open=controller.tab_open, tab_matches=tab_matches,
                )
                result["reopen"] = {"status": reopen, **asdict(decision)}
                if decision.kind == "search" and reopen == "search_verified":
                    result["reopen"]["needs_selection"] = ("room", "rate")
        except (Error, RuntimeError) as exc:
            result["status"] = "handoff" if controller.state == SessionState.HANDED_OFF else "verification_failed"
            result["reason"] = controller.handoff_reason or type(exc).__name__
        finally:
            if controller.state == SessionState.ACTIVE:
                controller.handoff()
    if result["status"] == "verified" and learning:
        steps = tuple(AccorStep(action=step, learned_by=actor)
                      for step, actor in run.steps if step != "cookies")
        version = next_guide_version("accor", root=guide_root)
        proposed = AccorGuide(version=version, steps=steps)
        if mode == "repair" and tuple(step.action for step in steps) == tuple(
            step.action for step in guide.steps
        ):
            result["status"] = "no_guide_change"
        elif mode == "repair" and repair_regression(proposed) != (True, True):
            result["status"] = "repair_regression_failed"
        else:
            path = save_accor_guide(proposed, root=guide_root)
            result["guide_version"] = version
            result["guide_path"] = str(path)
    return result
