"""Verify what a link restores in an isolated browser context."""

from collections.abc import Callable

from playwright.sync_api import Browser, Error, Page

from .reopen import CleanMatch, ReopenDecision, ReopenTarget, classify_reopen
from .validation import OfferValidation

_TICKET_IDENTITY = ("carrier", "departure", "origin_station", "destination_station", "trip")
_STAY_IDENTITY = ("name", "address")
_TICKET_SELECTION = {"adults": "số người lớn"}
_STAY_SELECTION = {
    "check_in": "ngày nhận phòng",
    "check_out": "ngày trả phòng",
    "guests": "số khách",
    "rooms": "số phòng",
}


def _link_match(
    target: ReopenTarget, report: OfferValidation | None,
) -> tuple[CleanMatch, tuple[str, ...]]:
    if report is None:
        return "unknown", ()
    if report.quote.availability == "sold_out":
        return "none", ()
    identity = _TICKET_IDENTITY if target == "ticket" else _STAY_IDENTITY
    selections = _TICKET_SELECTION if target == "ticket" else _STAY_SELECTION
    checks = report.checks
    if any(checks.get(field) == "mismatch" for field in identity):
        return "none", ()
    if any(checks.get(field) != "verified" for field in identity):
        return "unknown", ()
    missing = tuple(field for field in selections if checks.get(field) != "verified")
    return ("identity", missing) if missing else ("full", ())


def verify_reopen(
    browser: Browser,
    *,
    target: ReopenTarget,
    open_and_check: Callable[[Page], OfferValidation | None],
    reselectable_fields: frozenset[str] = frozenset(),
    original_page: Page | None = None,
    check_original: Callable[[Page], OfferValidation | None] | None = None,
) -> ReopenDecision:
    """Run a provider's guarded, read-only probe in a context with empty storage.

    The probe must enforce the provider's navigation policy and compare
    rendered evidence against the selected offer. Return None if the page
    cannot be read, or if it encounters login, CAPTCHA, or payment. Supply
    only reselection controls verified to be usable on the reopened page.
    """
    try:
        with browser.new_context(service_workers="block", accept_downloads=False) as context:
            report = open_and_check(context.new_page())
    except Error:
        report = None
    match, missing = _link_match(target, report)
    selections = _TICKET_SELECTION if target == "ticket" else _STAY_SELECTION
    reselection = (
        tuple(selections[field] for field in missing)
        if set(missing) <= reselectable_fields else ()
    )
    if match == "full":
        return classify_reopen(target=target, clean_match=match, tab_matches=False, tab_open=False)

    original_report = None
    if original_page is not None and not original_page.is_closed() and check_original is not None:
        try:
            original_report = check_original(original_page)
        except Error:
            pass
    original_match, _ = _link_match(target, original_report)
    return classify_reopen(
        target=target,
        clean_match=match,
        tab_matches=original_match == "full",
        tab_open=original_page is not None and not original_page.is_closed(),
        reselection=reselection,
    )
