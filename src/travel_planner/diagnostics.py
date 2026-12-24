"""Safe diagnostic events for trip collection."""
import json
import logging
import re
import traceback
from urllib.parse import urlsplit

logger = logging.getLogger("travel_planner.diagnostics")


def _source_host(url):
    try:
        return urlsplit(str(url)).hostname or ""
    except ValueError:
        return ""


def _accor_eligible(url):
    from .browser.accor import extract_accor_hotel

    try:
        extract_accor_hotel(str(url))
    except ValueError:
        return False
    return True


def research_search(search_index, query, max_results, result_count):
    logger.info(json.dumps({
        "stage": "research.search",
        "search_index": search_index,
        "query": query,
        "max_results": max_results,
        "result_count": result_count,
    }, ensure_ascii=False))


def research_sources(search_index, results):
    logger.info(json.dumps({
        "stage": "research.sources",
        "search_index": search_index,
        "results": [
            {
                "source_id": entry["source_id"],
                "host": _source_host(entry["url"]),
                "accor_eligible": _accor_eligible(entry["url"]),
            }
            for entry in results
        ],
    }, ensure_ascii=False))


def research_selection(stays, sources):
    selected = [
        {
            "source_id": stay.source.source_id,
            "host": _source_host(stay.source.url),
            "accor_eligible": _accor_eligible(stay.source.url),
        }
        for stay in stays
    ]
    eligible_accor_count = sum(1 for source in sources.values() if _accor_eligible(source.url))
    selected_accor_count = sum(1 for item in selected if item["accor_eligible"])
    if not selected:
        reason = "NO_STAY_SELECTED"
    elif selected_accor_count == 0:
        reason = "UNSUPPORTED_STAY_SOURCE"
    else:
        reason = None
    logger.info(json.dumps({
        "stage": "research.selection",
        "selected": selected,
        "eligible_accor_count": eligible_accor_count,
        "selected_accor_count": selected_accor_count,
        "reason": reason,
    }, ensure_ascii=False))


def supervisor_accor(stay_index, stay):
    logger.info(json.dumps({
        "stage": "supervisor.accor",
        "stay_index": stay_index,
        "source_id": stay.source.source_id,
        "host": _source_host(stay.source.url),
        "accor_eligible": _accor_eligible(stay.source.url),
    }, ensure_ascii=False))


def failure(stage, exc):
    frames = [{"file": frame.filename.replace(chr(92), "/").split("/")[-1],
               "line": frame.lineno, "function": frame.name}
              for frame in traceback.extract_tb(exc.__traceback__)]
    reason = str(exc)
    if reason not in ("Expected one matching provider tab", "Expected one Edge browser context",
                      "The provider URL is outside policy", "Expected a local CDP HTTP endpoint",
                      "'tuple' object has no attribute 'model_dump'"):
        reason = "unclassified"
    logger.warning(json.dumps(dict(stage=stage, error=type(exc).__name__, reason=reason, frames=frames)))


def browser_event(provider, result):
    for scope in ("outbound", "inbound", "stay"):
        leg = result if scope == "stay" else result.get(scope)
        if not leg or (scope == "stay" and "outbound" in result):
            continue
        reason = str(leg.get("reason") or leg.get("handoff_reason") or "")
        safe = reason if re.fullmatch(r"[a-zA-Z_]{1,48}(?:401|403|429)?", reason) else "unknown"
        logger.warning(json.dumps(dict(provider=provider, scope=scope, status=leg.get("status"),
                                       reason=safe, validation=leg.get("b12_status"),
                                       steps=len(leg.get("steps") or ()))))


def eurostar_failure(page, exc, operation, started, role, selector):
    import os
    from time import monotonic
    from tempfile import mkdtemp
    from pathlib import Path
    from playwright.sync_api import Error

    event = dict(provider="eurostar", operation=operation, role=role,
                 elapsed_ms=round((monotonic() - started) * 1000), error=type(exc).__name__)
    event["signals"] = [signal for signal in ("intercepts pointer events", "not attached",
                        "not visible", "not stable", "detached", "Timeout", "not enabled")
                        if signal in str(exc)]
    try:
        locator = page.locator(selector)
        event["count"] = locator.count()
        event["visible"] = locator.first.is_visible()
        event["cookies"] = page.locator("#didomi-popup").first.is_visible()
        if os.getenv("EUROSTAR_ERROR_SCREENSHOT") == "1":
            path = Path(mkdtemp(prefix="eurostar-")) / "error.png"
            page.screenshot(path=str(path), timeout=3000, mask=[page.locator("input")])
            event["image"] = str(path)
    except (Error, OSError) as capture_error:
        event["capture_error"] = type(capture_error).__name__
    logger.warning(json.dumps(event))


def eurostar_validation(result, offer):
    if result.validation:
        logger.info(json.dumps({
            "provider": "eurostar",
            "workflow": result.status,
            "total": result.validation.total_status,
            "supervisor": offer.status,
            "checks": {item.scope: item.validation.checks for item in offer.items},
        }))


def blablacar_validation(result, offer):
    for scope in ("outbound", "inbound"):
        leg = result.get(scope)
        if not leg:
            continue
        checks = leg.get("b12", {}).get("checks", {}) if leg.get("b12") else {}
        logger.info(json.dumps({
            "provider": "blablacar",
            "scope": scope,
            "workflow": result["status"],
            "supervisor": offer.status,
            "leg_status": leg.get("status"),
            "b12_status": leg.get("b12_status"),
            "checks": checks,
            "blocking_checks": [key for key, value in checks.items() if value != "verified"],
            "total_check": leg.get("total_check"),
            "station_order": leg.get("checks", {}).get("station_order"),
            "stopped_before_booking": leg.get("checks", {}).get("stopped_before_booking"),
        }))


def accor_check_in(controller, reason, steps):
    import os
    from pathlib import Path
    from uuid import uuid4
    from playwright.sync_api import Error

    folder = os.getenv("ACCOR_DIAG_DIR")
    if not folder:
        return
    page = controller._page
    event = dict(stage="check_in", reason=reason, steps=steps)
    try:
        path = Path(folder) / (uuid4().hex + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        event["same_url"] = page.url == controller._accor_goal.property_url
        event["ready"] = page.evaluate("document.readyState")
        event["buttons"] = page.locator("button:visible").count()
        page.screenshot(path=str(path), mask=[page.locator("input")], timeout=3000)
        event["image"] = str(path)
        path.with_suffix(".json").write_text(json.dumps(event))
    except (Error, OSError, AttributeError) as exc:
        event["capture_error"] = type(exc).__name__
    logger.warning(json.dumps(event))


def accor_summary(page, goal, stage, status=None):
    import os
    from pathlib import Path
    from uuid import uuid4
    from playwright.sync_api import Error
    from .browser import accor_controls, accor_results

    folder = os.getenv("ACCOR_DIAG_DIR")
    if not folder:
        return
    event = dict(stage=stage, http=status, url_match=accor_controls.matches_search(page.url, goal, loaded=True))
    try:
        path = Path(folder) / (uuid4().hex + ".png")
        path.parent.mkdir(parents=True, exist_ok=True)
        summary = page.locator(".basket-summary:visible")
        event["visible"] = summary.count()
        event["cards"] = page.locator(accor_results.CARD).count()
        event["lines"] = [line[:80] for line in summary.all_inner_texts()[0].splitlines()[:12]] if event["visible"] else []
        event["ready"] = page.evaluate("document.readyState")
        page.screenshot(path=str(path), timeout=3000, mask=[page.locator("input")])
        event["image"] = str(path)
        path.with_suffix(".json").write_text(json.dumps(event))
    except (Error, OSError) as exc:
        event["capture_error"] = type(exc).__name__
    logger.warning(json.dumps(event))
