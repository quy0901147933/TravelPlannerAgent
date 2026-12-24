"""Learn, replay, and repair the BlaBlaCar Bus round-trip B19 workflow.

Phase 1 (form): Groq may decide step order in `learn`/`repair` (<= 9 calls) and
stops at `submit`. Inbound leg in `learn` replays outbound's recorded steps
with 0 extra Groq calls.
Phase 2 (results, /trip detail, B12 Decimal price checks, B13 clean reopen):
100% Python + Policy (0 Groq) in every mode.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import date, datetime, time, timezone
from decimal import Decimal
from pathlib import Path

from playwright.sync_api import Error

from ..research_models import ResearchSource
from .blablacar_controls import BlaBlaCarSearchRequest, city_matches
from .blablacar_loop import run_blablacar_form
from .controller import BrowserController, SessionState
from .decision import AskModel
from .guide_storage import (
    DEFAULT_GUIDE_ROOT,
    BlaBlaCarGuide,
    BlaBlaCarStep,
    load_blablacar_guide,
    next_guide_version,
    save_blablacar_guide,
)
from .reopen import classify_reopen
from .validation import OfferFee, OfferQuote, TicketDetails, validate_ticket

_DETERMINISTIC_PRE_STEPS = frozenset({"cookies", "partner_accommodation"})


def _normalize_carrier(raw: str | None) -> str | None:
    if raw is None:
        return None
    low = raw.casefold()
    if "blablacar bus" in low or low == "ouibus":
        return "OUIBUS"
    return raw


def _parse_hhmm(raw: str | None) -> time | None:
    if not raw or ":" not in raw:
        return None
    try:
        hh, mm = raw.split(":", 1)
        return time(int(hh), int(mm))
    except ValueError:
        return None


def validate_blablacar_leg(goal: BlaBlaCarSearchRequest, leg_data: dict) -> dict:
    """Validate one BlaBlaCar leg with B12 and Decimal anti-double-counting checks."""
    card = leg_data["card"]
    detail = leg_data["detail"]

    card_cents = card.get("party_price_cents")
    card_total = Decimal(card_cents) / Decimal(100) if card_cents is not None else None
    detail_total_raw = detail.get("party_total")
    detail_total = Decimal(detail_total_raw) if detail_total_raw is not None else None

    obs_origin = detail.get("origin_station")
    obs_dest = detail.get("destination_station")
    station_order_valid = bool(detail.get("station_order_valid"))
    # Only canonicalize to goal city when observed station text actually names that city in valid order.
    obs_origin_check = goal.origin if (obs_origin and station_order_valid and city_matches(obs_origin, goal.origin)) else obs_origin
    obs_dest_check = goal.destination if (obs_dest and station_order_valid and city_matches(obs_dest, goal.destination)) else obs_dest

    requested = TicketDetails(
        carrier="OUIBUS",
        departure=goal.departure,
        origin_station=goal.origin,
        destination_station=goal.destination,
        trip_id=card["trip_id"],
        departure_time=_parse_hhmm(card.get("departure_time")),
        adults=goal.adults,
    )
    observed = TicketDetails(
        carrier=_normalize_carrier(detail.get("carrier")),
        departure=date.fromisoformat(detail["departure"]),
        origin_station=obs_origin_check,
        destination_station=obs_dest_check,
        trip_id=detail["trip_id"],
        departure_time=_parse_hhmm(detail.get("departure_time")),
        adults=detail.get("adults"),
    )

    fee_included = detail.get("fee_included")
    fees = (OfferFee(name="Taxes and fees", included=True),) if fee_included is True else None
    avail = detail.get("availability", "unverified")
    quote_avail = avail if avail in ("available", "sold_out", "unverified") else "unverified"
    quote = OfferQuote(
        source=ResearchSource(
            source_id="blablacar_b19",
            url=card.get("clean_trip_url") or card["trip_url"],
            searched_at=datetime.now(timezone.utc),
        ),
        amount=detail_total,
        currency="EUR",
        unit="per_party",
        fees=fees,
        availability=quote_avail,
    )
    validation = validate_ticket(requested, observed, quote)

    # Anti-double-multiplication check: compare card party total vs /trip party total directly.
    if card_total is None or detail_total is None:
        total_check = "unverified"
    elif card_total == detail_total:
        pax_amounts = [Decimal(x) for x in detail.get("passenger_amounts", ())]
        if len(pax_amounts) == goal.adults and sum(pax_amounts) != detail_total:
            total_check = "mismatch"
        else:
            total_check = "verified"
    else:
        total_check = "mismatch"

    checks = dict(validation.checks)
    checks["total_party_price"] = total_check
    checks["station_order"] = "verified" if station_order_valid else "mismatch"
    checks["stopped_before_booking"] = "verified" if detail.get("stopped_before_booking") else "mismatch"

    if "mismatch" in checks.values():
        status = "mismatch"
    elif any(
        checks.get(key) != "verified"
        for key in ("carrier", "departure", "origin_station", "destination_station", "adults", "trip", "price", "total_party_price", "station_order", "stopped_before_booking")
    ):
        status = "unverified"
    else:
        status = "verified"

    return {
        "status": status,
        "b12": validation.model_dump(mode="json"),
        "b12_status": validation.status,
        "checks": checks,
        "total_check": total_check,
        "fees_check": checks["fees"],
        "card_party_total_eur": str(card_total) if card_total is not None else None,
        "detail_party_total_eur": str(detail_total) if detail_total is not None else None,
        "party_total_eur": str(detail_total) if detail_total is not None else None,
        "trip_id": detail["trip_id"],
        "carrier": detail.get("carrier"),
        "origin_station": obs_origin,
        "destination_station": obs_dest,
        "departure": detail["departure"],
        "departure_time": detail.get("departure_time"),
        "arrival_time": detail.get("arrival_time"),
        "adults": detail.get("adults"),
        "conditional_fees": detail.get("conditional_fees", []),
        "clean_trip_url": card.get("clean_trip_url"),
    }


def classify_blablacar_round_trip_reopen(
    outbound_probe: dict,
    inbound_probe: dict,
    *,
    outbound_tab_ok: bool,
    inbound_tab_ok: bool,
) -> dict:
    """Classify B13 / B19.5 reopen handoff strictly across both BlaBlaCar legs."""
    out_status = outbound_probe.get("probe_status", "unverified")
    in_status = inbound_probe.get("probe_status", "unverified")
    blocked_values = {"http_401", "http_403", "http_429", "blocked"}
    tabs_ok = bool(outbound_tab_ok and inbound_tab_ok)

    if out_status == "full_verified" and in_status == "full_verified":
        decision = classify_reopen(
            target="ticket", clean_match="full", tab_open=tabs_ok, tab_matches=tabs_ok,
        )
        return {
            "reopen_status": "verified",
            "outbound_probe": outbound_probe,
            "inbound_probe": inbound_probe,
            **asdict(decision),
        }

    if out_status in blocked_values or in_status in blocked_values:
        decision = classify_reopen(
            target="ticket", clean_match="unknown", tab_open=tabs_ok, tab_matches=tabs_ok,
        )
        return {
            "reopen_status": "unverified",
            "outbound_probe": outbound_probe,
            "inbound_probe": inbound_probe,
            **asdict(decision),
        }

    decision = classify_reopen(
        target="ticket", clean_match="none", tab_open=tabs_ok, tab_matches=tabs_ok,
    )
    return {
        "reopen_status": "verified" if (out_status == "search_only" or in_status == "search_only") else "unverified",
        "outbound_probe": outbound_probe,
        "inbound_probe": inbound_probe,
        **asdict(decision),
    }


def _run_one_leg(
    endpoint: str,
    goal: BlaBlaCarSearchRequest,
    *,
    ask: AskModel | None,
    replay: tuple[str, ...] | None,
    new_tab: bool,
    max_calls: int,
    controller_factory: Callable[[], BrowserController],
) -> dict:
    with controller_factory() as controller:
        tab = controller.attach_blablacar(endpoint, goal, new_tab=new_tab)
        run = run_blablacar_form(controller, tab, ask=ask, replay=replay, max_calls=max_calls)
        leg_out: dict = {
            **asdict(run),
            "route": f"{goal.origin} -> {goal.destination}",
            "departure": goal.departure.isoformat(),
            "adults": goal.adults,
            "tab_open": controller.tab_open,
        }
        if run.status != "submitted":
            return leg_out
        try:
            leg_data = controller.read_blablacar_leg(tab)
            if leg_data["status"] != "detail_read":
                leg_out["status"] = leg_data["status"]
                leg_out["seen_other_cards"] = leg_data.get("seen_other_cards", 0)
                if leg_data.get("reason"):
                    leg_out["reason"] = leg_data["reason"]
                return leg_out
            validated = validate_blablacar_leg(goal, leg_data)
            leg_out.update(validated)
            if controller.state == SessionState.ACTIVE:
                probe = controller.probe_blablacar_reopen(
                    tab, leg_data["card"]["clean_trip_url"], leg_data["detail"],
                )
                tab_matches = (
                    validated["status"] == "verified"
                    and controller.blablacar_detail_matches(tab, leg_data["detail"])
                )
                leg_out["probe"] = probe
                leg_out["tab_matches"] = tab_matches
                leg_out["tab_open"] = controller.tab_open
        except (Error, RuntimeError, ValueError) as exc:
            leg_out["status"] = "handoff" if controller.state == SessionState.HANDED_OFF else "verification_failed"
            leg_out["reason"] = controller.handoff_reason or type(exc).__name__
        finally:
            if controller.state == SessionState.ACTIVE:
                controller.handoff()
            leg_out["tab_open"] = controller.tab_open
        return leg_out


def run_blablacar_b19(
    endpoint: str,
    *,
    origin: str = "Bruxelles",
    destination: str = "Paris",
    outbound: date,
    inbound: date,
    adults: int = 2,
    mode: str = "auto",
    ask: AskModel | None = None,
    guide_root: Path = DEFAULT_GUIDE_ROOT,
    version: int | None = None,
    new_tab: bool = True,
    repair_regression: Callable[[BlaBlaCarGuide], tuple[bool, bool]] | None = None,
    controller_factory: Callable[[], BrowserController] = BrowserController,
) -> dict:
    if mode not in ("auto", "learn", "replay", "repair") or (version is not None and mode == "learn"):
        raise ValueError("Invalid BlaBlaCar workflow mode")
    if inbound < outbound:
        raise ValueError("Inbound date must be on or after outbound date")
    out_goal = BlaBlaCarSearchRequest(origin=origin, destination=destination, departure=outbound, adults=adults)
    in_goal = BlaBlaCarSearchRequest(origin=destination, destination=origin, departure=inbound, adults=adults)

    guide = None if mode == "learn" else load_blablacar_guide(root=guide_root, version=version)
    if mode == "auto":
        mode = "replay" if guide else "learn"
    if mode == "repair" and repair_regression is None:
        raise ValueError("Repair requires regression verification on both supported layouts")
    if mode in ("replay", "repair") and guide is None:
        return {"mode": mode, "status": "missing_guide", "model_calls": 0, "tavily_calls": 0}
    learning = mode in ("learn", "repair")
    if learning and ask is None:
        raise ValueError("Learn and Repair require a model")

    # Outbound leg (learns form in learn/repair mode with <= 9 Groq calls; 0 in replay).
    outbound_res = _run_one_leg(
        endpoint,
        out_goal,
        ask=ask if learning else None,
        replay=tuple(s.action for s in guide.steps) if mode == "replay" and guide else None,
        new_tab=new_tab,
        max_calls=9,
        controller_factory=controller_factory,
    )
    result: dict = {
        "mode": mode,
        "status": outbound_res["status"],
        "model_calls": outbound_res.get("model_calls", 0),
        "tavily_calls": 0,
        "guide_version": guide.version if guide else None,
        "outbound": outbound_res,
        "inbound": None,
        "round_trip_party_total_eur": None,
        "total_check": "unverified",
        "fees_check": outbound_res.get("fees_check", "unverified"),
        "reopen": None,
        "tabs_open": [bool(outbound_res.get("tab_open"))],
    }
    if outbound_res["status"] != "verified":
        return result

    learned_steps = tuple(
        BlaBlaCarStep(action=step, learned_by=actor)
        for step, actor in outbound_res["steps"]
        if step not in _DETERMINISTIC_PRE_STEPS
    )
    replay_order = tuple(s.action for s in learned_steps)

    # Inbound leg ALWAYS runs with 0 Groq calls (reuses learned steps or Guide!).
    inbound_res = _run_one_leg(
        endpoint,
        in_goal,
        ask=None,
        replay=replay_order,
        new_tab=True,
        max_calls=9,
        controller_factory=controller_factory,
    )
    result["inbound"] = inbound_res
    result["model_calls"] = outbound_res.get("model_calls", 0) + inbound_res.get("model_calls", 0)
    result["tabs_open"] = [bool(outbound_res.get("tab_open")), bool(inbound_res.get("tab_open"))]
    if inbound_res["status"] != "verified":
        result["status"] = inbound_res["status"]
        return result

    out_total = Decimal(outbound_res["party_total_eur"])
    in_total = Decimal(inbound_res["party_total_eur"])
    result["round_trip_party_total_eur"] = str(out_total + in_total)
    result["total_check"] = (
        "verified"
        if outbound_res.get("total_check") == "verified" and inbound_res.get("total_check") == "verified"
        else "mismatch"
    )
    result["fees_check"] = (
        "verified"
        if outbound_res.get("fees_check") == "verified" and inbound_res.get("fees_check") == "verified"
        else "unverified"
    )
    result["reopen"] = classify_blablacar_round_trip_reopen(
        outbound_res.get("probe") or {"probe_status": "unverified", "http_status": None},
        inbound_res.get("probe") or {"probe_status": "unverified", "http_status": None},
        outbound_tab_ok=bool(outbound_res.get("tab_open") and outbound_res.get("tab_matches")),
        inbound_tab_ok=bool(inbound_res.get("tab_open") and inbound_res.get("tab_matches")),
    )
    result["status"] = "verified" if result["total_check"] == "verified" else "mismatch"

    # Publish Guide strictly OUTSIDE all BrowserController blocks (Accor B19 lesson).
    if result["status"] == "verified" and learning:
        next_ver = next_guide_version("blablacar", root=guide_root)
        proposed = BlaBlaCarGuide(version=next_ver, steps=learned_steps)
        if mode == "repair" and tuple(s.action for s in proposed.steps) == tuple(
            s.action for s in guide.steps
        ):
            result["status"] = "no_guide_change"
        elif mode == "repair" and repair_regression(proposed) != (True, True):
            result["status"] = "repair_regression_failed"
        else:
            path = save_blablacar_guide(proposed, root=guide_root)
            result["guide_version"] = next_ver
            result["guide_path"] = str(path)
    return result
