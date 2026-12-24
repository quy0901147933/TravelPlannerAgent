"""Own a dedicated Chromium window for an offline fixture or travel provider."""

from contextlib import ExitStack
from dataclasses import replace
from datetime import date
from enum import Enum
import re
from html import escape
from time import monotonic, sleep
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from playwright.sync_api import (
    BrowserContext,
    CDPSession,
    ElementHandle,
    Error,
    Frame,
    Page,
    Route,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

from .accor import AccorSearchRequest, build_accor_search, extract_accor_hotel
from . import accor_controls, accor_results, blablacar_controls, blablacar
from .blablacar_controls import BlaBlaCarSearchRequest
from .contracts import BrowserAction, BrowserObservation, PermissionDecision
from .eurostar import (
    Direction,
    EurostarResults,
    EurostarSearch,
    EurostarSummary,
    _url_matches_search,
    read_eurostar_results,
    read_eurostar_summary,
)
from .guide_storage import EUROSTAR_STATIONS
from .observe import ObservationBundle, observe_page, resolve_target_locator
from .policy import (
    BrowserPolicy,
    CODE_CONTROLLER_NOT_ACTIVE,
    CODE_FIELD_NOT_ALLOWED,
    CODE_STALE_SNAPSHOT,
    OriginRule,
    RedirectHopResponse,
    check_url_allowed,
    evaluate_action,
    preflight_navigate_with_policy,
)

_FIXTURE_PATH = re.compile(r"/[A-Za-z0-9._/-]*")
_FILL_CONTROLS = {
    "Điểm đi": "#search-form > input#origin[type=text]:not([form])",
    "Điểm đến": "#search-form > input#destination[type=text]:not([form])",
    "Ngày đi": "#search-form > input#departure-date[type=date]:not([form])",
    "Ngày về": "#search-form > input#return-date[type=date]:not([form])",
    "Người lớn": "#search-form > input#adults[type=number]:not([form])",
}
_CLICK_CONTROLS = {
    "Tìm chuyến": "#search-form > button[type=submit]:not([form]):not([formaction])",
    "Chỉ chuyến thẳng": "#search-form > input#direct[type=checkbox]:not([form])",
}
_FIXTURE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "base-uri 'none'; form-action 'none'; frame-src 'none'"
)

_PROVIDER_URLS = {
    "blablacar": "https://www.blablacar.fr/bus/routes/bruxelles-1/paris-2",
    "eurostar": "https://www.eurostar.com/fr-fr",
}
_PROVIDER_ORIGINS = {
    "blablacar": OriginRule(host="www.blablacar.fr", allowed_path_prefixes=("/bus",)),
    "eurostar": OriginRule(host="www.eurostar.com", allowed_path_prefixes=("/fr-fr",)),
    "accor": OriginRule(host="all.accor.com", allowed_path_prefixes=("/hotel",)),
}
_CITY_INPUT = "input:not([type]), input[type=text], input[type=search]"
_PROVIDER_FILL_LABELS = {
    "blablacar": (
        "Départ", "Destination", "Ville de départ", "Ville d’arrivée",
        "D’où partez-vous ?", "Où allez-vous ?",
    ),
    "eurostar": ("Départ", "Destination", "De", "À", "Gare de départ", "Gare d’arrivée"),
    "accor": (),
}
_EUROSTAR_FORM = '[data-testid="header-bm-tabpanel-trains"] form[data-testid="booking-magnet-form-trains"]'
_EUROSTAR_COOKIE_LABEL = "Poursuivre avec les cookies nécessaires uniquement"
_EUROSTAR_COOKIE_BANNER = "#didomi-host #didomi-popup"
_EUROSTAR_COOKIE_BUTTON = (
    f'{_EUROSTAR_COOKIE_BANNER} button#didomi-notice-disagree-button:not([form]):not([formaction])'
)
_EUROSTAR_SUBMIT = f'{_EUROSTAR_FORM} button[data-testid="button-search"][type=submit]:not([formaction])'
_EUROSTAR_STATIONS = EUROSTAR_STATIONS
_FRENCH_MONTHS = {
    1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
    7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
}
_EUROSTAR_PARTY_LABEL = re.compile(r"^[1-9] adultes?,")
_COOKIE_LABELS = (
    "Tout refuser", "Refuser tout", "Reject All", "Reject all cookies",
    "Continue without accepting", "Continuer sans accepter", "Refuser les cookies",
)
_PROVIDER_CLICK_LABELS = {
    "blablacar": ("Date de départ", "Aller", "Passagers"),
    "eurostar": ("Date de départ", "Aller", "Passagers", "Voyageurs"),
    "accor": (
        "Check-in", "Check-out", "Guests", "Dates", "Dates du séjour",
        "Voyageurs", "Rooms and guests", "1 Room, 1 Adult",
    ),
}
_SAFE_BUTTON = (
    "button[type=button]:not([formaction]), "
    "button:not([type]):not([form]):not([formaction]):not(form button)"
)
_RESPONSE_HEADERS_TO_DROP = {"content-encoding", "content-length", "transfer-encoding", "set-cookie"}


class SessionState(str, Enum):
    NEW = "new"
    ACTIVE = "active"
    STOPPED = "stopped"
    HANDED_OFF = "handed_off"
    CLOSED = "closed"


class AccorActionError(RuntimeError):
    """Structured, sanitized failure code for one Accor form action (B07-safe)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class BlaBlaCarActionError(RuntimeError):
    """Structured, sanitized failure code for one BlaBlaCar form action (B07-safe)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class BrowserController:
    """One dedicated browser session, used on its creating thread.

    The caller owns the controller until explicit close. Leaving an enclosing
    controller context closes the window, including after handoff.
    """

    def __init__(self, *, headless: bool = False) -> None:
        self._headless = headless
        self._resources = ExitStack()
        self._state = SessionState.NEW
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._tab_id: str | None = None
        self._policy = BrowserPolicy()
        self._snapshot: ObservationBundle | None = None
        self._loaded_url: str | None = None
        self._pending_document: tuple[str, bytes] | None = None
        self._cdp_actions = False
        self._accor_goal: AccorSearchRequest | None = None
        self._accor_opening = False
        self._accor_submitted = False
        self._blablacar_goal: BlaBlaCarSearchRequest | None = None
        self._blablacar_opening = False
        self._blablacar_submitted = False
        self._blablacar_origin_confirmed = False
        self._blablacar_destination_confirmed = False
        self._blablacar_trip_target: str | None = None
        self._cdp_session: CDPSession | None = None
        self._cdp_main_frame: str | None = None
        self._eurostar_origin: str = "Bruxelles-Midi"
        self._eurostar_destination: str = "Paris Gare du Nord"
        self._eurostar_departure: date | None = None
        self._eurostar_return: date | None = None
        self._eurostar_adults: int = 2
        self._cdp_search_armed = False
        self._provider: str | None = None
        self._load_result: PermissionDecision | None = None
        self._provider_document: tuple[str, RedirectHopResponse] | None = None
        self._terminal_handoff = False
        self.handoff_reason: str | None = None
        self._fill_controls = _FILL_CONTROLS.copy()
        self._click_controls = _CLICK_CONTROLS.copy()

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def tab_open(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    def open_fixture(self, url: str, *, allowed_paths: tuple[str, ...] = ()) -> str:
        """Open an explicitly configured HTTP fixture on IPv4 loopback."""
        self._require_state(SessionState.NEW)
        port, path = self._validate_fixture_url(url)
        paths = (path, *allowed_paths)
        if any(not _FIXTURE_PATH.fullmatch(item) or {".", ".."}.intersection(item.split("/")) for item in paths):
            raise ValueError("Expected literal fixture paths")
        tab_id = uuid4().hex
        self._policy = BrowserPolicy(
            allowed_origins=(OriginRule.loopback(port, allowed_path_prefixes=paths, exact_paths=True),),
            allowed_tab_ids=frozenset({tab_id}),
            allowed_fill_labels=frozenset(_FILL_CONTROLS),
            allowed_click_labels=frozenset(_CLICK_CONTROLS),
        )
        self._tab_id = tab_id
        try:
            self._open_window()
            result = self._navigate(url)
            if not result.allowed:
                raise RuntimeError(f"The configured fixture did not load ({result.code})")
        except BaseException:
            self.close()
            raise
        self._state = SessionState.ACTIVE
        return tab_id

    @property
    def load_result(self) -> PermissionDecision | None:
        """Initial provider navigation outcome, including HTTP or policy failures."""
        return self._load_result

    def open_provider(self, provider: str, *, hotel_url: str | None = None) -> str:
        """Open an approved public page and retain the tab on a blocked load."""
        self._require_state(SessionState.NEW)
        url, tab_id = self._configure_provider(provider, hotel_url)
        try:
            self._open_window()
            self._load_result = self._load_provider(url)
        except BaseException:
            self.close()
            raise
        self._state = SessionState.ACTIVE if self._load_result.allowed else SessionState.STOPPED
        if not self._load_result.allowed:
            self.handoff(terminal=True)
        return tab_id

    def _configure_provider(self, provider: str, hotel_url: str | None) -> tuple[str, str]:
        if provider not in _PROVIDER_ORIGINS:
            raise ValueError("Unknown browser provider")
        if provider == "accor":
            if not hotel_url:
                raise ValueError("Accor requires a public hotel URL")
            hotel = extract_accor_hotel(hotel_url)
            url = hotel.property_url
            origin = replace(_PROVIDER_ORIGINS[provider], allowed_path_prefixes=(f"/hotel/{hotel.hotel_id}",))
        else:
            if hotel_url is not None:
                raise ValueError("Hotel URL is only supported for Accor")
            url = _PROVIDER_URLS[provider]
            origin = _PROVIDER_ORIGINS[provider]

        tab_id = uuid4().hex
        self._provider = provider
        self._tab_id = tab_id
        self._fill_controls = dict.fromkeys(_PROVIDER_FILL_LABELS[provider], _CITY_INPUT)
        self._click_controls = dict.fromkeys(
            (*_COOKIE_LABELS, *_PROVIDER_CLICK_LABELS[provider]), _SAFE_BUTTON
        )
        if provider == "accor":
            self._click_controls["1 Room, 1 Adult"] = "button#compo-summary[type=button]:not([formaction])"
            self._click_controls["Continue without Accepting →"] = (
                "#onetrust-banner-sdk button:not([form]):not([formaction]):not(form button)"
            )
        self._policy = BrowserPolicy(
            allowed_origins=(origin,),
            allowed_tab_ids=frozenset({tab_id}),
            allowed_action_kinds=frozenset({"fill", "click"}),
            allowed_fill_labels=frozenset(self._fill_controls),
            allowed_click_labels=frozenset(self._click_controls),
        )
        return url, tab_id

    def attach_accor(self, endpoint: str, goal: AccorSearchRequest, *, new_tab: bool = True) -> str:
        """Open or take control of one explicitly scoped Accor property tab."""
        self._require_state(SessionState.NEW)
        checked = build_accor_search(
            goal.property_url, check_in=goal.check_in, check_out=goal.check_out,
            adults=goal.adults, rooms=goal.rooms, locale=goal.locale,
        )
        if checked != goal or goal.check_in < date.today() or goal.locale != "en":
            raise ValueError("Invalid Accor request for the English search form")
        address = urlsplit(endpoint)
        if not address.port or endpoint != f"http://127.0.0.1:{address.port}":
            raise ValueError("Expected a local CDP HTTP endpoint")
        url, tab_id = self._configure_provider("accor", goal.property_url)
        origin = replace(self._policy.allowed_origins[0], allowed_path_prefixes=(
            urlsplit(url).path, urlsplit(goal.booking_url).path,
        ))
        self._policy = replace(self._policy, allowed_origins=(origin,), allowed_action_kinds=frozenset())
        self._accor_goal = goal
        try:
            playwright = self._resources.enter_context(sync_playwright())
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=5000)
            if new_tab:
                if len(browser.contexts) != 1:
                    raise RuntimeError("Expected one Edge browser context")
                self._page = browser.contexts[0].new_page()
            else:
                matches = [p for context in browser.contexts for p in context.pages if p.url == url]
                if len(matches) != 1:
                    raise RuntimeError("Expected one matching Accor tab")
                self._page = matches[0]
            self._cdp_actions = True
            self._page.bring_to_front()
            self._resources.callback(self._release_cdp_routes)
            self._arm_cdp_routes()
            self._page.on("framenavigated", self._on_navigation)
            self._resources.callback(self._page.remove_listener, "framenavigated", self._on_navigation)
            self._state = SessionState.ACTIVE
            if new_tab:
                self._accor_opening = True
                try:
                    response = self._page.goto(url, wait_until="domcontentloaded", timeout=15000)
                finally:
                    self._accor_opening = False
                if response is None or response.status != 200:
                    self.handoff_reason = "ACCOR_HTTP_" + str(response.status if response else "UNKNOWN")
                    self.handoff(terminal=True)
                else:
                    try:
                        # Wait briefly for form JS to finish initializing before Replay clicks immediately.
                        self._page.wait_for_load_state("load", timeout=6000)
                    except PlaywrightTimeoutError:
                        pass
            self._loaded_url = self._page.url
            return tab_id
        except BaseException:
            self.close()
            raise

    def _accor_page(self, tab_id: str) -> Page:
        self.observe(tab_id)
        return self._require_agent_page(tab_id)

    def accor_steps(self, tab_id: str) -> tuple[str, ...]:
        """Offer actions from the current approved form only."""
        page = self._accor_page(tab_id)
        goal = self._accor_goal
        if goal is None or page.url != goal.property_url:
            return ()
        if accor_controls.control(page, "cookies").count() == 1:
            return ("cookies",)
        state = accor_controls.values(page)
        if state is None:
            return ()
        steps = []
        if not accor_controls.date_matches(state, "check_in", goal.check_in):
            steps.append("check_in")
        elif not accor_controls.date_matches(state, "check_out", goal.check_out):
            steps.append("check_out")
        if not accor_controls.party_matches(state, goal):
            steps.append("party")
        if not steps:
            steps.append("submit")
        return tuple(step for step in steps if accor_controls.control(page, step).count() == 1)

    def act_accor(self, tab_id: str, step: str, *, deadline: float) -> None:
        if step not in self.accor_steps(tab_id):
            raise AccorActionError(f"ACCOR_STEP_MISSING:{step}", "Accor operation is no longer available")
        goal = self._accor_goal
        assert goal is not None

        def click(locator, *, target: str = step, navigation: bool = False):
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise AccorActionError(f"ACCOR_DEADLINE_EXPIRED:{target}", "Accor action deadline expired")
            try:
                count = locator.count()
            except Error as exc:
                raise AccorActionError(f"ACCOR_{type(exc).__name__}:{target}", "Accor control could not be counted") from None
            if count != 1:
                raise AccorActionError(f"ACCOR_CONTROL_COUNT_{count}:{target}", "Accor control count is not unique")
            try:
                enabled = locator.is_enabled(timeout=500)
            except PlaywrightTimeoutError:
                raise AccorActionError(f"ACCOR_ENABLED_TIMEOUT:{target}", "Accor control enabled check timed out") from None
            except Error as exc:
                raise AccorActionError(f"ACCOR_{type(exc).__name__}:{target}", "Accor control state check failed") from None
            if not enabled:
                raise AccorActionError(f"ACCOR_CONTROL_DISABLED:{target}", "Accor control is disabled")
            self._snapshot = None
            try:
                locator.click(timeout=min(remaining * 1000, 5000 if navigation else 1500))
            except PlaywrightTimeoutError:
                raise AccorActionError(f"ACCOR_CLICK_TIMEOUT:{target}", "Accor control click timed out") from None
            except Error as exc:
                raise AccorActionError(f"ACCOR_{type(exc).__name__}:{target}", "Accor control click failed") from None

        page = self._require_agent_page(tab_id)
        if step == "submit":
            if self._accor_submitted:
                raise AccorActionError("ACCOR_ALREADY_SUBMITTED:submit", "Accor search already submitted")
            self._accor_submitted = True
            self._cdp_search_armed = True
            try:
                try:
                    with page.expect_response(
                        lambda response: response.request.is_navigation_request()
                        and response.frame == page.main_frame
                        and accor_controls.matches_search(response.url, goal),
                        timeout=min(max(1, (deadline - monotonic()) * 1000), 12000),
                    ) as navigation:
                        click(accor_controls.control(page, step), navigation=True)
                except PlaywrightTimeoutError:
                    raise AccorActionError("ACCOR_NAV_TIMEOUT:submit", "Accor search response timed out") from None
                response = navigation.value
                if response.status != 200:
                    self.handoff_reason = f"ACCOR_HTTP_{response.status}"
                    self.handoff(terminal=True)
                    raise AccorActionError(f"ACCOR_HTTP_{response.status}:submit", "Accor search is unavailable")
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise AccorActionError("ACCOR_DEADLINE_EXPIRED:submit", "Accor search deadline expired")
                try:
                    page.wait_for_url(lambda url: accor_controls.matches_search(url, goal, loaded=True),
                                      wait_until="domcontentloaded", timeout=min(remaining * 1000, 12000))
                except PlaywrightTimeoutError:
                    raise AccorActionError("ACCOR_URL_TIMEOUT:submit", "Accor search URL confirmation timed out") from None
                self._loaded_url = page.url
                self.observe(tab_id)
            finally:
                self._cdp_search_armed = False
            return

        click(accor_controls.control(page, step))
        if step == "cookies":
            try:
                accor_controls.control(page, step).wait_for(
                    state="hidden", timeout=min(max(1, (deadline - monotonic()) * 1000), 3000),
                )
            except PlaywrightTimeoutError:
                raise AccorActionError(
                    "ACCOR_COOKIES_PERSISTED:cookies", "Accor cookie choice was not applied"
                ) from None
            self.observe(tab_id)
            return
        if step == "party":
            for attempt in range(10):
                page = self._accor_page(tab_id)
                state = accor_controls.values(page)
                if state is None or state.get("search.roomNumber") != "1" or state.get(
                    "search.roomCriteria[0].childrenNumber"
                ) != "0":
                    raise AccorActionError("ACCOR_STATE_MISMATCH:party", "Unexpected Accor occupancy")
                if accor_controls.party_matches(state, goal):
                    click(accor_controls.control(page, "party"), target="party_close")
                    return
                current = int(state["search.roomCriteria[0].adultNumber"])
                label = "Add an adult" if current < goal.adults else "Remove an adult"
                target = "party_add" if current < goal.adults else "party_remove"
                button = page.locator(accor_controls.FORM).get_by_role("button", name=label, exact=True)
                if attempt == 0 and (button.count() != 1 or not button.is_visible()):
                    try:
                        button.wait_for(state="visible", timeout=1000)
                    except PlaywrightTimeoutError:
                        click(accor_controls.control(page, "party"), target="party_reopen")
                        try:
                            button.wait_for(state="visible", timeout=1500)
                        except PlaywrightTimeoutError:
                            raise AccorActionError(
                                f"ACCOR_DIALOG_NOT_OPEN:{target}",
                                "Accor occupancy dialog did not open",
                            ) from None
                elif button.count() != 1 or not button.is_visible():
                    raise AccorActionError(
                        f"ACCOR_DIALOG_NOT_OPEN:{target}",
                        "Accor occupancy button is not visible",
                    )
                click(button, target=target)
            raise AccorActionError("ACCOR_STATE_MISMATCH:party", "Accor occupancy did not match")

        day = goal.check_in if step == "check_in" else goal.check_out
        for _ in range(14):
            page = self._accor_page(tab_id)
            state = accor_controls.values(page)
            if state and accor_controls.date_matches(state, step, day):
                if page.locator(accor_controls.CALENDAR).is_visible():
                    page.locator(accor_controls.CONTROLS[step]).press("Escape", timeout=750)
                return
            action = accor_controls.calendar_action(page, day)
            if action is None:
                raise AccorActionError(f"ACCOR_CALENDAR_MISSING:{step}", "Accor calendar action unavailable")
            click(action, target=f"{step}_calendar")
        raise AccorActionError(f"ACCOR_STATE_MISMATCH:{step}", "Accor calendar did not confirm the requested date")

    def wait_accor_summary(
        self, tab_id: str, *, timeout: float = 15, require_results: bool = False,
    ) -> bool:
        goal = self._accor_goal
        if goal is None:
            raise RuntimeError("No Accor search")
        deadline = monotonic() + timeout
        while monotonic() < deadline:
            page = self._accor_page(tab_id)
            if (
                accor_controls.matches_search(page.url, goal, loaded=True)
                and accor_controls.summary_matches(page, goal)
                and (not require_results or page.locator(accor_results.CARD).count())
            ):
                return True
            sleep(0.25)
        return False

    def read_accor_offer(self, tab_id: str) -> dict:
        if not self.wait_accor_summary(tab_id):
            return {"status": "summary_unverified"}
        page = self._accor_page(tab_id)
        goal = self._accor_goal
        assert goal is not None
        card = page.locator(accor_results.CARD).filter(has=page.get_by_role(
            "heading", name=accor_results.ROOM, exact=True,
        ))
        deadline = monotonic() + 12
        while card.count() == 0 and monotonic() < deadline:
            self._accor_page(tab_id)
            sleep(0.25)
        if card.count() > 1:
            return {"status": "ambiguous_room"}
        if card.count() == 0:
            listings = page.locator(".hotel-search-accommodations-section:visible")
            text = listings.inner_text(timeout=750) if listings.count() == 1 else ""
            status = accor_results.room_list_status(text, has_cards=page.locator(accor_results.CARD).count() > 0)
            return {"status": status, "availability": "sold_out" if status == "sold_out" else "unverified"}
        if not card.locator(accor_results.RATE).count():
            self._accor_page(tab_id)
            expand = card.get_by_role("button", name="Choose this room", exact=True)
            if expand.count() == 1 and expand.evaluate("(e) => !e.form && !e.hasAttribute('formaction')"):
                expand.click(timeout=2000)
        while not card.locator(accor_results.RATE).count() and monotonic() < deadline:
            self._accor_page(tab_id)
            sleep(0.25)
        self._accor_page(tab_id)
        rates = []
        for loc in card.locator(accor_results.RATE).all():
            rate = accor_results.parse_rate(loc.inner_text(timeout=750), adults=goal.adults, nights=goal.nights)
            if rate:
                rates.append((rate, loc))
        if not rates:
            lines = {line.strip().casefold() for line in card.inner_text(timeout=750).splitlines()}
            if "member rate" in lines and not any(line.startswith("public rate") for line in lines):
                return {"status": "member_rate_only"}
            return {"status": "public_rate_unverified"}
        rate, loc = min(rates, key=lambda pair: (pair[0].public, pair[0].name))
        heading = page.locator("h1:visible")
        if heading.count() != 1:
            return {"status": "hotel_unverified"}
        hotel = heading.inner_text(timeout=750).strip()
        pricing = loc.get_by_role("button", name="Pricing conditions", exact=True)
        amount, fees = None, ()
        if pricing.count() == 1 and pricing.evaluate("(e) => !e.form && !e.hasAttribute('formaction')"):
            pricing.click(timeout=2000)
            modal = page.get_by_role("dialog").filter(has_text="Breakdown of taxes and fees")
            deadline = monotonic() + 5
            while monotonic() < deadline:
                self._accor_page(tab_id)
                if modal.count() == 1 and modal.get_by_text("Breakdown of taxes and fees", exact=True).count() == 1:
                    amount, fees = accor_results.parse_conditions(
                        modal.inner_text(timeout=750), hotel=hotel, rate=rate,
                    )
                    break
                sleep(0.2)
        return {
            "status": "unverified" if amount is None else "verified" if amount == rate.public else "mismatch",
            "hotel": hotel, "hotel_id": goal.hotel_id, "room": accor_results.ROOM,
            "rate": rate.name, "currency": "EUR", "unit": "per_stay", "conditions": rate.conditions,
            "public_total": str(rate.public), "detail_total": str(amount) if amount is not None else None,
            "fee_details": fees,
        }

    def accor_detail_matches(self, tab_id: str, expected: dict) -> bool:
        page = self._accor_page(tab_id)
        goal = self._accor_goal
        if goal is None or not accor_controls.summary_matches(page, goal):
            return False
        card = page.locator(accor_results.CARD).filter(has=page.get_by_role(
            "heading", name=accor_results.ROOM, exact=True,
        ))
        modal = page.get_by_role("dialog").filter(has_text="Breakdown of taxes and fees")
        if card.count() != 1 or modal.count() != 1:
            return False
        for loc in card.locator(accor_results.RATE).all():
            rate = accor_results.parse_rate(loc.inner_text(timeout=750), adults=goal.adults, nights=goal.nights)
            if rate is None or rate.name != expected["rate"] or str(rate.public) != expected["public_total"]:
                continue
            total, fees = accor_results.parse_conditions(
                modal.inner_text(timeout=750), hotel=expected["hotel"], rate=rate,
            )
            return total == rate.public and fees == expected["fee_details"]
        return False

    def probe_accor_reopen(self, tab_id: str) -> str:
        page = self._accor_page(tab_id)
        goal = self._accor_goal
        browser = page.context.browser
        assert goal is not None and browser is not None
        context = browser.new_context(service_workers="block", accept_downloads=False)
        try:
            clean = context.new_page()

            def guard(route: Route) -> None:
                request = route.request
                if request.is_navigation_request() and (
                    request.method != "GET" or request.url != goal.booking_url
                    or request.frame != clean.main_frame
                ):
                    route.abort()
                else:
                    route.continue_()

            context.route("**/*", guard)
            response = clean.goto(goal.booking_url, wait_until="domcontentloaded", timeout=12000)
            if response is None or response.status != 200:
                return f"http_{response.status}" if response is not None else "unverified"
            deadline = monotonic() + 15
            while monotonic() < deadline:
                snapshot = observe_page(clean, tab_id="probe", snapshot_id=uuid4().hex)
                if snapshot.provider_session_paused or "captcha" in snapshot.observation.handoff_signals:
                    return "unverified"
                if (accor_controls.matches_search(clean.url, goal, loaded=True)
                    and accor_controls.summary_matches(clean, goal)):
                    return "search_verified"
                sleep(0.25)
            return "summary_unverified"
        except Error:
            return "navigation_unverified"
        finally:
            context.close()

    def attach_provider(
        self,
        endpoint: str,
        provider: str,
        *,
        hotel_url: str | None = None,
        allow_actions: bool = False,
        departure: date | None = None,
        return_date: date | None = None,
        origin: str = "Bruxelles-Midi",
        destination: str = "Paris Gare du Nord",
        adults: int = 2,
    ) -> str:
        """Attach to a local Edge tab. Eurostar form actions require explicit opt-in."""
        self._require_state(SessionState.NEW)
        address = urlsplit(endpoint)
        if (
            address.scheme != "http" or address.hostname != "127.0.0.1"
            or not address.port or endpoint != f"http://127.0.0.1:{address.port}"
        ):
            raise ValueError("Expected a local CDP HTTP endpoint")
        if (departure is not None or return_date is not None) and not (allow_actions and provider == "eurostar"):
            raise ValueError("A search date requires Eurostar form permissions")
        if return_date is not None:
            if departure is None or type(return_date) is not date or return_date < departure:
                raise ValueError("Eurostar return_date requires an earlier or equal departure date")
        if provider == "eurostar":
            if origin not in _EUROSTAR_STATIONS or destination not in _EUROSTAR_STATIONS or origin == destination:
                raise ValueError("Eurostar origin and destination must be distinct approved stations")
            if type(adults) is not int or not 1 <= adults <= 9:
                raise ValueError("Eurostar adults must be an integer between 1 and 9")
        self._eurostar_origin = origin
        self._eurostar_destination = destination
        self._eurostar_departure = departure
        self._eurostar_return = return_date
        self._eurostar_adults = adults
        if allow_actions and provider != "eurostar":
            raise ValueError("CDP actions are approved for the Eurostar form")
        url, tab_id = self._configure_provider(provider, hotel_url)
        try:
            playwright = self._resources.enter_context(sync_playwright())
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=5000)
            approved_urls = {url.rstrip("/")}
            if provider == "eurostar" and not allow_actions:
                approved_urls.add("https://www.eurostar.com/search/fr-fr")
            matches = [
                page for context in browser.contexts for page in context.pages
                if page.url.split("?", 1)[0].rstrip("/") in approved_urls
            ]
            if len(matches) != 1:
                raise RuntimeError("Expected one matching provider tab")
            self._page = matches[0]
            self._loaded_url = self._page.url
            origin = self._policy.allowed_origins[0]
            if provider == "eurostar":
                origin = replace(origin, allowed_path_prefixes=("/fr-fr", "/search/fr-fr"))
            self._policy = replace(
                self._policy, allowed_origins=(origin,),
                allowed_action_kinds=frozenset({"fill", "click"} if allow_actions else ()),
            )
            if not check_url_allowed(self._page.url, self._policy).allowed:
                raise RuntimeError("The provider URL is outside policy")
            if allow_actions:
                self._cdp_actions = True
                self._page.bring_to_front()
                self._resources.callback(self._release_cdp_routes)
                self._arm_cdp_routes()
                self._page.on("framenavigated", self._on_navigation)
            self._state = SessionState.ACTIVE
        except BaseException:
            self.close()
            raise
        return tab_id

    def attach_blablacar(
        self,
        endpoint: str,
        goal: BlaBlaCarSearchRequest,
        *,
        new_tab: bool = True,
    ) -> str:
        """Open or attach to one explicitly scoped BlaBlaCar Bus entry tab."""
        self._require_state(SessionState.NEW)
        checked = BlaBlaCarSearchRequest(
            origin=goal.origin,
            destination=goal.destination,
            departure=goal.departure,
            adults=goal.adults,
        )
        if checked != goal or goal.departure < date.today():
            raise ValueError("Invalid BlaBlaCar request or past departure date")
        address = urlsplit(endpoint)
        if (
            address.scheme != "http"
            or address.hostname != "127.0.0.1"
            or not address.port
            or endpoint != f"http://127.0.0.1:{address.port}"
        ):
            raise ValueError("Expected a local CDP HTTP endpoint")
        url, tab_id = self._configure_provider("blablacar", None)
        origin = replace(
            self._policy.allowed_origins[0],
            allowed_path_prefixes=("/bus", "/search", "/trip"),
        )
        self._policy = replace(
            self._policy,
            allowed_origins=(origin,),
            allowed_action_kinds=frozenset(),
        )
        self._blablacar_goal = goal
        try:
            playwright = self._resources.enter_context(sync_playwright())
            browser = playwright.chromium.connect_over_cdp(endpoint, timeout=5000)
            if new_tab:
                if len(browser.contexts) != 1:
                    raise RuntimeError("Expected one Edge browser context")
                ctx = browser.contexts[0]
                self._page = ctx.new_page()
            else:
                matches = [
                    p for context in browser.contexts for p in context.pages
                    if p.url.split("?", 1)[0].rstrip("/") == url.rstrip("/")
                ]
                if len(matches) != 1:
                    raise RuntimeError("Expected one matching BlaBlaCar tab")
                self._page = matches[0]
                ctx = self._page.context
            self._cdp_actions = True
            self._page.bring_to_front()
            def _close_unexpected_popup(popup: Page) -> None:
                if self._state == SessionState.ACTIVE and popup is not self._page:
                    try:
                        popup.close()
                    except Error:
                        pass
            self._page.on("popup", _close_unexpected_popup)
            self._resources.callback(self._page.remove_listener, "popup", _close_unexpected_popup)
            self._resources.callback(self._release_cdp_routes)
            self._arm_cdp_routes()
            self._page.on("framenavigated", self._on_navigation)
            self._resources.callback(self._page.remove_listener, "framenavigated", self._on_navigation)
            self._state = SessionState.ACTIVE
            if new_tab:
                self._blablacar_opening = True
                try:
                    response = self._page.goto(url, wait_until="domcontentloaded", timeout=15000)
                finally:
                    self._blablacar_opening = False
                if response is None or response.status != 200:
                    self.handoff_reason = "BLABLACAR_HTTP_" + str(response.status if response else "UNKNOWN")
                    self.handoff(terminal=True)
                else:
                    try:
                        self._page.wait_for_load_state("load", timeout=6000)
                    except PlaywrightTimeoutError:
                        pass
            self._loaded_url = self._page.url
            if self._state == SessionState.ACTIVE:
                self.observe(tab_id)
                self._snapshot = None
            return tab_id
        except BaseException:
            self.close()
            raise

    def _blablacar_page(self, tab_id: str) -> Page:
        self.observe(tab_id)
        return self._require_agent_page(tab_id)

    def blablacar_steps(self, tab_id: str) -> tuple[str, ...]:
        """Offer allowed BlaBlaCar form actions from the current verified DOM."""
        page = self._blablacar_page(tab_id)
        goal = self._blablacar_goal
        if goal is None or self._blablacar_submitted:
            return ()
        if page.url.split("?", 1)[0].rstrip("/") != blablacar_controls.ENTRY_URL.rstrip("/"):
            return ()
        if blablacar_controls.cookies_button(page).count() == 1:
            return ("cookies",)
        state = blablacar_controls.read_form_state(page)
        if state is None:
            return ()
        if state.get("accommodation_checked"):
            return ("partner_accommodation",)
        steps: list[str] = []
        if not self._blablacar_origin_confirmed or not blablacar_controls.city_matches(str(state.get("origin", "")), goal.origin):
            steps.append("origin")
        if not self._blablacar_destination_confirmed or not blablacar_controls.city_matches(str(state.get("destination", "")), goal.destination):
            steps.append("destination")
        if not blablacar_controls.date_matches(state, goal.departure):
            steps.append("departure_date")
        if not blablacar_controls.party_matches(state, goal.adults):
            steps.append("passengers")
        if not steps:
            steps.append("submit")
        return tuple(step for step in steps if blablacar_controls.control(page, step).count() == 1)

    def act_blablacar(self, tab_id: str, step: str, *, deadline: float) -> None:
        """Execute one verified BlaBlaCar form step with Policy and DOM readback."""
        if step not in self.blablacar_steps(tab_id):
            raise BlaBlaCarActionError(f"BLABLACAR_STEP_MISSING:{step}", "BlaBlaCar operation is unavailable")
        goal = self._blablacar_goal
        assert goal is not None

        def click(locator, *, target: str = step, navigation: bool = False) -> None:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise BlaBlaCarActionError(f"BLABLACAR_DEADLINE_EXPIRED:{target}", "BlaBlaCar deadline expired")
            try:
                count = locator.count()
            except Error as exc:
                raise BlaBlaCarActionError(f"BLABLACAR_{type(exc).__name__}:{target}", "Control count failed") from None
            if count != 1:
                raise BlaBlaCarActionError(f"BLABLACAR_CONTROL_COUNT_{count}:{target}", "Control is not unique")
            try:
                enabled = locator.is_enabled(timeout=500)
            except PlaywrightTimeoutError:
                raise BlaBlaCarActionError(f"BLABLACAR_ENABLED_TIMEOUT:{target}", "Control enabled check timed out") from None
            except Error as exc:
                raise BlaBlaCarActionError(f"BLABLACAR_{type(exc).__name__}:{target}", "Control enabled check failed") from None
            if not enabled:
                raise BlaBlaCarActionError(f"BLABLACAR_CONTROL_DISABLED:{target}", "Control is disabled")
            self._snapshot = None
            try:
                locator.click(timeout=min(remaining * 1000, 5000 if navigation else 4000))
            except PlaywrightTimeoutError:
                raise BlaBlaCarActionError(f"BLABLACAR_CLICK_TIMEOUT:{target}", "Control click timed out") from None
            except Error as exc:
                raise BlaBlaCarActionError(f"BLABLACAR_{type(exc).__name__}:{target}", "Control click failed") from None

        page = self._require_agent_page(tab_id)
        if step == "cookies":
            click(blablacar_controls.cookies_button(page))
            sleep(0.25)
            if blablacar_controls.cookies_button(self._blablacar_page(tab_id)).count() > 0:
                raise BlaBlaCarActionError("BLABLACAR_COOKIES_PERSISTED:cookies", "Cookie banner did not dismiss")
            return

        if step == "partner_accommodation":
            self._snapshot = None
            try:
                ok = blablacar_controls.uncheck_accommodation(page, timeout_ms=min((deadline - monotonic()) * 1000, 2000))
            except Error as exc:
                raise BlaBlaCarActionError(f"BLABLACAR_{type(exc).__name__}:partner_accommodation", "Could not uncheck accommodation") from None
            if not ok:
                raise BlaBlaCarActionError("BLABLACAR_ACCOMMODATION_STILL_CHECKED", "Partner accommodation stayed checked")
            return

        if step in ("origin", "destination"):
            city = goal.origin if step == "origin" else goal.destination
            inp = blablacar_controls.control(page, step)
            click(inp)
            try:
                inp.fill(city, timeout=min(max(1, (deadline - monotonic()) * 1000), 2500))
            except Error as exc:
                raise BlaBlaCarActionError(f"BLABLACAR_{type(exc).__name__}:{step}_fill", "City input failed") from None
            options = page.locator('[role="option"]:visible')
            try:
                options.first.wait_for(state="visible", timeout=min(max(1, (deadline - monotonic()) * 1000), 4000))
            except PlaywrightTimeoutError:
                raise BlaBlaCarActionError(f"BLABLACAR_SUGGESTIONS_TIMEOUT:{step}", "City suggestions did not appear") from None
            chosen = None
            for idx in range(min(options.count(), 12)):
                cand = options.nth(idx)
                try:
                    txt = (cand.inner_text(timeout=500) or "").strip()
                except Error:
                    continue
                first_line = txt.splitlines()[0].strip() if txt else ""
                if blablacar_controls.city_matches(first_line, city) and "airport" not in txt.casefold() and "aéroport" not in txt.casefold():
                    chosen = cand
                    break
            if chosen is None:
                raise BlaBlaCarActionError(f"BLABLACAR_CITY_OPTION_MISSING:{step}", "No matching city suggestion")
            click(chosen, target=f"{step}_option")
            sleep(0.25)
            state = blablacar_controls.read_form_state(self._blablacar_page(tab_id))
            if state is None or not blablacar_controls.city_matches(str(state.get(step, "")), city):
                raise BlaBlaCarActionError(f"BLABLACAR_STATE_MISMATCH:{step}", "City value was not retained")
            if step == "origin":
                self._blablacar_origin_confirmed = True
            else:
                self._blablacar_destination_confirmed = True
            return

        if step == "departure_date":
            date_btn = blablacar_controls.control(page, "departure_date")
            if blablacar_controls.calendar_container(page) is None:
                click(date_btn)
            for _ in range(14):
                page = self._blablacar_page(tab_id)
                state = blablacar_controls.read_form_state(page)
                if state and blablacar_controls.date_matches(state, goal.departure):
                    if blablacar_controls.calendar_container(page) is not None:
                        page.keyboard.press("Escape")
                    return
                action = blablacar_controls.calendar_action(page, goal.departure)
                if action is None:
                    if blablacar_controls.calendar_container(page) is None:
                        click(blablacar_controls.control(page, "departure_date"), target="departure_date_reopen")
                        continue
                    raise BlaBlaCarActionError("BLABLACAR_CALENDAR_MISSING:departure_date", "Calendar control unavailable")
                click(action, target="departure_date_calendar")
                sleep(0.2)
            raise BlaBlaCarActionError("BLABLACAR_STATE_MISMATCH:departure_date", "Calendar did not confirm requested date")

        if step == "passengers":
            seats_btn = blablacar_controls.control(page, "passengers")
            cid = seats_btn.get_attribute("aria-controls")
            dlg = page.locator(f"#{cid}:visible") if cid else page.locator('[role="dialog"]:visible')
            if dlg.count() != 1:
                click(seats_btn)
                sleep(0.25)
                cid = seats_btn.get_attribute("aria-controls")
                dlg = page.locator(f"#{cid}:visible") if cid else page.locator('[role="dialog"]:visible')
            for _ in range(10):
                page = self._blablacar_page(tab_id)
                if dlg.count() != 1:
                    click(blablacar_controls.control(page, "passengers"), target="passengers_reopen")
                    sleep(0.25)
                    cid = blablacar_controls.control(page, "passengers").get_attribute("aria-controls")
                    dlg = page.locator(f"#{cid}:visible") if cid else page.locator('[role="dialog"]:visible')
                checked_count = dlg.locator('input[type="checkbox"]:checked').count()
                if checked_count == goal.adults:
                    page.keyboard.press("Escape")
                    sleep(0.25)
                    state = blablacar_controls.read_form_state(self._blablacar_page(tab_id))
                    if state and blablacar_controls.party_matches(state, goal.adults):
                        return
                    raise BlaBlaCarActionError("BLABLACAR_STATE_MISMATCH:passengers", "Passenger count not retained")
                if checked_count > goal.adults:
                    # Uncheck excess passengers if a tab started with more than goal.adults.
                    extra = dlg.locator('input[type="checkbox"]:checked').nth(checked_count - 1)
                    extra_id = extra.get_attribute("id")
                    target_cb = dlg.locator(f'label[for="{extra_id}"]') if extra_id else extra
                    click(target_cb, target="passengers_remove")
                    sleep(0.25)
                    continue
                add_btn = dlg.locator('button[data-testid="e2e-passenger-add-passenger"]:visible')
                click(add_btn, target="passengers_add")
                menu = page.locator('[role="menu"]:visible')
                try:
                    menu.wait_for(state="visible", timeout=min(max(1, (deadline - monotonic()) * 1000), 2500))
                except PlaywrightTimeoutError:
                    raise BlaBlaCarActionError("BLABLACAR_DIALOG_NOT_OPEN:passengers_menu", "Age menu did not open") from None
                adult_item = menu.locator('[data-testid="e2e-age-category-selection-1"]:visible')
                if adult_item.count() != 1:
                    adult_item = menu.locator('[role="menuitem"]:visible').filter(has_text="Adulte (27 à 59 ans)")
                click(adult_item, target="passengers_adult_item")
                sleep(0.35)
            raise BlaBlaCarActionError("BLABLACAR_STATE_MISMATCH:passengers", "Passenger count did not converge")

        if step == "submit":
            if self._blablacar_submitted:
                raise BlaBlaCarActionError("BLABLACAR_ALREADY_SUBMITTED:submit", "Search already submitted")
            state = blablacar_controls.read_form_state(page)
            if (
                state is None
                or state.get("accommodation_checked")
                or not blablacar_controls.city_matches(str(state.get("origin", "")), goal.origin)
                or not blablacar_controls.city_matches(str(state.get("destination", "")), goal.destination)
                or not blablacar_controls.date_matches(state, goal.departure)
                or not blablacar_controls.party_matches(state, goal.adults)
            ):
                raise BlaBlaCarActionError("BLABLACAR_FORM_NOT_READY:submit", "Form does not match request")
            self._blablacar_submitted = True
            self._cdp_search_armed = True
            try:
                click(blablacar_controls.control(page, "submit"), navigation=True)
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise BlaBlaCarActionError("BLABLACAR_DEADLINE_EXPIRED:submit", "Search deadline expired")
                try:
                    page.wait_for_url(
                        lambda url: blablacar_controls.matches_search_url(url, goal),
                        wait_until="domcontentloaded",
                        timeout=min(remaining * 1000, 15000),
                    )
                except PlaywrightTimeoutError:
                    raise BlaBlaCarActionError("BLABLACAR_URL_TIMEOUT:submit", "Search URL confirmation timed out") from None
                self._loaded_url = page.url
                self.observe(tab_id)
                self._snapshot = None
            finally:
                self._cdp_search_armed = False
            return

    def read_blablacar_leg(self, tab_id: str, *, timeout: float = 15.0) -> dict:
        """Phase 2 (100% Python + Policy, 0 Groq): read /search #content-BUS and open one /trip detail."""
        goal = self._blablacar_goal
        if goal is None:
            raise RuntimeError("No BlaBlaCar search")
        deadline = monotonic() + timeout
        results = blablacar.BlaBlaCarB19Results("read_error")
        while monotonic() < deadline:
            page = self._blablacar_page(tab_id)
            if not blablacar_controls.matches_search_url(page.url, goal):
                sleep(0.25)
                continue
            bus_tab = page.locator('[role="tab"]#BUS')
            if bus_tab.count() == 1 and bus_tab.get_attribute("aria-selected") == "false":
                try:
                    bus_tab.click(timeout=1500)
                except Error:
                    pass
                sleep(0.3)
            results = blablacar.read_blablacar_b19_results(page, goal)
            if results.status != "read_error":
                break
            sleep(0.35)
        if results.status == "no_matching_carrier":
            for _ in range(3):
                page = self._blablacar_page(tab_id)
                load_more = page.locator('button[data-testid="e2e-load-more"]:visible')
                if load_more.count() != 1:
                    break
                try:
                    safe = load_more.evaluate("(e) => !e.form && !e.hasAttribute('formaction')")
                except Error:
                    break
                if not safe:
                    break
                try:
                    load_more.click(timeout=2500)
                except Error:
                    break
                sleep(0.6)
                inner_deadline = monotonic() + 5.0
                while monotonic() < inner_deadline:
                    page = self._blablacar_page(tab_id)
                    results = blablacar.read_blablacar_b19_results(page, goal)
                    if results.status != "read_error":
                        break
                    sleep(0.25)
                if results.status == "results":
                    break
        if results.status != "results":
            return {"status": results.status, "seen_other_cards": results.seen_other_cards}
        chosen = blablacar.pick_blablacar_ouibus_offer(results.offers)
        if chosen is None:
            return {"status": "read_error", "seen_other_cards": results.seen_other_cards}

        page = self._blablacar_page(tab_id)
        if not blablacar_controls.matches_trip_url(
            chosen.trip_url, trip_id=chosen.trip_id, departure=goal.departure, adults=goal.adults
        ):
            return {"status": "read_error", "reason": "TRIP_URL_MISMATCH"}
        self._blablacar_trip_target = chosen.trip_url
        try:
            response = page.goto(chosen.trip_url, wait_until="domcontentloaded", timeout=15000)
        except Error:
            self._blablacar_trip_target = None
            return {"status": "read_error", "reason": "TRIP_NAV_ERROR"}
        finally:
            self._blablacar_trip_target = None
        if response is None or response.status != 200:
            code = response.status if response is not None else "UNKNOWN"
            self.handoff_reason = f"BLABLACAR_HTTP_{code}"
            self.handoff(terminal=True)
            return {"status": "handoff", "reason": self.handoff_reason}
        self._loaded_url = page.url
        detail = None
        detail_deadline = monotonic() + 10.0
        while monotonic() < detail_deadline:
            page = self._blablacar_page(tab_id)
            detail = blablacar.read_blablacar_trip_detail(
                page,
                expected_origin=goal.origin,
                expected_destination=goal.destination,
                expected_departure=goal.departure,
            )
            if detail is not None and detail.party_total is not None:
                break
            sleep(0.25)
        if detail is None:
            return {"status": "read_error", "reason": "TRIP_DETAIL_UNREADABLE"}
        return {
            "status": "detail_read",
            "card": {
                "trip_id": chosen.trip_id,
                "departure": chosen.departure.isoformat(),
                "departure_time": chosen.departure_time.strftime("%H:%M") if chosen.departure_time else None,
                "label": chosen.label,
                "party_price_cents": chosen.party_price_cents,
                "trip_url": chosen.trip_url,
                "clean_trip_url": blablacar_controls.sanitize_trip_url(chosen.trip_url),
            },
            "detail": {
                "carrier": detail.carrier,
                "trip_id": detail.trip_id,
                "departure": detail.departure.isoformat(),
                "departure_time": detail.departure_time.strftime("%H:%M") if detail.departure_time else None,
                "arrival_time": detail.arrival_time.strftime("%H:%M") if detail.arrival_time else None,
                "origin_station": detail.origin_station,
                "destination_station": detail.destination_station,
                "adults": detail.adults,
                "party_total": str(detail.party_total) if detail.party_total is not None else None,
                "passenger_amounts": [str(a) for a in detail.passenger_amounts],
                "fee_included": detail.fee_included,
                "fee_lines": list(detail.fee_lines),
                "conditional_fees": list(detail.conditional_fees),
                "availability": detail.availability,
                "stopped_before_booking": detail.stopped_before_booking,
                "station_order_valid": detail.station_order_valid,
            },
        }

    def blablacar_detail_matches(self, tab_id: str, expected: dict) -> bool:
        goal = self._blablacar_goal
        if goal is None:
            return False
        try:
            page = self._blablacar_page(tab_id)
        except RuntimeError:
            return False
        detail = blablacar.read_blablacar_trip_detail(
            page,
            expected_origin=goal.origin,
            expected_destination=goal.destination,
            expected_departure=goal.departure,
        )
        if detail is None:
            return False
        return (
            detail.trip_id == expected.get("trip_id")
            and detail.departure.isoformat() == expected.get("departure")
            and detail.adults == expected.get("adults")
            and (str(detail.party_total) if detail.party_total is not None else None) == expected.get("party_total")
            and detail.station_order_valid
            and detail.stopped_before_booking
        )

    def probe_blablacar_reopen(self, tab_id: str, clean_trip_url: str, expected: dict) -> dict:
        """Probe sanitized /trip URL inside a fresh BrowserContext (B13 / B19.5)."""
        goal = self._blablacar_goal
        page = self._blablacar_page(tab_id)
        browser = page.context.browser
        assert goal is not None and browser is not None
        if not blablacar_controls.matches_trip_url(
            clean_trip_url, trip_id=str(expected.get("trip_id", "")),
            departure=goal.departure, adults=goal.adults,
        ):
            return {"probe_status": "unverified", "http_status": None}
        context = browser.new_context(service_workers="block", accept_downloads=False)
        try:
            clean = context.new_page()

            def guard(route: Route) -> None:
                request = route.request
                if request.is_navigation_request() and (
                    request.method != "GET"
                    or request.url != clean_trip_url
                    or request.frame != clean.main_frame
                ):
                    route.abort()
                else:
                    route.continue_()

            context.route("**/*", guard)
            response = clean.goto(clean_trip_url, wait_until="domcontentloaded", timeout=12000)
            http_status = response.status if response is not None else None
            if http_status in (401, 403, 429):
                return {"probe_status": f"http_{http_status}", "http_status": http_status}
            if http_status != 200:
                return {"probe_status": "unverified", "http_status": http_status}
            deadline = monotonic() + 10.0
            while monotonic() < deadline:
                snap = observe_page(clean, tab_id="probe", snapshot_id=uuid4().hex)
                if snap.provider_session_paused or "captcha" in snap.observation.handoff_signals:
                    return {"probe_status": "blocked", "http_status": http_status}
                detail = blablacar.read_blablacar_trip_detail(
                    clean,
                    expected_origin=goal.origin,
                    expected_destination=goal.destination,
                    expected_departure=goal.departure,
                )
                if detail is not None and detail.party_total is not None:
                    full_ok = (
                        detail.trip_id == expected.get("trip_id")
                        and detail.departure.isoformat() == expected.get("departure")
                        and detail.adults == expected.get("adults")
                        and str(detail.party_total) == expected.get("party_total")
                        and detail.carrier in ("BlaBlaCar Bus", "OUIBUS")
                        and detail.station_order_valid
                        and detail.stopped_before_booking
                    )
                    return {
                        "probe_status": "full_verified" if full_ok else "search_only",
                        "http_status": http_status,
                    }
                sleep(0.25)
            return {"probe_status": "unverified", "http_status": http_status}
        except Error:
            return {"probe_status": "unverified", "http_status": None}
        finally:
            context.close()

    def _arm_cdp_routes(self) -> None:
        assert self._page is not None
        session = self._page.context.new_cdp_session(self._page)
        self._cdp_session = session
        self._cdp_main_frame = session.send("Page.getFrameTree")["frameTree"]["frame"]["id"]
        session.on("Fetch.requestPaused", self._guard_cdp_document)
        session.send("Fetch.enable", {"patterns": [{"resourceType": "Document"}]})

    def _release_cdp_routes(self) -> None:
        self._cdp_search_armed = False
        session, self._cdp_session = self._cdp_session, None
        if session is not None and self.tab_open:
            try:
                session.send("Fetch.disable")
            finally:
                session.detach()

    def _matches_eurostar_search(self, url: str) -> bool:
        if self._eurostar_departure is None or not check_url_allowed(url, self._policy).allowed:
            return False
        address = urlsplit(url)
        expected = {
            "origin": [_EUROSTAR_STATIONS[self._eurostar_origin]],
            "destination": [_EUROSTAR_STATIONS[self._eurostar_destination]],
            "outbound": [self._eurostar_departure.isoformat()],
            "adult": [str(self._eurostar_adults)],
        }
        if self._eurostar_return is not None:
            expected["inbound"] = [self._eurostar_return.isoformat()]
        return address.path == "/search/fr-fr" and not address.fragment and parse_qs(
            address.query, keep_blank_values=True,
        ) == expected

    def _guard_cdp_document(self, event: dict) -> None:
        session = self._cdp_session
        if session is None:
            return
        request = event["request"]
        params = {"requestId": event["requestId"]}
        goal = self._accor_goal
        bla_goal = self._blablacar_goal
        allowed = False
        if event.get("frameId") == self._cdp_main_frame and request["method"] == "GET":
            if bla_goal is not None:
                if self._blablacar_opening and request["url"] == blablacar_controls.ENTRY_URL:
                    allowed = True
                    self._blablacar_opening = False
                elif self._cdp_search_armed and blablacar_controls.matches_search_url(request["url"], bla_goal):
                    allowed = True
                    self._cdp_search_armed = False
                elif self._blablacar_trip_target is not None and request["url"] == self._blablacar_trip_target:
                    allowed = True
                    self._blablacar_trip_target = None
            elif goal is None:
                allowed = self._cdp_search_armed and self._matches_eurostar_search(request["url"])
                if allowed:
                    self._cdp_search_armed = False
            elif self._accor_opening and request["url"] == goal.property_url:
                allowed = True
                self._accor_opening = False
            elif self._cdp_search_armed:
                allowed = accor_controls.matches_search(request["url"], goal)
                if allowed:
                    self._cdp_search_armed = False
        if allowed:
            session.send("Fetch.continueRequest", params)
        else:
            session.send("Fetch.failRequest", {**params, "errorReason": "BlockedByClient"})

    def _bind_eurostar_controls(self, snapshot: ObservationBundle) -> None:
        assert self._page is not None
        scope = _EUROSTAR_FORM
        fill_selectors = {
            label: f'{scope} input[data-testid="{label}-field"][aria-label="{label}"][type=text]'
            for label in ("origin", "destination")
        }
        click_selector = f'{scope} button[data-testid="start-date"][type=button]:not([formaction])'
        return_click_selector = f'{scope} button[data-testid="end-date"][type=button]:not([formaction])'
        self._fill_controls.clear()
        self._click_controls.clear()
        for target in snapshot.targets.values():
            if target.disabled or target.is_sensitive or target.is_payment:
                continue
            if target.role == "combobox" and target.label in fill_selectors and not target.readonly:
                controls, selector = self._fill_controls, fill_selectors[target.label]
            elif target.role == "button" and target.label.startswith("Date du trajet aller,"):
                controls, selector = self._click_controls, click_selector
            elif (
                self._eurostar_return is not None
                and target.role == "button"
                and target.label.startswith(("Ajouter une date retour,", "Date du trajet retour,"))
            ):
                controls, selector = self._click_controls, return_click_selector
            elif self._eurostar_departure is not None:
                selector = self._eurostar_search_control(target.label, target.role)
                if selector is None:
                    continue
                controls = self._click_controls
            else:
                continue
            selector += ":visible"
            anchor = self._page.locator(selector)
            if anchor.count() == 1 and resolve_target_locator(self._page, target).and_(anchor).count() == 1:
                controls[target.label] = selector
        self._policy = replace(
            self._policy, allowed_fill_labels=frozenset(self._fill_controls),
            allowed_click_labels=frozenset(self._click_controls),
        )

    def dismiss_eurostar_cookie_banner(self, tab_id: str) -> PermissionDecision:
        """Dismiss the first-party consent dialog using the necessary-only choice."""
        page = self._require_agent_page(tab_id)
        banner = page.locator(_EUROSTAR_COOKIE_BANNER)
        if not banner.is_visible():
            return PermissionDecision(True, "ALLOWED", "No visible Eurostar cookie banner")
        view = self.observe(tab_id)
        candidates = [
            element for element in view.elements
            if element.role == "button" and element.label == _EUROSTAR_COOKIE_LABEL
        ]
        for element in candidates:
            action = BrowserAction(tab_id, view.snapshot_id, "click", element.element_id)
            if not self.preview_action(action).allowed:
                continue
            decision = self.act(action)
            if not decision.allowed:
                return decision
            try:
                banner.wait_for(state="hidden", timeout=3000)
            except PlaywrightTimeoutError:
                return PermissionDecision(False, "EUROSTAR_COOKIES_PERSISTED", "Cookie dialog stayed open")
            return decision
        return PermissionDecision(False, "EUROSTAR_COOKIE_CONTROL_UNAVAILABLE", "Necessary-only choice unavailable")

    def _eurostar_search_control(self, label: str, role: str) -> str | None:
        scope = _EUROSTAR_FORM
        if role in ("option", "button"):
            for station, station_id in _EUROSTAR_STATIONS.items():
                if label.startswith(station + ","):
                    return f'{scope} button[role=option][data-testid="all-destinations-{station_id}"][type=button]:not([formaction])'
        if role != "button":
            return None
        if label == _EUROSTAR_COOKIE_LABEL:
            return _EUROSTAR_COOKIE_BUTTON
        if label == "Rechercher":
            return _EUROSTAR_SUBMIT
        if _EUROSTAR_PARTY_LABEL.match(label):
            return f'{scope} button[aria-label*="passag"][type=button]:not([formaction])'
        if label == "Ajouter un adulte":
            return f'{scope} button[data-testid=adult-add][type=button]:not([formaction])'
        if label == "Retirer un adulte":
            return f'{scope} button[data-testid=adult-remove][type=button]:not([formaction])'
        if label == "OK":
            travellers_ok = f'{scope} button[data-testid=travellers-submit][type=button]:not([formaction])'
            if self._page is not None and self._page.locator(travellers_ok + ":visible").count() == 1:
                return travellers_ok
            return f'{scope} [data-testid="date-selector-full-screen-container"] button[type=button]:not([formaction]):has-text("OK")'
        assert self._eurostar_departure is not None
        parts = label.split()
        if len(parts) == 5 and parts[4].casefold() == "sélectionné":
            parts = parts[:4]
        if len(parts) != 4:
            return None
        target_dates = [self._eurostar_departure]
        if self._eurostar_return is not None and self._eurostar_return != self._eurostar_departure:
            target_dates.append(self._eurostar_return)
        month_word = parts[2].casefold()
        for target_date in target_dates:
            if (
                parts[1] == str(target_date.day)
                and parts[3] == str(target_date.year)
                and month_word == _FRENCH_MONTHS[target_date.month]
            ):
                return f'{scope} [role=button][data-date="{target_date.isoformat()}"]'
        return None

    def _submit_eurostar(self, page: Page, handle: ElementHandle) -> PermissionDecision:
        scope = page.locator(_EUROSTAR_FORM)
        party_prefix = "1 adulte," if self._eurostar_adults == 1 else f"{self._eurostar_adults} adultes,"
        if (
            scope.get_by_test_id("origin-field").input_value(timeout=1000) != self._eurostar_origin
            or scope.get_by_test_id("destination-field").input_value(timeout=1000) != self._eurostar_destination
            or scope.locator(f'button[aria-label^="{party_prefix}"]').count() != 1
        ):
            return PermissionDecision(False, "SEARCH_NOT_CONFIRMED", "Station or passenger selection differs from the goal")
        self._cdp_search_armed = True
        try:
            with page.expect_response(
                lambda response: response.request.is_navigation_request()
                and self._matches_eurostar_search(response.url),
                timeout=12000,
            ) as event:
                handle.click(timeout=3000)
            response = event.value
            if not response.ok:
                self.handoff_reason = f"HTTP_{response.status}"
                self.handoff(terminal=True)
                return PermissionDecision(False, self.handoff_reason, "Provider returned an HTTP error")
            page.wait_for_url(lambda url: self._matches_eurostar_search(url), wait_until="domcontentloaded", timeout=10000)
            self._loaded_url = page.url
            # A result page may replace its DOM during hydration. The caller
            # observes again before reading a result or proposing an action.
            try:
                self.observe(self._tab_id or "")
            except RuntimeError:
                if not self._matches_eurostar_search(page.url):
                    raise
            finally:
                self._snapshot = None
            if self._state == SessionState.HANDED_OFF:
                return PermissionDecision(False, self.handoff_reason or "HANDOFF", "User control is required")
            return PermissionDecision(True, "ALLOWED", "Verified search was opened")
        except Error:
            self.handoff_reason = "SEARCH_NAVIGATION_FAILED"
            if self.tab_open:
                self.handoff(terminal=True)
            return PermissionDecision(False, self.handoff_reason, "Search did not reach the approved result page")
        finally:
            self._cdp_search_armed = False

    def _open_window(self) -> None:
        playwright = self._resources.enter_context(sync_playwright())
        browser = playwright.chromium.launch(headless=self._headless)
        self._resources.callback(browser.close)
        context = browser.new_context(service_workers="block", accept_downloads=False)
        self._resources.callback(context.close)
        self._context = context
        context.route("**/*", self._route_provider if self._provider else self._serve_document)
        if not self._provider:
            context.route_web_socket("**/*", lambda socket: socket.close())

        self._page = context.new_page()
        self._page.on("framenavigated", self._on_navigation)
        context.on("page", self._close_unowned_page)

    def _close_unowned_page(self, page: Page) -> None:
        if self._state != SessionState.HANDED_OFF or not self._provider:
            page.close()

    def read_title(self, tab_id: str) -> str:
        return self._require_agent_page(tab_id).title()

    def observe(self, tab_id: str) -> BrowserObservation:
        """Return the sanitized view and keep locator metadata inside Controller."""
        self._snapshot = None
        page = self._require_agent_page(tab_id)
        try:
            snapshot = observe_page(page, tab_id=tab_id, snapshot_id=uuid4().hex)
        except Error:
            raise RuntimeError("The page could not be observed") from None
        self._require_agent_page(tab_id)
        block = self._provider_block(snapshot)
        if block:
            self.handoff_reason = block
            self.handoff(terminal=block in ("SESSION_PAUSED", "PAYMENT"))
            return replace(snapshot.observation, elements=(), results=())
        if self._cdp_actions and self._accor_goal is None:
            self._bind_eurostar_controls(snapshot)
            self._require_agent_page(tab_id)
        self._snapshot = snapshot
        return snapshot.observation

    def _provider_block(self, snapshot: ObservationBundle) -> str | None:
        if not self._provider:
            return None
        if snapshot.provider_session_paused:
            return "SESSION_PAUSED"
        if "captcha" in snapshot.observation.handoff_signals:
            return "CAPTCHA"
        if self._cdp_actions and self._page is not None:
            # Header sign-in links and hidden forms are common on public pages.
            # A visible sensitive input inside a modal requires user control.
            modal = self._page.locator(
                '[role=dialog]:visible, dialog[open]:visible, [aria-modal=true]:visible'
            )
            if modal.locator('input[autocomplete=one-time-code]:visible').count():
                return "2FA"
            if modal.locator('input[type=password]:visible').count():
                return "LOGIN"
            if modal.locator('input[autocomplete^=cc-]:visible').count():
                return "PAYMENT"
            if modal.locator('input[type=email]:visible, input[type=tel]:visible').count():
                return "SENSITIVE_INPUT"
        return None

    def eurostar_form_matches_goal(self, tab_id: str) -> bool:
        page = self._require_agent_page(tab_id)
        if not self._cdp_actions or self._eurostar_departure is None:
            return False
        party_prefix = "1 adulte," if self._eurostar_adults == 1 else f"{self._eurostar_adults} adultes,"
        return page.locator(_EUROSTAR_FORM).evaluate(
            """(form, goal) => {
                const fmt = new Intl.DateTimeFormat("fr-FR", {
                    weekday: "short", day: "numeric", month: "short", timeZone: "UTC"
                });
                const expectedOut = fmt.format(new Date(goal.departure));
                const departure = form.querySelector('[data-testid="start-date"]');
                const value = field => form.querySelector('[data-testid="' + field + '-field"]')?.value;
                const baseOk = value("origin") === goal.origin
                    && value("destination") === goal.destination
                    && !!form.querySelector('button[aria-label^="' + goal.partyPrefix + '"]')
                    && !!departure?.getAttribute("aria-label")?.includes(", " + expectedOut + ",");
                if (!baseOk) return false;
                if (!goal.returnDate) return true;
                const expectedIn = fmt.format(new Date(goal.returnDate));
                const ret = form.querySelector('[data-testid="end-date"]');
                return !!ret?.getAttribute("aria-label")?.includes(", " + expectedIn + ",");
            }""",
            {
                "origin": self._eurostar_origin,
                "destination": self._eurostar_destination,
                "departure": self._eurostar_departure.isoformat(),
                "returnDate": self._eurostar_return.isoformat() if self._eurostar_return else None,
                "partyPrefix": party_prefix,
            },
            timeout=1000,
        )

    def eurostar_results_ready(self, tab_id: str) -> bool:
        """Check the approved search and the displayed trip summary."""
        page = self._require_agent_page(tab_id)
        if not self._cdp_actions or not self._matches_eurostar_search(page.url):
            return False
        party_text = "1 adulte" if self._eurostar_adults == 1 else f"{self._eurostar_adults} adultes"
        return page.locator("body").evaluate(
            """(body, expected) => {
                const lines = body.innerText.split("\\n").map(line => line.trim());
                return expected.every(value => lines.includes(value))
                    && !!body.querySelector('[data-testid="search-results-outbound-item"]');
            }""",
            [self._eurostar_origin, self._eurostar_destination, party_text],
            timeout=1000,
        )

    def read_eurostar_direction(
        self, tab_id: str, search: EurostarSearch, direction: Direction,
    ) -> EurostarResults:
        """Observe B07 safety signals, then read one Eurostar direction panel on /search/fr-fr."""
        page = self._require_agent_page(tab_id)
        self.observe(tab_id)
        if self._state != SessionState.ACTIVE:
            return EurostarResults("read_error")
        if not _url_matches_search(page.url, search, direction=direction):
            return EurostarResults("read_error")
        return read_eurostar_results(page, search=search, direction=direction)

    def select_eurostar_standard_offer(
        self, tab_id: str, search: EurostarSearch, direction: Direction, trip_id: str,
    ) -> PermissionDecision:
        """Select a specific Eurostar Standard train card while staying strictly on /search/fr-fr."""
        if self._state != SessionState.ACTIVE or self._page is None or self._page.is_closed():
            return PermissionDecision(False, CODE_CONTROLLER_NOT_ACTIVE, "Controller is not active")
        if tab_id != self._tab_id:
            return PermissionDecision(False, "UNKNOWN_TAB", "Tab is not permitted by policy")
        page = self._page
        if not _url_matches_search(page.url, search, direction=direction):
            return PermissionDecision(False, CODE_FIELD_NOT_ALLOWED, "Page URL does not match requested direction")

        view = self.observe(tab_id)
        if self._state != SessionState.ACTIVE or "captcha" in view.handoff_signals:
            return PermissionDecision(False, self.handoff_reason or "HANDOFF", "User control is required")

        region = f"search-results-{direction}"
        card = page.locator(f'[data-testid="{region}-item"]:has([id^="train-timing-{trip_id}-"])')
        if card.count() != 1:
            return PermissionDecision(False, "CONTROL_UNAVAILABLE", "Requested train card is not uniquely available")
        fare_button = card.locator(
            f'button[data-testid="{region}-tab"]:not([disabled]):not([aria-disabled="true"])'
        ).filter(has_text="Eurostar Standard")
        if fare_button.count() != 1:
            return PermissionDecision(False, "CONTROL_UNAVAILABLE", "Standard fare button is unavailable")
        try:
            if self._cdp_actions:
                page.bring_to_front()
            fare_button.first.click(timeout=3000)
            # If clicking the Standard tab reveals an in-panel selection button
            # (still inside the results region and never payment/checkout), click it.
            confirm = page.locator(
                f'[data-testid="{region}"] button[type=button]:not([formaction]):visible'
            ).filter(has_text=re.compile(r"^(?:Sélectionner|Choisir ce tarif|Select)$", re.IGNORECASE))
            if confirm.count() == 1:
                confirm.first.click(timeout=3000)
            if direction == "outbound":
                # Wait briefly for outbound leg to register in the basket or switch to inbound.
                try:
                    page.locator('[data-testid="search-outbound-basket-train-item"]').first.wait_for(
                        state="visible", timeout=2500,
                    )
                except Error:
                    pass
                inbound_visible = page.locator('[data-testid="search-results-inbound"]:visible').count() > 0
                if not inbound_visible:
                    next_btn = page.locator(
                        '[data-testid="basket-primary-button"]:visible, [data-testid="cta-btn"]:visible'
                    )
                    if next_btn.count() >= 1:
                        btn_text = (next_btn.first.inner_text(timeout=1000) or "").strip()
                        if (
                            re.search(r"retour|continuer|suivant", btn_text, re.IGNORECASE)
                            and not re.search(r"paiement|payer|pay|checkout", btn_text, re.IGNORECASE)
                        ):
                            next_btn.first.click(timeout=3000)
        except Error:
            return PermissionDecision(False, "CONTROL_UNAVAILABLE", "Standard fare could not be selected")

        if not _url_matches_search(page.url, search, direction=None):
            self.handoff_reason = "UNEXPECTED_NAVIGATION"
            self.handoff(terminal=True)
            return PermissionDecision(False, "UNEXPECTED_NAVIGATION", "Selection left the approved search page")
        self._loaded_url = page.url
        self._snapshot = None
        return PermissionDecision(True, "ALLOWED", "Selected verified Eurostar Standard fare")

    def read_eurostar_summary(self, tab_id: str, search: EurostarSearch) -> EurostarSummary:
        """Read displayed round-trip group total and fee evidence on /search/fr-fr."""
        page = self._require_agent_page(tab_id)
        self.observe(tab_id)
        if self._state != SessionState.ACTIVE:
            return EurostarSummary(present=False)
        return read_eurostar_summary(page, search=search)

    def fixture_control_label(self, tab_id: str, canonical: str) -> str | None:
        """Find the observed label at a trusted fixture selector."""
        page = self._require_agent_page(tab_id)
        if self._provider:
            return None
        selector = _FILL_CONTROLS.get(canonical) or _CLICK_CONTROLS.get(canonical)
        snapshot = self._snapshot
        if not selector or snapshot is None:
            return None
        role = (
            "spinbutton" if canonical == "Người lớn" else
            "checkbox" if canonical == "Chỉ chuyến thẳng" else
            "button" if canonical in _CLICK_CONTROLS else "textbox"
        )
        try:
            anchor = page.locator(selector)
            if anchor.count() != 1:
                return None
            matches = [
                target.label for target in snapshot.targets.values()
                if target.role == role and not target.disabled and not target.readonly
                and not (target.is_sensitive or target.is_payment or target.href or target.form_action)
                and resolve_target_locator(page, target).and_(anchor).count() == 1
            ]
        except Error:
            return None
        return matches[0] if len(matches) == 1 and matches[0] else None

    def bind_fixture_labels(self, tab_id: str, replacements: dict[str, str]) -> None:
        """Bind verified aliases to the same compiled fixture selectors."""
        self._require_agent_page(tab_id)
        if self._provider:
            raise RuntimeError("Fixture bindings cannot be used on provider pages")
        fill = _FILL_CONTROLS.copy()
        click = _CLICK_CONTROLS.copy()
        for canonical, alias in replacements.items():
            if self.fixture_control_label(tab_id, canonical) != alias:
                raise RuntimeError("The workflow label does not match the trusted control")
            if alias == canonical:
                continue
            if alias in fill or alias in click:
                raise RuntimeError("A label already belongs to a different control")
            group = fill if canonical in fill else click
            group[alias] = group.pop(canonical)
        self._fill_controls = fill
        self._click_controls = click
        self._policy = replace(
            self._policy, allowed_fill_labels=frozenset(fill), allowed_click_labels=frozenset(click)
        )
        self._snapshot = None

    def preview_action(self, action: BrowserAction) -> PermissionDecision:
        """Check policy without executing or consuming the observed snapshot."""
        page = self._page
        if self._state != SessionState.ACTIVE or page is None or page.is_closed():
            return PermissionDecision(False, CODE_CONTROLLER_NOT_ACTIVE, "Controller is not active")
        snapshot = self._snapshot
        decision = evaluate_action(
            action,
            policy=self._policy,
            controller_active=True,
            active_snapshot_id=snapshot.observation.snapshot_id if snapshot else None,
            current_url=page.url,
            targets=snapshot.targets if snapshot else None,
        )
        if not decision.allowed or action.kind == "navigate":
            return decision
        assert snapshot is not None
        target = snapshot.targets[action.element_id or ""]
        selectors = self._fill_controls if action.kind == "fill" else self._click_controls
        allowed_selector = selectors.get(target.label)
        if self._provider and (
            target.href or target.form_action
            or (not self._cdp_actions and sum(
                item.label == target.label and item.role == target.role and not item.disabled
                for item in snapshot.targets.values()
            ) != 1)
        ):
            return PermissionDecision(False, CODE_FIELD_NOT_ALLOWED, "Control is ambiguous or navigates")
        try:
            if allowed_selector and resolve_target_locator(page, target).and_(
                page.locator(allowed_selector)
            ).count() == 1:
                return decision
        except Error:
            pass
        return PermissionDecision(False, "CONTROL_UNAVAILABLE", "The approved control is unavailable")

    def search_is_confirmed(self, tab_id: str, adults: int) -> bool:
        """Verify the fixture's explicit submit acknowledgement."""
        page = self._require_agent_page(tab_id)
        try:
            status = page.locator("#search-status").text_content(timeout=1000)
        except Error:
            return False
        return status == f"Đã tra cho {adults} người lớn"

    def fixture_result_matches(self, tab_id: str, expected: dict[str, str]) -> bool:
        """Check that the replay fixture rendered results for the submitted goal."""
        page = self._require_agent_page(tab_id)
        try:
            rendered = page.locator("#search-status").evaluate(
                "(node) => ({origin:node.dataset.origin, destination:node.dataset.destination,"
                "departure:node.dataset.departure, adults:node.dataset.adults})",
                timeout=1000,
            )
            heading = page.locator("#results-title").text_content(timeout=1000)
        except Error:
            return False
        return rendered == expected and heading == (
            f"{expected['origin']} → {expected['destination']} · {expected['departure']}"
        )

    def act(self, action: BrowserAction) -> PermissionDecision:
        """Apply one browser action after checking the current tab and snapshot."""
        page = self._page
        if self._state != SessionState.ACTIVE or page is None or page.is_closed():
            return PermissionDecision(False, CODE_CONTROLLER_NOT_ACTIVE, "Controller is not active")
        snapshot = self._snapshot
        decision = self.preview_action(action)
        if not decision.allowed:
            return decision
        assert snapshot is not None
        self._snapshot = None
        if page.url != self._loaded_url:
            return PermissionDecision(False, CODE_STALE_SNAPSHOT, "The page changed after observation")
        if action.kind == "navigate":
            return self._navigate(action.url or "")

        target = snapshot.targets[action.element_id or ""]
        stale = PermissionDecision(False, CODE_STALE_SNAPSHOT, "The page changed after observation")
        try:
            if self._cdp_actions:
                page.bring_to_front()
            live = observe_page(page, tab_id=action.tab_id, snapshot_id=action.snapshot_id)
        except Error:
            return stale
        block = self._provider_block(live)
        if block:
            self.handoff_reason = block
            self.handoff(terminal=block in ("SESSION_PAUSED", "PAYMENT"))
            return PermissionDecision(False, block, "User control is required")
        if page.url != self._loaded_url or self._state != SessionState.ACTIVE:
            return stale
        if self._provider:
            matches = [
                candidate for candidate in live.targets.values()
                if candidate.label == target.label and candidate.role == target.role and not candidate.disabled
                and (not self._cdp_actions or candidate.locator_selector == target.locator_selector)
            ]
            if len(matches) != 1 or replace(matches[0], element_id=target.element_id) != target:
                return stale
        elif live != snapshot:
            return stale

        selectors = self._fill_controls if action.kind == "fill" else self._click_controls
        allowed_selector = selectors.get(target.label)
        if not allowed_selector:
            return PermissionDecision(False, CODE_FIELD_NOT_ALLOWED, "No approved control matches")
        try:
            anchor = page.locator(allowed_selector)
            if self._cdp_actions and anchor.count() != 1:
                return stale
            handle = resolve_target_locator(page, target).and_(anchor).element_handle(timeout=1000)
            try:
                if action.kind == "fill":
                    assert action.value is not None
                    handle.fill(action.value, timeout=1000)
                    if self._provider and handle.input_value(timeout=1000) != action.value:
                        return PermissionDecision(False, "VALUE_NOT_CONFIRMED", "The page did not retain the input")
                elif self._cdp_actions and allowed_selector == _EUROSTAR_SUBMIT + ":visible":
                    return self._submit_eurostar(page, handle)
                else:
                    handle.click(timeout=3000 if self._cdp_actions else 1000)
            finally:
                handle.dispose()
        except Error:
            return PermissionDecision(False, "CONTROL_UNAVAILABLE", "The approved control is unavailable")
        if self._state != SessionState.ACTIVE or page.url != self._loaded_url:
            if self._state == SessionState.ACTIVE:
                self.stop()
            return stale
        return decision

    def stop(self) -> None:
        """Disable further agent operations and keep the window open."""
        if self._state == SessionState.STOPPED:
            return
        self._require_state(SessionState.ACTIVE)
        self._snapshot = None
        self._state = SessionState.STOPPED

    def handoff(self, *, terminal: bool = False) -> None:
        """Give the open window to the user and revoke agent operations."""
        if self._state == SessionState.HANDED_OFF and self.tab_open:
            self._terminal_handoff = self._terminal_handoff or terminal
            return
        self._require_state(SessionState.ACTIVE, SessionState.STOPPED)
        if not self.tab_open:
            raise RuntimeError("No open tab to hand off")
        self._snapshot = None
        self._terminal_handoff = terminal
        self._state = SessionState.HANDED_OFF
        self._release_cdp_routes()
        if self._provider and self._context is not None:
            self._context.unroute("**/*", self._route_provider)

    def return_control(self, tab_id: str) -> None:
        """Called only by the UI after the user explicitly returns control."""
        self._require_state(SessionState.HANDED_OFF)
        if self._terminal_handoff or tab_id != self._tab_id or not self.tab_open:
            raise RuntimeError("The session cannot return to agent control")
        assert self._page is not None
        if self._page.url != self._loaded_url:
            raise RuntimeError("The handed-off tab changed")
        if self._provider and self._context is not None:
            if self._context.pages != [self._page]:
                raise RuntimeError("Close additional tabs before returning control")
            self._context.route("**/*", self._route_provider)
        self._snapshot = None
        self.handoff_reason = None
        if self._cdp_actions:
            self._arm_cdp_routes()
        self._state = SessionState.ACTIVE
        if self._provider:
            try:
                self.observe(tab_id)
            except RuntimeError:
                if self._state == SessionState.ACTIVE:
                    self.handoff()
                raise
            finally:
                self._snapshot = None
            if self._state == SessionState.HANDED_OFF:
                raise RuntimeError("The provider still requires user control")

    def capture_handoff_summary(self, message: str) -> bytes:
        """Capture a static notice in an isolated page, without accessing the tab."""
        self._require_state(SessionState.HANDED_OFF)
        assert self._context is not None and self._context.browser is not None
        context = self._context.browser.new_context(viewport={"width": 640, "height": 240})
        try:
            context.route("**/*", lambda route: route.abort())
            preview = context.new_page()
            preview.set_content(
                "<!doctype html><meta charset=utf-8>"
                "<main style='font:22px sans-serif;padding:24px'>"
                "<h1>Browser Agent đã dừng</h1><p>" + escape(message) + "</p></main>",
                timeout=1000,
            )
            return preview.screenshot(timeout=1500)
        except Error:
            raise RuntimeError("The handoff preview could not be captured") from None
        finally:
            context.close()

    def close(self) -> None:
        """Close the controlled window and release all browser resources."""
        if self._state == SessionState.CLOSED:
            return
        self._state = SessionState.CLOSED
        self._snapshot = None
        self._pending_document = None
        try:
            self._resources.close()
        finally:
            self._context = None
            self._page = None
            self._tab_id = None
            self._loaded_url = None

    def __enter__(self) -> "BrowserController":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _load_provider(self, url: str) -> PermissionDecision:
        assert self._context is not None and self._page is not None

        def fetch_one(address: str) -> RedirectHopResponse:
            response = self._context.request.get(address, max_redirects=0, timeout=8000)
            try:
                content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                body = response.body() if content_type == "text/html" else b""
                return RedirectHopResponse(response.status, response.headers, body)
            finally:
                response.dispose()

        failed = PermissionDecision(False, "PROVIDER_LOAD_FAILED", "The provider page could not be loaded")
        try:
            result = preflight_navigate_with_policy(url, policy=self._policy, fetch_single_hop=fetch_one)
            if not result.decision.allowed:
                return result.decision
            response = result.final_response
            assert response is not None
            # Fulfill only the checked final document. Playwright routing sees
            # the first request of an HTTP redirect chain, so forwarding a
            # browser redirect here would skip our policy on later hops.
            if response.body:
                self._provider_document = (result.final_url, response)
                self._page.goto(result.final_url, wait_until="domcontentloaded", timeout=15000)
            if not 200 <= response.status < 300:
                return PermissionDecision(False, f"HTTP_{response.status}", "Provider returned an HTTP error")
            if not response.body or self._provider_document or self._page.url != result.final_url:
                return failed
            self._loaded_url = result.final_url
            return result.decision
        except Error:
            return failed
        finally:
            self._provider_document = None

    def _route_provider(self, route: Route) -> None:
        request = route.request
        # Styles, scripts and provider API calls are subresources. Document
        # navigations (including frames and popups) need explicit approval.
        if not request.is_navigation_request() and request.resource_type != "document":
            route.continue_()
            return
        try:
            main_navigation = self._page is not None and request.frame == self._page.main_frame
        except Error:
            main_navigation = False
        pending = self._provider_document
        if main_navigation and pending and request.url == pending[0] and request.method == "GET":
            self._provider_document = None
            response = pending[1]
            route.fulfill(
                status=response.status,
                headers={key: value for key, value in response.headers.items()
                         if key.lower() not in _RESPONSE_HEADERS_TO_DROP},
                body=response.body,
            )
            return
        if main_navigation and self._state == SessionState.ACTIVE:
            self.stop()
        route.abort()

    def _navigate(self, url: str) -> PermissionDecision:
        assert self._context is not None and self._page is not None

        def fetch_one(url: str) -> RedirectHopResponse:
            response = self._context.request.get(url, max_redirects=0, max_retries=0, timeout=5000)
            try:
                return RedirectHopResponse(
                    response.status, response.headers, response.body() if response.ok else b""
                )
            finally:
                response.dispose()

        failed = PermissionDecision(False, "FIXTURE_LOAD_FAILED", "The fixture document could not be loaded")
        try:
            result = preflight_navigate_with_policy(url, policy=self._policy, fetch_single_hop=fetch_one)
            if not result.decision.allowed:
                return result.decision
            response = result.final_response
            if (
                response is None
                or response.status != 200
                or response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "text/html"
            ):
                return failed
            self._loaded_url = None
            self._pending_document = (result.final_url, response.body)
            # Render the validated final response at its real URL. Only this
            # one request can be fulfilled, and Chromium follows no HTTP hops.
            rendered = self._page.goto(result.final_url, wait_until="domcontentloaded", timeout=10000)
            if (
                rendered is None or not rendered.ok or self._page.url != result.final_url
                or self._state not in (SessionState.NEW, SessionState.ACTIVE)
            ):
                return failed
            self._loaded_url = result.final_url
            return result.decision
        except Error:
            return failed
        finally:
            self._pending_document = None

    def _serve_document(self, route: Route) -> None:
        request = route.request
        pending = self._pending_document
        primary_navigation = False
        if self._page is not None and request.is_navigation_request():
            try:
                primary_navigation = request.frame == self._page.main_frame
            except Error:
                pass  # A new popup may not yet have a frame.
        if (
            pending is None
            or request.url != pending[0]
            or request.method != "GET"
            or not primary_navigation
        ):
            if primary_navigation and self._state == SessionState.ACTIVE:
                self.stop()
            route.abort()
            return
        self._pending_document = None
        route.fulfill(
            status=200,
            body=pending[1],
            headers={
                "content-type": "text/html; charset=utf-8",
                "content-security-policy": _FIXTURE_CSP,
                "x-content-type-options": "nosniff",
            },
        )

    def _on_navigation(self, frame: Frame) -> None:
        if self._page is not None and frame == self._page.main_frame:
            self._snapshot = None
            if (self._accor_goal and self._accor_submitted
                and accor_controls.matches_search(frame.url, self._accor_goal, loaded=True)):
                self._loaded_url = frame.url
            elif self._blablacar_goal is not None:
                if self._blablacar_submitted and blablacar_controls.matches_search_url(frame.url, self._blablacar_goal):
                    self._loaded_url = frame.url
                elif self._blablacar_trip_target is not None and frame.url == self._blablacar_trip_target:
                    self._loaded_url = frame.url

    def _require_agent_page(self, tab_id: str) -> Page:
        self._require_state(SessionState.ACTIVE)
        page = self._page
        if (
            tab_id != self._tab_id or page is None or page.is_closed()
            or page.url != self._loaded_url or not check_url_allowed(page.url, self._policy).allowed
        ):
            raise RuntimeError("The requested agent tab is unavailable")
        return page

    def _require_state(self, *allowed: SessionState) -> None:
        if self._state not in allowed:
            raise RuntimeError(f"Operation unavailable in browser state {self._state.value}")

    @staticmethod
    def _validate_fixture_url(url: str) -> tuple[int, str]:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            not port
            or not _FIXTURE_PATH.fullmatch(parsed.path)
            or url != f"http://127.0.0.1:{port}{parsed.path}"
        ):
            raise ValueError("Expected an explicit HTTP fixture URL on 127.0.0.1")
        return port, parsed.path
