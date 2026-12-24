"""Accor's English property search form controls."""

from calendar import month_name
from datetime import date
import re
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Locator, Page

from .accor import AccorSearchRequest, parse_accor_booking_url


FORM = "#booking-form"
CALENDAR = "#ui-datepicker-div:visible"
CONTROLS = {
    "cookies": '#onetrust-banner-sdk button:visible',
    "check_in": f"{FORM} #booking-date-in:visible",
    "check_out": f"{FORM} #booking-date-out:visible",
    "party": f"{FORM} button#compo-summary[type=button]:visible",
    "submit": f"{FORM} button#trigger-search[type=submit]:visible",
}


def matches_search(url: str, goal: AccorSearchRequest, *, loaded: bool = False) -> bool:
    try:
        actual = parse_accor_booking_url(url)
        query = parse_qs(urlsplit(url).query, keep_blank_values=True, max_num_fields=12)
        expected = parse_qs(urlsplit(goal.booking_url).query, keep_blank_values=True)
    except ValueError:
        return False
    for key in ("token", "basketId") if loaded else ("token",):
        value = query.pop(key, None)
        if value is not None and (len(value) != 1 or not re.fullmatch(r"[A-Za-z0-9._~+=/-]{1,2048}", value[0])):
            return False
    return actual == goal and query == expected


def control(page: Page, step: str) -> Locator:
    loc = page.locator(CONTROLS[step])
    if step == "cookies":
        return loc.filter(has_text=re.compile(r"^\s*Continue without Accepting\s*→?\s*$", re.I))
    return loc


def values(page: Page) -> dict[str, str] | None:
    form = page.locator(FORM)
    if form.count() != 1:
        return None
    return form.evaluate("""form => {
        const names = ['search.dateIn', 'search.dateOut', 'search.roomNumber',
                       'search.roomCriteria[0].adultNumber', 'search.roomCriteria[0].childrenNumber'];
        const data = new FormData(form);
        return Object.fromEntries(names.map(name => {
            const values = data.getAll(name);
            return [name, values.length === 1 ? values[0] : null];
        }));
    }""")


def date_matches(state: dict, step: str, day: date) -> bool:
    key = "search.dateIn" if step == "check_in" else "search.dateOut"
    return state.get(key) == day.strftime("%d/%m/%Y")


def party_matches(state: dict, goal: AccorSearchRequest) -> bool:
    return (
        state.get("search.roomNumber") == str(goal.rooms)
        and state.get("search.roomCriteria[0].adultNumber") == str(goal.adults)
        and state.get("search.roomCriteria[0].childrenNumber") == "0"
    )


def calendar_action(page: Page, day: date) -> Locator | None:
    calendar = page.locator(CALENDAR)
    heading = calendar.locator(".ui-datepicker-title")
    if heading.count() != 1:
        return None
    month, _, year = " ".join(heading.inner_text(timeout=750).split()).partition(" ")
    months = list(month_name)
    if month not in months or not year.strip().isdigit():
        return None
    shown = (int(year), months.index(month))
    target = (day.year, day.month)
    if shown != target:
        direction = "next" if shown < target else "prev"
        return calendar.locator(f"a[data-handler={direction}]:not(.ui-state-disabled):visible")
    return calendar.locator(
        f'td[data-handler=selectDay][data-year="{day.year}"][data-month="{day.month - 1}"] > a:visible'
    ).filter(has_text=re.compile(rf"^\s*{day.day}\s*$"))


def summary_matches(page: Page, goal: AccorSearchRequest) -> bool:
    summary = page.locator(".basket-summary:visible")
    if summary.count() != 1:
        return False
    lines = {" ".join(line.split()).casefold() for line in summary.inner_text(timeout=750).splitlines()}
    in_label = goal.check_in.strftime("%B %d, %Y").casefold()
    out_label = goal.check_out.strftime("%B %d, %Y").casefold()
    occupancy = f"{goal.adults} {'person' if goal.adults == 1 else 'people'} - 1 room"
    nights = f"{goal.nights} {'night' if goal.nights == 1 else 'nights'}"
    return {in_label, out_label, occupancy, nights} <= lines
