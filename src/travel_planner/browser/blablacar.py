"""Read-only parsing for the first BlaBlaCar Bus search result page."""

from dataclasses import dataclass
from datetime import date, time
from decimal import Decimal
import re
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import Error, Page

from .blablacar_controls import (
    BlaBlaCarSearchRequest,
    city_matches,
    matches_search_url,
)
from .policy import resolve_redirect_target

_ORIGIN = "https://www.blablacar.fr"
_EURO_PRICE = re.compile(r"(\d{1,4})\s*,\s*(\d{2})\s*€")
_EURO_PRICE_ANY = re.compile(r"(?<!\d)(\d{1,4})\s*[,.]\s*(\d{2})\s*€")
_NO_TRIPS = re.compile(r"aucun (?:bus|trajet) (?:disponible|trouvé)", re.IGNORECASE)
_TRANSFER_RE = re.compile(r"\b(?:correspondance|changement|escale|1\s+arr[eê]t\s+avec\s+changement)\b", re.IGNORECASE)
_TIME_RE = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")
_PASSENGERS_COUNT_RE = re.compile(r"\b([1-9])\s+passagers?\b", re.IGNORECASE)
_FEES_INCLUDED_RE = re.compile(
    r"(?:frais (?:de service |de r[eé]servation )?(?:inclus|compris)|aucun frais|sans frais de r[eé]servation|taxes et frais inclus)",
    re.IGNORECASE,
)
_CONDITIONAL_FEE_RE = re.compile(
    r"(?:annulations?|e[eé]changeables?|remboursables?|des frais peuvent s['’]appliquer|bon d['’]achat)",
    re.IGNORECASE,
)
_BOOKING_CTA_RE = re.compile(r"^\s*(?:r[eé]server|continuer|payer|aller au paiement|book|reserve)\s*$", re.IGNORECASE)

# Look for a price in the smallest container that owns one trip link. This
# keeps the price connected to its own trip, independent of list ordering.
_READ_BUS_PANEL = """() => {
  const panel = document.getElementById("content-BUS");
  if (!panel || !panel.getClientRects().length) return null;
  const cards = [];
  for (const link of panel.querySelectorAll('a[href*="/trip?"]')) {
    if (!link.getClientRects().length) continue;
    let card = link;
    while ((card = card.parentElement) && card !== panel) {
      if (card.querySelectorAll('a[href*="/trip?"]').length !== 1) break;
      const price = card.querySelector('[id^="pricing-"]');
      const text = card.innerText;
      const soldOut = /^(?:complet|épuisé)$/im.test(text);
      if (price || soldOut) {
        cards.push({
          href: link.getAttribute("href"),
          label: link.getAttribute("aria-label") || link.innerText,
          price: price?.innerText || "",
          sold_out: soldOut,
        });
        break;
      }
    }
  }
  return { cards, link_count: panel.querySelectorAll('a[href*="/trip?"]').length,
           text: panel.innerText, busy: Boolean(panel.querySelector('[role=progressbar]')) };
}"""


@dataclass(frozen=True)
class BlaBlaCarOffer:
    trip_id: str
    departure: date
    label: str
    party_price_cents: int | None
    availability: Literal["listed", "sold_out", "unverified"]


@dataclass(frozen=True)
class BlaBlaCarResults:
    status: Literal["results", "no_trips", "sold_out", "read_error"]
    offers: tuple[BlaBlaCarOffer, ...] = ()


def read_blabla_bus_results(
    page: Page, *, origin: str, destination: str, departure: date, adults: int,
) -> BlaBlaCarResults:
    """Read an already open public search page. This adapter makes no requests."""
    invalid = BlaBlaCarResults("read_error")
    try:
        parts = urlsplit(page.url)
        query = parse_qs(parts.query)
        if (
            parts.scheme != "https" or parts.netloc != "www.blablacar.fr" or parts.path != "/search"
            or any(query.get(key) != [value] for key, value in {
                "fn": origin, "tn": destination, "db": departure.isoformat(),
                "seats": str(adults), "transport_type": "BUS",
            }.items())
            or not 1 <= adults <= 9
            or any(query.get(f"p{index}[ac]") != ["adult"] for index in range(adults))
        ):
            return invalid
        extracted = page.evaluate(_READ_BUS_PANEL)
    except (Error, ValueError):
        return invalid
    if not extracted or extracted["busy"]:
        return invalid
    return classify_bla_bus_panel(
        extracted["cards"], panel_text=extracted["text"], link_count=extracted["link_count"],
        origin=origin, destination=destination, departure=departure, adults=adults,
    )


def classify_bla_bus_panel(
    cards: list[dict], *, panel_text: str, link_count: int,
    origin: str, destination: str, departure: date, adults: int,
) -> BlaBlaCarResults:
    """Keep legitimate offers distinct from explicit empty/sold-out states."""
    offers: dict[str, BlaBlaCarOffer] = {}
    detail_seen = False
    for card in cards:
        href = resolve_redirect_target(_ORIGIN, card.get("href"))
        if not href:
            continue
        parts = urlsplit(href)
        query = parse_qs(parts.query)
        if (
            parts.scheme != "https" or parts.netloc != "www.blablacar.fr" or parts.path != "/trip"
            or query.get("pro_partner_id") != ["OUIBUS"]
            or query.get("requested_seats") != [str(adults)]
        ):
            continue
        detail_seen = True
        raw_id, *others = query.get("id", [""])
        key = raw_id.split("|")
        label = " ".join(card.get("label", "").split())
        if (
            others or len(key) != 5 or not key[0].isdigit() or key[2] != departure.isoformat()
            or origin.casefold() not in label.casefold() or destination.casefold() not in label.casefold()
        ):
            continue
        price = _EURO_PRICE.search(" ".join(card.get("price", "").split()))
        cents = int(price[1]) * 100 + int(price[2]) if price else None
        availability = "sold_out" if card.get("sold_out") else ("listed" if cents is not None else "unverified")
        offers.setdefault(raw_id, BlaBlaCarOffer(key[0], departure, label, cents, availability))

    if offers:
        items = tuple(offers.values())
        if any(offer.availability == "listed" for offer in items):
            return BlaBlaCarResults("results", items)
        if all(offer.availability == "sold_out" for offer in items):
            return BlaBlaCarResults("sold_out", items)
        return BlaBlaCarResults("read_error", items)
    if not detail_seen and not link_count and _NO_TRIPS.search(panel_text):
        return BlaBlaCarResults("no_trips")
    return BlaBlaCarResults("read_error")


# --- B19 extended reader, selector, and /trip detail parser (100% Python) ---

_READ_BUS_PANEL_B19 = """() => {
  const panel = document.getElementById("content-BUS");
  if (!panel || !panel.getClientRects().length) return null;
  const cards = [];
  for (const link of panel.querySelectorAll('a[href*="/trip?"]')) {
    if (!link.getClientRects().length) continue;
    let card = link;
    while ((card = card.parentElement) && card !== panel) {
      if (card.querySelectorAll('a[href*="/trip?"]').length !== 1) break;
      const price = card.querySelector('[id^="pricing-"]');
      const text = card.innerText;
      const soldOut = /^(?:complet|épuisé)$/im.test(text);
      if (price || soldOut) {
        cards.push({
          href: link.getAttribute("href"),
          label: link.getAttribute("aria-label") || link.innerText,
          card_text: text || "",
          price: price?.innerText || "",
          sold_out: soldOut,
        });
        break;
      }
    }
  }
  return {
    cards,
    link_count: panel.querySelectorAll('a[href*="/trip?"]').length,
    text: panel.innerText,
    busy: Boolean(panel.querySelector('[role=progressbar]')),
  };
}"""

_READ_TRIP_DETAIL = """() => {
  const priceBtn = document.querySelector('button[data-testid="e2e-ride-price"]');
  const ctaBtn = document.querySelector('button[data-testid="e2e-ride-details-cta-button"]');
  const cancelBtn = document.querySelector('button[data-testid="e2e-ride-details-see-cancellation-policies"]');
  const title = document.title || "";
  const body = document.body ? document.body.innerText : "";
  return {
    url: location.href,
    title,
    price_text: priceBtn ? (priceBtn.innerText || "").trim() : "",
    cta_text: ctaBtn ? (ctaBtn.innerText || "").trim() : "",
    cancel_text: cancelBtn ? (cancelBtn.innerText || "").trim() : "",
    body_text: body.slice(0, 6000),
  };
}"""


@dataclass(frozen=True)
class BlaBlaCarB19Offer:
    trip_id: str
    departure: date
    departure_time: time | None
    label: str
    party_price_cents: int | None
    availability: Literal["listed", "sold_out", "unverified"]
    trip_url: str


@dataclass(frozen=True)
class BlaBlaCarB19Results:
    status: Literal["results", "no_trips", "sold_out", "no_matching_carrier", "read_error"]
    offers: tuple[BlaBlaCarB19Offer, ...] = ()
    seen_other_cards: int = 0


@dataclass(frozen=True)
class BlaBlaCarTripDetail:
    carrier: str | None
    trip_id: str
    departure: date
    departure_time: time | None
    arrival_time: time | None
    origin_station: str | None
    destination_station: str | None
    adults: int | None
    party_total: Decimal | None
    passenger_amounts: tuple[Decimal, ...]
    fee_included: bool | None
    fee_lines: tuple[str, ...]
    conditional_fees: tuple[str, ...]
    availability: Literal["available", "sold_out", "unverified"]
    stopped_before_booking: bool
    station_order_valid: bool


def _parse_time_str(raw: str) -> time | None:
    m = _TIME_RE.search(raw)
    if not m:
        return None
    return time(int(m.group(1)), int(m.group(2)))


def _parse_decimal_eur(raw: str) -> Decimal | None:
    m = _EURO_PRICE_ANY.search(" ".join(raw.split()))
    if not m:
        return None
    return Decimal(f"{int(m.group(1))}.{m.group(2)}")


def classify_blablacar_b19_panel(
    cards: list[dict],
    *,
    panel_text: str,
    link_count: int,
    origin: str,
    destination: str,
    departure: date,
    adults: int,
) -> BlaBlaCarB19Results:
    """Classify B19 panel distinguishing no_matching_carrier and filtering transfers."""
    offers: dict[str, BlaBlaCarB19Offer] = {}
    recognized_cards = 0
    other_cards = 0
    for card in cards:
        href = resolve_redirect_target(_ORIGIN, card.get("href"))
        if not href:
            continue
        parts = urlsplit(href)
        query = parse_qs(parts.query)
        if parts.scheme != "https" or parts.netloc != "www.blablacar.fr" or parts.path != "/trip":
            continue
        partner = query.get("pro_partner_id", [""])[0]
        raw_id, *others = query.get("id", [""])
        if others or not raw_id:
            continue
        if partner != "OUIBUS":
            if partner:
                recognized_cards += 1
                other_cards += 1
            continue
        key = raw_id.split("|")
        if len(key) != 5 or not key[0].isdigit():
            continue
        recognized_cards += 1
        card_text = " ".join(str(card.get("card_text") or card.get("label") or "").split())
        label = " ".join(str(card.get("label") or "").split())
        if (
            query.get("requested_seats") != [str(adults)]
            or key[2] != departure.isoformat()
            or _TRANSFER_RE.search(card_text)
        ):
            other_cards += 1
            continue
        label_low = label.casefold()
        origin_pos = label_low.find(origin.casefold())
        dest_pos = label_low.find(destination.casefold())
        if (
            origin_pos == -1
            or dest_pos == -1
            or origin_pos >= dest_pos
            or ("aéroport" in label_low or "airport" in label_low)
            or key[3] in ("CRL", "BRU", "ORY", "CDG", "BVA")
            or key[4] in ("CRL", "BRU", "ORY", "CDG", "BVA")
        ):
            other_cards += 1
            continue
        price = _EURO_PRICE_ANY.search(" ".join(str(card.get("price") or "").split()))
        cents = int(price[1]) * 100 + int(price[2]) if price else None
        availability: Literal["listed", "sold_out", "unverified"] = (
            "sold_out" if card.get("sold_out") else ("listed" if cents is not None else "unverified")
        )
        dep_time = _parse_time_str(card_text) or _parse_time_str(label)
        offers.setdefault(
            raw_id,
            BlaBlaCarB19Offer(
                trip_id=key[0],
                departure=departure,
                departure_time=dep_time,
                label=label,
                party_price_cents=cents,
                availability=availability,
                trip_url=href,
            ),
        )

    if offers:
        items = tuple(offers.values())
        if any(o.availability == "listed" for o in items):
            return BlaBlaCarB19Results("results", items, other_cards)
        if all(o.availability == "sold_out" for o in items):
            return BlaBlaCarB19Results("sold_out", items, other_cards)
        return BlaBlaCarB19Results("read_error", items, other_cards)
    if recognized_cards > 0 and other_cards > 0:
        return BlaBlaCarB19Results("no_matching_carrier", (), other_cards)
    if not recognized_cards and not link_count and _NO_TRIPS.search(panel_text):
        return BlaBlaCarB19Results("no_trips")
    return BlaBlaCarB19Results("read_error")


def read_blablacar_b19_results(
    page: Page,
    goal: BlaBlaCarSearchRequest,
) -> BlaBlaCarB19Results:
    """Read an already-open /search page matching the B19 request (0 API calls)."""
    if not matches_search_url(page.url, goal):
        return BlaBlaCarB19Results("read_error")
    try:
        extracted = page.evaluate(_READ_BUS_PANEL_B19)
    except (Error, ValueError):
        return BlaBlaCarB19Results("read_error")
    if not extracted or extracted.get("busy"):
        return BlaBlaCarB19Results("read_error")
    return classify_blablacar_b19_panel(
        extracted["cards"],
        panel_text=extracted["text"],
        link_count=extracted["link_count"],
        origin=goal.origin,
        destination=goal.destination,
        departure=goal.departure,
        adults=goal.adults,
    )


def pick_blablacar_ouibus_offer(
    offers: tuple[BlaBlaCarB19Offer, ...],
) -> BlaBlaCarB19Offer | None:
    """Pick the cheapest listed direct OUIBUS offer deterministically."""
    eligible = [
        offer for offer in offers
        if offer.availability == "listed" and offer.party_price_cents is not None
    ]
    if not eligible:
        return None
    return min(
        eligible,
        key=lambda o: (
            o.party_price_cents,
            o.departure_time or time.max,
            (0, int(o.trip_id)) if o.trip_id.isdigit() else (1, o.trip_id),
        ),
    )


def _extract_stations_from_lines(
    lines: list[str],
    origin: str,
    destination: str,
    *,
    title: str = "",
) -> tuple[str | None, str | None, bool, time | None, time | None]:
    origin_station = None
    dest_station = None
    origin_idx = -1
    dest_idx = -1
    dep_time = None
    arr_time = None
    title_rejected = False
    for text in ([title] if title else []) + lines:
        m = re.search(r"trajet\s+de\s+(.+?)\s+à\s+(.+?)(?:\s+le\s+|$)", text, re.IGNORECASE)
        if m:
            o_cand, d_cand = m.group(1).strip(), m.group(2).strip()
            if not city_matches(o_cand, origin) or not city_matches(d_cand, destination):
                title_rejected = True
                origin_station, dest_station = o_cand, d_cand
                break

    for idx, line in enumerate(lines):
        low = line.casefold()
        if origin_idx == -1 and origin.casefold() in low and "trajet de" not in low:
            origin_idx = idx
            next_line = lines[idx + 1] if idx + 1 < len(lines) else ""
            if next_line and not _TIME_RE.fullmatch(next_line) and destination.casefold() not in next_line.casefold() and "arr" not in next_line.casefold() and "h" not in next_line[:3]:
                origin_station = origin_station or f"{line} {next_line}".strip()
            else:
                origin_station = origin_station or line
            for offset in (-1, -2, 1, 2):
                pos = idx + offset
                if 0 <= pos < len(lines):
                    cand_time = _parse_time_str(lines[pos])
                    if cand_time is not None:
                        dep_time = cand_time
                        break
        elif origin_idx != -1 and dest_idx == -1 and destination.casefold() in low and "trajet de" not in low:
            dest_idx = idx
            next_line = lines[idx + 1] if idx + 1 < len(lines) else ""
            if next_line and not _EURO_PRICE_ANY.search(next_line) and "prix" not in next_line.casefold() and "passager" not in next_line.casefold():
                dest_station = dest_station or f"{line} {next_line}".strip()
            else:
                dest_station = dest_station or line
            for offset in (-1, -2, 1):
                pos = idx + offset
                if 0 <= pos < len(lines):
                    cand_time = _parse_time_str(lines[pos])
                    if cand_time is not None:
                        arr_time = cand_time
                        break
    if title_rejected:
        return origin_station, dest_station, False, dep_time, arr_time
    if origin_station and dest_station and origin_idx < dest_idx:
        return origin_station, dest_station, True, dep_time, arr_time
    for text in ([title] if title else []) + lines:
        m = re.search(r"trajet\s+de\s+(.+?)\s+à\s+(.+?)(?:\s+le\s+|$)", text, re.IGNORECASE)
        if m:
            o_cand, d_cand = m.group(1).strip(), m.group(2).strip()
            if city_matches(o_cand, origin) and city_matches(d_cand, destination):
                return o_cand, d_cand, True, dep_time, arr_time
            return o_cand, d_cand, False, dep_time, arr_time
    return origin_station, dest_station, False, dep_time, arr_time


def parse_blablacar_trip_detail(
    payload: dict,
    *,
    expected_origin: str,
    expected_destination: str,
    expected_departure: date,
) -> BlaBlaCarTripDetail | None:
    """Pure parser for a BlaBlaCar /trip detail page payload."""
    url = str(payload.get("url") or "")
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    if parts.scheme != "https" or parts.netloc != "www.blablacar.fr" or parts.path != "/trip":
        return None
    raw_id = query.get("id", [""])[0]
    key = raw_id.split("|")
    if len(key) != 5 or not key[0].isdigit():
        return None
    trip_id = key[0]
    partner = query.get("pro_partner_id", [""])[0]
    try:
        dep_date = date.fromisoformat(key[2])
    except ValueError:
        dep_date = expected_departure

    body = str(payload.get("body_text") or "")
    lines = [" ".join(line.split()) for line in body.splitlines() if line.strip()]
    price_text = " ".join(str(payload.get("price_text") or "").split())
    cta_text = " ".join(str(payload.get("cta_text") or "").split())
    cancel_text = " ".join(str(payload.get("cancel_text") or "").split())

    carrier: str | None = None
    if any("blablacar bus" in line.casefold() for line in lines):
        carrier = "BlaBlaCar Bus"
    elif partner == "OUIBUS":
        carrier = "OUIBUS"

    adults: int | None = None
    pax_match = _PASSENGERS_COUNT_RE.search(price_text)
    if pax_match:
        adults = int(pax_match.group(1))
    else:
        seats_q = query.get("requested_seats", [""])[0]
        if seats_q.isdigit():
            adults = int(seats_q)

    party_total = _parse_decimal_eur(price_text)
    if party_total is None:
        for line in lines:
            if "passager" in line.casefold():
                party_total = _parse_decimal_eur(line)
                if party_total is not None:
                    break

    passenger_amounts: list[Decimal] = []
    for line in lines:
        if re.search(r"\b(?:adulte|passager)\b", line, re.IGNORECASE) and not re.search(r"\b[2-9]\s+passagers?\b", line, re.IGNORECASE):
            amt = _parse_decimal_eur(line)
            if amt is not None:
                passenger_amounts.append(amt)

    origin_station, dest_station, order_ok, dep_time, arr_time = _extract_stations_from_lines(
        lines, expected_origin, expected_destination, title=str(payload.get("title") or "")
    )

    fee_lines = tuple(
        line for line in lines if "frais" in line.casefold() or "taxe" in line.casefold()
    )
    conditional_fees = tuple(
        line for line in ([cancel_text] if cancel_text else [])
        + [line for line in lines if _CONDITIONAL_FEE_RE.search(line)]
        if line
    )
    # Deduplicate preserving order
    conditional_fees = tuple(dict.fromkeys(conditional_fees))
    fee_included: bool | None = True if any(_FEES_INCLUDED_RE.search(line) for line in lines) else None

    sold_out = bool(re.search(r"\b(?:complet|épuisé)\b", body, re.IGNORECASE)) and not _BOOKING_CTA_RE.match(cta_text)
    stopped_before_booking = bool(_BOOKING_CTA_RE.match(cta_text))
    if sold_out:
        availability: Literal["available", "sold_out", "unverified"] = "sold_out"
    elif stopped_before_booking and party_total is not None and adults is not None:
        availability = "available"
    else:
        availability = "unverified"

    return BlaBlaCarTripDetail(
        carrier=carrier,
        trip_id=trip_id,
        departure=dep_date,
        departure_time=dep_time,
        arrival_time=arr_time,
        origin_station=origin_station,
        destination_station=dest_station,
        adults=adults,
        party_total=party_total,
        passenger_amounts=tuple(passenger_amounts),
        fee_included=fee_included,
        fee_lines=fee_lines,
        conditional_fees=conditional_fees,
        availability=availability,
        stopped_before_booking=stopped_before_booking,
        station_order_valid=order_ok,
    )


def read_blablacar_trip_detail(
    page: Page,
    *,
    expected_origin: str,
    expected_destination: str,
    expected_departure: date,
) -> BlaBlaCarTripDetail | None:
    """Read an already-open BlaBlaCar /trip page without triggering booking actions."""
    try:
        payload = page.evaluate(_READ_TRIP_DETAIL)
    except (Error, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return parse_blablacar_trip_detail(
        payload,
        expected_origin=expected_origin,
        expected_destination=expected_destination,
        expected_departure=expected_departure,
    )
