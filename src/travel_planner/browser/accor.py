"""Pure Accor search and replay URL adapter (B15).

Reuses the public all.accor.com URL format verified in B01 (SPEC.md).
Building or replaying a URL never proves live DOM state, room availability,
or final taxes/fees — callers must still observe and validate the live page.
"""

from dataclasses import dataclass
from datetime import date, timedelta
import re
from typing import Literal
from urllib.parse import parse_qs, parse_qsl, unquote, urlencode, urlsplit

from .policy import BrowserPolicy, OriginRule, check_url_allowed

ACCOR_PROVIDER: Literal["accor"] = "accor"
ACCOR_HOST = "all.accor.com"

ACCOR_ORIGIN_RULE = OriginRule(
    scheme="https",
    host=ACCOR_HOST,
    allow_subdomains=False,
    port=None,
    allowed_path_prefixes=("/hotel/", "/booking/"),
)
_ACCOR_POLICY = BrowserPolicy(allowed_origins=(ACCOR_ORIGIN_RULE,))

_PROPERTY_PATH_RE = re.compile(
    r"^/hotel/(?P<hotel_id>(?=[A-Za-z0-9]{4}/)(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{4})/index\.(?P<locale>[a-z]{2})\.shtml$"
)
_BOOKING_PATH_RE = re.compile(
    r"^/booking/(?P<locale>[a-z]{2})/accor/hotel/(?P<hotel_id>(?=[A-Za-z0-9]{4}$)(?=[A-Za-z0-9]*\d)[A-Za-z0-9]{4})$"
)
_LOCALE_RE = re.compile(r"^[a-z]{2}$")
_REDIRECT_QUERY_KEYS = frozenset(
    {
        "redirect",
        "redirect_uri",
        "redirect_url",
        "return",
        "return_url",
        "returnurl",
        "next",
        "goto",
        "continue",
        "dest",
        "destination",
        "target",
        "callback",
        "url",
        "out",
    }
)
_EXTERNAL_URL_MARKERS = ("http://", "https://", "//", "javascript:", "data:", "file:")


@dataclass(frozen=True)
class AccorHotelRef:
    provider: Literal["accor"]
    hotel_id: str
    locale: str
    property_url: str


@dataclass(frozen=True)
class AccorSearchRequest:
    provider: Literal["accor"]
    hotel_id: str
    locale: str
    check_in: date
    check_out: date
    nights: int
    adults: int
    rooms: int
    property_url: str
    booking_url: str
    dom_state_verified: Literal[False] = False

    def with_dates(self, *, check_in: date, check_out: date) -> "AccorSearchRequest":
        """Build a replayed search request for new dates, keeping hotel and party."""
        return build_accor_search(
            self.property_url,
            check_in=check_in,
            check_out=check_out,
            adults=self.adults,
            rooms=self.rooms,
            locale=self.locale,
        )


def _validate_and_split_accor_url(url: str) -> tuple[str, str, str, str]:
    if not isinstance(url, str) or "#" in url or not check_url_allowed(url, _ACCOR_POLICY).allowed:
        raise ValueError("URL must be an allowlisted Accor address without a fragment")
    parsed = urlsplit(url)
    raw_path = parsed.path
    prop_match = _PROPERTY_PATH_RE.fullmatch(raw_path)
    book_match = _BOOKING_PATH_RE.fullmatch(raw_path)
    if prop_match is not None:
        kind = "property"
        hotel_id = prop_match.group("hotel_id").upper()
        locale = prop_match.group("locale").lower()
    elif book_match is not None:
        kind = "booking"
        hotel_id = book_match.group("hotel_id").upper()
        locale = book_match.group("locale").lower()
    else:
        raise ValueError("Accor URL path is not a supported SPEC hotel or booking path")

    for raw_key, raw_value in parse_qsl(parsed.query, keep_blank_values=True):
        key_folded = raw_key.strip().casefold()
        if key_folded in _REDIRECT_QUERY_KEYS:
            raise ValueError("Redirect parameters are not permitted in Accor URLs")
        for candidate in (raw_value, unquote(raw_value)):
            lowered = candidate.strip().lower()
            if any(marker in lowered for marker in _EXTERNAL_URL_MARKERS):
                raise ValueError("External URL values are not permitted in Accor query parameters")

    return kind, hotel_id, locale, parsed.query


def extract_accor_hotel(url: str) -> AccorHotelRef:
    """Validate an all.accor.com hotel or booking URL and extract canonical hotel identity."""
    _kind, hotel_id, locale, _query = _validate_and_split_accor_url(url)
    return AccorHotelRef(
        provider=ACCOR_PROVIDER,
        hotel_id=hotel_id,
        locale=locale,
        property_url=f"https://{ACCOR_HOST}/hotel/{hotel_id}/index.{locale}.shtml",
    )


def _validate_stay_inputs(
    *,
    check_in: date,
    check_out: date,
    adults: int,
    rooms: int,
) -> int:
    if type(check_in) is not date or type(check_out) is not date:
        raise ValueError("check_in and check_out must be datetime.date values")
    nights = (check_out - check_in).days
    if nights < 1:
        raise ValueError("Check-out must follow check-in")
    if type(adults) is not int or type(rooms) is not int:
        raise ValueError("adults and rooms must be integers")
    if rooms != 1:
        raise ValueError(
            "Only single-room Accor searches (rooms=1) are verified in B01; "
            "multi-room compositions require a verified live sample"
        )
    if adults < 1:
        raise ValueError("At least one adult is required")
    return nights


def build_accor_search(
    url: str,
    *,
    check_in: date,
    check_out: date,
    adults: int = 2,
    rooms: int = 1,
    locale: str | None = None,
) -> AccorSearchRequest:
    """Build a public, token-free Accor B01 booking URL from a validated Accor URL."""
    ref = extract_accor_hotel(url)
    if locale is None:
        target_locale = ref.locale
    else:
        if not isinstance(locale, str) or not _LOCALE_RE.fullmatch(locale):
            raise ValueError("locale must be a two-letter lowercase language code")
        target_locale = locale

    nights = _validate_stay_inputs(
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        rooms=rooms,
    )
    params = (
        ("dateIn", check_in.isoformat()),
        ("nights", str(nights)),
        ("compositions", str(adults)),
        ("stayplus", "false"),
        ("snu", "false"),
        ("accessibleRooms", "false"),
        ("hideWDR", "false"),
        ("productCode", "null"),
        ("hideHotelDetails", "true"),
    )
    booking_url = (
        f"https://{ACCOR_HOST}/booking/{target_locale}/accor/hotel/{ref.hotel_id}"
        f"?{urlencode(params)}"
    )
    property_url = f"https://{ACCOR_HOST}/hotel/{ref.hotel_id}/index.{target_locale}.shtml"
    return AccorSearchRequest(
        provider=ACCOR_PROVIDER,
        hotel_id=ref.hotel_id,
        locale=target_locale,
        check_in=check_in,
        check_out=check_out,
        nights=nights,
        adults=adults,
        rooms=rooms,
        property_url=property_url,
        booking_url=booking_url,
        dom_state_verified=False,
    )


def _single_query_value(query: dict[str, list[str]], key: str) -> str:
    values = query.get(key)
    if not values or len(values) != 1 or not values[0].strip():
        raise ValueError(f"Accor booking URL requires a single '{key}' parameter")
    return values[0].strip()


def parse_accor_booking_url(booking_url: str) -> AccorSearchRequest:
    """Parse an Accor booking URL into a normalized, token-free AccorSearchRequest."""
    kind, hotel_id, locale, raw_query = _validate_and_split_accor_url(booking_url)
    if kind != "booking":
        raise ValueError("URL must be an Accor booking path with stay parameters")

    query = parse_qs(raw_query, keep_blank_values=True)
    raw_date = _single_query_value(query, "dateIn")
    raw_nights = _single_query_value(query, "nights")
    raw_compositions = _single_query_value(query, "compositions")

    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw_date):
        raise ValueError("dateIn must be formatted as YYYY-MM-DD")
    try:
        check_in = date.fromisoformat(raw_date)
    except ValueError:
        raise ValueError("dateIn is not a valid calendar date") from None

    if not re.fullmatch(r"[0-9]+", raw_nights):
        raise ValueError("nights must be a positive integer")
    if not re.fullmatch(r"[0-9]+", raw_compositions):
        raise ValueError("Only single-room integer compositions are supported")
    try:
        check_out = check_in + timedelta(days=int(raw_nights))
    except OverflowError:
        raise ValueError("Check-out is outside the calendar range") from None
    adults = int(raw_compositions)
    property_url = f"https://{ACCOR_HOST}/hotel/{hotel_id}/index.{locale}.shtml"
    return build_accor_search(
        property_url,
        check_in=check_in,
        check_out=check_out,
        adults=adults,
        rooms=1,
        locale=locale,
    )


def replay_accor_search(
    source: AccorSearchRequest | str,
    *,
    check_in: date,
    check_out: date,
) -> AccorSearchRequest:
    """Replay an Accor stay with new dates while preserving hotel ID, guests, and rooms."""
    if isinstance(source, AccorSearchRequest):
        return source.with_dates(check_in=check_in, check_out=check_out)
    if isinstance(source, str):
        parsed = parse_accor_booking_url(source)
        return parsed.with_dates(check_in=check_in, check_out=check_out)
    raise TypeError("source must be an AccorSearchRequest or an Accor booking URL string")
