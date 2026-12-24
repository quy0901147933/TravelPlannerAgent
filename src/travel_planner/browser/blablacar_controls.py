"""BlaBlaCar Bus French public search form controls and URL verification."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from unicodedata import normalize
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Locator, Page

ENTRY_URL = "https://www.blablacar.fr/bus/routes/bruxelles-1/paris-2"
SEARCH_ORIGIN = "https://www.blablacar.fr"
APPROVED_CITIES = ("Bruxelles", "Paris", "Lyon", "Strasbourg")
FORM = 'form[data-testid="ab-search-form-desktop"]'

_FRENCH_MONTHS = {
    1: "janvier", 2: "février", 3: "mars", 4: "avril", 5: "mai", 6: "juin",
    7: "juillet", 8: "août", 9: "septembre", 10: "octobre", 11: "novembre", 12: "décembre",
}
_FRENCH_MONTH_ABBR = {
    1: ("janv", "janvier"), 2: ("févr", "fevr", "février", "fevrier"),
    3: ("mars",), 4: ("avr", "avril"), 5: ("mai",), 6: ("juin",),
    7: ("juil", "juillet"), 8: ("août", "aout"),
    9: ("sept", "septembre"), 10: ("oct", "octobre"),
    11: ("nov", "novembre"), 12: ("déc", "dec", "décembre", "decembre"),
}
_COOKIE_REJECT_RE = re.compile(
    r"^\s*(?:Continue without accepting|Continuer sans accepter|Tout refuser|"
    r"Refuser tout|Reject all(?: cookies)?|Disagree)\s*→?\s*$",
    re.IGNORECASE,
)
_PASSENGERS_RE = re.compile(r"([1-9])\s+(?:adulte|adultes|passager|passagers|adult|adults)\b", re.IGNORECASE)
_BENIGN_SEARCH_PARAMS = frozenset({
    "fn", "tn", "fc", "tc", "db", "de", "seats", "search_origin",
    "transport_type", "from_place_id", "to_place_id", "search_uuid",
    "search_flow_uuid", "from_country", "to_country",
})
_TRIP_KEEP_PARAMS = (
    "source", "id", "pro_partner_id", "requested_seats", "search_origin",
)
_PASSENGER_PARAM_RE = re.compile(r"^p([0-8])\[(ac|tc)\]$")


def _norm(text: str) -> str:
    return " ".join(normalize("NFC", text).casefold().split())


@dataclass(frozen=True)
class BlaBlaCarSearchRequest:
    origin: str
    destination: str
    departure: date
    adults: int = 2

    def __post_init__(self) -> None:
        if self.origin not in APPROVED_CITIES or self.destination not in APPROVED_CITIES:
            raise ValueError("Unsupported BlaBlaCar city")
        if self.origin == self.destination:
            raise ValueError("Origin and destination must differ")
        if type(self.departure) is not date:
            raise ValueError("departure must be a date")
        if type(self.adults) is not int or not 1 <= self.adults <= 9:
            raise ValueError("adults must be an integer between 1 and 9")


def control(page: Page, step: str) -> Locator:
    form = page.locator(FORM)
    if step == "cookies":
        return page.locator(
            "#didomi-host button:visible, [id*='didomi' i] button:visible, "
            "[role='dialog']:visible button:visible"
        ).filter(has_text=_COOKIE_REJECT_RE)
    if step == "partner_accommodation":
        return page.locator('input[name="accomodation"]')
    if step == "origin":
        return form.locator('input[data-testid="e2e-search-departure"]:visible')
    if step == "destination":
        return form.locator('input[data-testid="e2e-search-arrival"]:visible')
    if step == "departure_date":
        return form.locator('button[data-testid="e2e-search-date"]:visible')
    if step == "passengers":
        return form.locator('button[data-testid="e2e-search-seats"]:visible')
    if step == "submit":
        return form.locator('button[data-testid="e2e-search"][type="submit"]:visible')
    raise ValueError(f"Unknown BlaBlaCar form control: {step}")


def cookies_button(page: Page) -> Locator:
    return control(page, "cookies")


def accommodation_checkbox(page: Page) -> Locator:
    return page.locator('input[name="accomodation"]')


def accommodation_checked(page: Page) -> bool:
    cb = accommodation_checkbox(page)
    if cb.count() != 1:
        return False
    try:
        return cb.is_checked(timeout=500)
    except Exception:
        return False


def uncheck_accommodation(page: Page, *, timeout_ms: float = 2000) -> bool:
    cb = accommodation_checkbox(page)
    if cb.count() != 1:
        return True
    if not cb.is_checked(timeout=500):
        return True
    cb_id = cb.get_attribute("id")
    if cb_id:
        lbl = page.locator(f'label[for="{cb_id}"]')
        if lbl.count() == 1 and lbl.is_visible():
            lbl.click(timeout=timeout_ms)
            return not cb.is_checked(timeout=500)
    cb.click(timeout=timeout_ms, force=True)
    return not cb.is_checked(timeout=500)


def read_form_state(page: Page) -> dict[str, str | bool] | None:
    form = page.locator(FORM)
    if form.count() != 1:
        return None
    try:
        return page.evaluate(
            """(formSel) => {
                const form = document.querySelector(formSel);
                if (!form) return null;
                const dep = form.querySelector('input[data-testid="e2e-search-departure"]');
                const arr = form.querySelector('input[data-testid="e2e-search-arrival"]');
                const dt = form.querySelector('button[data-testid="e2e-search-date"]');
                const seats = form.querySelector('button[data-testid="e2e-search-seats"]');
                const acc = document.querySelector('input[name="accomodation"]');
                return {
                    origin: dep ? dep.value || "" : "",
                    destination: arr ? arr.value || "" : "",
                    date_text: dt ? (dt.innerText || "").replace(/\\s+/g, " ").trim() : "",
                    date_aria: dt ? dt.getAttribute("aria-label") || "" : "",
                    date_controls: dt ? dt.getAttribute("aria-controls") || "" : "",
                    seats_text: seats ? (seats.innerText || "").replace(/\\s+/g, " ").trim() : "",
                    seats_controls: seats ? seats.getAttribute("aria-controls") || "" : "",
                    accommodation_checked: Boolean(acc && acc.checked),
                };
            }""",
            FORM,
        )
    except Exception:
        return None


def city_matches(raw_value: str, city: str) -> bool:
    norm_raw = _norm(raw_value)
    norm_city = _norm(city)
    if not norm_raw or not norm_city:
        return False
    return norm_raw == norm_city or norm_raw.startswith(norm_city + ",") or norm_raw.startswith(norm_city + " ")


def date_matches(state: dict[str, str | bool], day: date) -> bool:
    combined = _norm(f"{state.get('date_text', '')} {state.get('date_aria', '')}")
    if not combined:
        return False
    day_num = re.search(rf"(?<!\d)0?{day.day}(?!\d)", combined)
    if day_num is None:
        return False
    month_tokens = _FRENCH_MONTH_ABBR[day.month]
    if not any(re.search(rf"(?<!\w){re.escape(tok)}\.?(?!\w)", combined) for tok in month_tokens):
        return False
    if day.year != date.today().year and str(day.year) in combined:
        return True
    # BlaBlaCar's departure button often displays e.g. "Jeu. 7 janv." without year.
    return str(day.year) in combined or not re.search(r"\b20\d{2}\b", combined)


def party_matches(state: dict[str, str | bool], adults: int) -> bool:
    seats_text = str(state.get("seats_text", ""))
    match = _PASSENGERS_RE.search(seats_text)
    return match is not None and int(match.group(1)) == adults


def parse_party_count(state: dict[str, str | bool]) -> int | None:
    seats_text = str(state.get("seats_text", ""))
    match = _PASSENGERS_RE.search(seats_text)
    return int(match.group(1)) if match else None


def calendar_container(page: Page) -> Locator | None:
    date_btn = control(page, "departure_date")
    if date_btn.count() != 1:
        return None
    cid = date_btn.get_attribute("aria-controls")
    if cid:
        loc = page.locator(f"#{cid}:visible")
        if loc.count() == 1:
            return loc
    fallback = page.locator('[data-testid="e2e-root-datepicker"]:visible')
    return fallback if fallback.count() == 1 else None


def calendar_action(page: Page, day: date) -> Locator | None:
    """Return the next-month button or exact target day button inside the open datepicker."""
    cal = calendar_container(page)
    if cal is None:
        return None
    marker_id = f"e2e-calendar-{day.month:02d}-{day.year}"
    marker = cal.locator(f'[data-testid="{marker_id}"]')
    if marker.count() == 1:
        target_day = cal.locator(
            f'xpath=.//*[@data-testid="{marker_id}"]'
            f'/ancestor::div[./table[@role="grid"]][1]'
            f'//button[(@data-testid="e2e-rdp-day" or @data-testid="e2e-rdp-today") '
            f'and normalize-space(.)="{day.day}"]'
        )
        if target_day.count() == 1:
            return target_day
        english_month = day.strftime("%B %Y")
        table = cal.locator(f'table[role="grid"][aria-label="{english_month}"]')
        if table.count() == 1:
            btn = table.locator('button[data-testid="e2e-rdp-day"], button[data-testid="e2e-rdp-today"]').filter(
                has_text=re.compile(rf"^\s*{day.day}\s*$")
            )
            if btn.count() == 1:
                return btn
        month_grid = cal.locator("table[role='grid']").filter(
            has=page.locator('button[data-testid="e2e-rdp-day"]')
        )
        if month_grid.count() == 1:
            btn = month_grid.locator(
                'button[data-testid="e2e-rdp-day"], button[data-testid="e2e-rdp-today"]'
            ).filter(has_text=re.compile(rf"^\s*{day.day}\s*$"))
            if btn.count() == 1:
                return btn
        return None

    # Find currently shown month/year from e2e-calendar-{m}-{y} markers.
    shown_months = cal.evaluate(
        """el => Array.from(el.querySelectorAll('[data-testid^="e2e-calendar-"]')).map(n => n.getAttribute('data-testid'))"""
    )
    parsed = []
    for tid in shown_months:
        m = re.fullmatch(r"e2e-calendar-(\d{1,2})-(20\d{2})", tid or "")
        if m:
            parsed.append((int(m.group(2)), int(m.group(1))))
    if not parsed:
        return None
    target = (day.year, day.month)
    if target > max(parsed):
        nxt = cal.locator('button[data-testid="e2e-next-month"]:visible')
        return nxt if nxt.count() == 1 else None
    if target < min(parsed):
        prv = cal.locator(
            'button[data-testid="e2e-prev-month"]:visible, button[data-testid="e2e-previous-month"]:visible'
        )
        return prv if prv.count() == 1 else None
    return None


def matches_search_url(url: str, goal: BlaBlaCarSearchRequest) -> bool:
    """Validate a BlaBlaCar /search URL against the requested single-leg goal."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if (
        parts.scheme != "https"
        or parts.netloc != "www.blablacar.fr"
        or parts.path != "/search"
        or parts.fragment
    ):
        return False
    query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=60)
    for key, values in query.items():
        if key in _BENIGN_SEARCH_PARAMS:
            if len(values) != 1:
                return False
            continue
        match = _PASSENGER_PARAM_RE.fullmatch(key)
        if match is None or len(values) != 1:
            return False
    if query.get("db") != [goal.departure.isoformat()]:
        return False
    if query.get("seats") != [str(goal.adults)]:
        return False
    if query.get("transport_type") != ["BUS"]:
        return False
    fn = query.get("fn", [""])[0]
    tn = query.get("tn", [""])[0]
    if not city_matches(fn, goal.origin) or not city_matches(tn, goal.destination):
        return False
    for index in range(goal.adults):
        if query.get(f"p{index}[ac]") != ["adult"]:
            return False
    return True


def matches_trip_url(
    url: str,
    *,
    trip_id: str,
    departure: date,
    adults: int,
) -> bool:
    """Validate a BlaBlaCar /trip URL for one OUIBUS leg."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if (
        parts.scheme != "https"
        or parts.netloc != "www.blablacar.fr"
        or parts.path != "/trip"
        or parts.fragment
    ):
        return False
    query = parse_qs(parts.query, keep_blank_values=True, max_num_fields=40)
    if query.get("pro_partner_id") != ["OUIBUS"]:
        return False
    if query.get("requested_seats") != [str(adults)]:
        return False
    raw_ids = query.get("id", [])
    if len(raw_ids) != 1:
        return False
    key = raw_ids[0].split("|")
    if len(key) != 5 or key[0] != trip_id or key[2] != departure.isoformat():
        return False
    return True


def sanitize_trip_url(url: str) -> str:
    """Return a public /trip URL stripped of session/flow UUID tracking params."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc != "www.blablacar.fr" or parts.path != "/trip":
        raise ValueError("Not a valid BlaBlaCar /trip URL")
    query = parse_qs(parts.query, keep_blank_values=False, max_num_fields=40)
    kept: list[tuple[str, str]] = []
    for key in _TRIP_KEEP_PARAMS:
        vals = query.get(key)
        if vals and len(vals) == 1:
            kept.append((key, vals[0]))
    for key in sorted(query):
        if _PASSENGER_PARAM_RE.fullmatch(key) and len(query[key]) == 1:
            kept.append((key, query[key][0]))
    return f"{SEARCH_ORIGIN}/trip?{urlencode(kept)}"
