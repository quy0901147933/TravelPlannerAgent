"""Read-only Eurostar search and offer validation for Bruxelles–Paris."""

from dataclasses import dataclass
from datetime import date, datetime, time, timezone
from decimal import Decimal
import re
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

from playwright.sync_api import Error, Page

from ..research_models import ResearchSource
from .guide_storage import EUROSTAR_STATIONS
from .validation import CheckStatus, OfferFee, OfferQuote, OfferValidation, TicketDetails, validate_ticket

Direction = Literal["outbound", "inbound"]
_ORIGIN = "https://www.eurostar.com"
_SEARCH_PATH = "/search/fr-fr"
_BRUXELLES = "Bruxelles-Midi"
_PARIS = "Paris Gare du Nord"
_ROUTE_CITY = {
    _BRUXELLES: "Bruxelles",
    _PARIS: "Paris",
}

_TRAIN_TIMING = re.compile(
    r"train-timing-([0-9]+)-([0-9]{4}-[0-9]{2}-[0-9]{2})-([0-9]{2}:[0-9]{2})-([0-9]{2}:[0-9]{2})"
)
_PRICE = re.compile(r"([0-9]+)(?:,([0-9]{2}))?\s*€")
_NO_TRAINS = re.compile(r"aucun (?:train|trajet) (?:disponible|trouvé)", re.IGNORECASE)
_SOLD_OUT = re.compile(r"\bcomplet\b|\bépuisé\b", re.IGNORECASE)
_NO_EXTRA_FEE = re.compile(
    r"(?:sans frais de réservation|aucun frais supplémentaire|taxes et frais inclus|tous frais inclus|no booking fees)",
    re.IGNORECASE,
)
_CONDITIONAL_FEE = re.compile(
    r"([^\n]*(?:rembours|échang|annul|modif)[^\n]*(?:\d+(?:[.,]\d{2})?\s*€|sans frais)[^\n]*)",
    re.IGNORECASE,
)
_MANDATORY_FEE = re.compile(
    r"(frais de (?:réservation|dossier|service))\s*[:\-]?\s*(\d+)(?:[.,](\d{2}))?\s*€",
    re.IGNORECASE,
)

# Read each fare and its own train ID; a card may have upgrade prices or
# share its times with a different train. No fare button is clicked here.
_READ_RESULTS = """({direction, origin, destination, route, adults}) => {
  const panel = document.querySelector(`[data-testid="search-results-${direction}"]`);
  if (!panel?.getClientRects().length) return null;
  const heading = document.querySelector('[data-testid="journey-direction-header"]');
  const summary = document.body.innerText.split("\\n").map(line => line.trim());
  const party = adults === 1 ? "1 adulte" : `${adults} adultes`;
  const headingText = heading?.innerText.replace(/\\s+/g, "");
  const legSuffix = direction === "outbound" ? "(voyagealler)" : "(voyageretour)";
  if ((headingText !== route && headingText !== route + legSuffix) ||
      ![origin, destination, party].every(value => summary.includes(value))) return null;

  const cards = [];
  for (const card of panel.querySelectorAll(`[data-testid="search-results-${direction}-item"]`)) {
    if (!card.getClientRects().length) continue;
    const timing = card.querySelector('[id^="train-timing-"]');
    const standard = Array.from(card.querySelectorAll(`button[data-testid="search-results-${direction}-tab"]`))
      .filter(button => button.getClientRects().length && button.innerText.includes("Eurostar Standard"));
    const fare = standard.length === 1 ? standard[0] : null;
    const price = fare?.querySelector(`[data-testid="search-results-${direction}-journey-price"]`);
    cards.push({
      timing: timing?.id ?? "",
      label: fare?.innerText ?? "",
      price: price?.innerText ?? "",
      disabled: !fare || fare.disabled || fare.getAttribute("aria-disabled") === "true",
    });
  }
  return {cards, text: panel.innerText};
}"""

_READ_SUMMARY = """() => {
  const basket = [
    document.querySelector('[data-testid="search-optimised-desktop-basket"]'),
    document.querySelector('[data-testid="search-optimised-mobile-basket"]'),
  ].find(node => node && node.getClientRects().length);
  if (basket) {
    const hasOut = Boolean(basket.querySelector('[data-testid="search-outbound-basket-train-item"]'));
    const hasIn = Boolean(basket.querySelector('[data-testid="search-inbound-basket-train-item"]'));
    if (!hasOut || !hasIn) {
      return {present: false, totalText: "", containerText: ""};
    }
    const details = basket.querySelector('[data-testid="basket-details"]');
    let totalText = (details?.innerText || "").trim();
    if (!totalText) {
      const topPrice = Array.from(basket.querySelectorAll('[data-testid="formatted-price"]')).find(
        el => !el.closest('[data-testid="search-outbound-basket-train-item"]')
           && !el.closest('[data-testid="search-inbound-basket-train-item"]')
           && el.getClientRects().length
      );
      if (topPrice) {
        totalText = (topPrice.innerText || "").trim();
      }
    }
    if (!totalText) {
      const ctaArea = document.querySelector('[data-testid="cta-btn"]')?.parentElement;
      if (ctaArea && ctaArea.getClientRects().length) {
        const m = (ctaArea.innerText || "").match(/[0-9]+(?:,[0-9]{2})?\\s*€/);
        if (m) totalText = m[0];
      }
    }
    return {
      present: true,
      totalText,
      containerText: (basket.innerText || "").trim(),
    };
  }
  const selectors = [
    '[data-testid="basket-details"]',
    '[data-testid="basket-total-price"]',
    '[data-testid="price-summary-total"]',
    '[data-testid="total-price"]',
    '[data-testid="journey-summary"]',
    '[data-testid="price-summary"]',
    '[data-testid="basket-summary"]',
  ];
  let totalText = "";
  let containerText = "";
  for (const selector of selectors) {
    const node = document.querySelector(selector);
    if (!node || !node.getClientRects().length) continue;
    const text = (node.innerText || "").trim();
    if (!text) continue;
    if (!totalText && /[0-9]+(?:,[0-9]{2})?\\s*€/.test(text) && (selector.includes("total") || selector.includes("details"))) {
      totalText = text;
    }
    if (!containerText && !selector.includes("total")) {
      containerText = text;
    }
  }
  if (!totalText && containerText) {
    const match = containerText.match(/Total[^0-9\\n]*([0-9]+(?:,[0-9]{2})?\\s*€)/i);
    if (match) totalText = match[1];
  }
  if (!containerText) {
    containerText = totalText;
  }
  return {
    present: Boolean(totalText || containerText),
    totalText,
    containerText,
  };
}"""


@dataclass(frozen=True)
class EurostarSearch:
    outbound: date
    inbound: date
    adults: int = 2
    origin: str = _BRUXELLES
    destination: str = _PARIS

    def __post_init__(self) -> None:
        if type(self.outbound) is not date or type(self.inbound) is not date or self.inbound < self.outbound:
            raise ValueError("Eurostar requires ordered outbound and return travel dates")
        if type(self.adults) is not int or self.adults < 1:
            raise ValueError("Eurostar requires at least one adult")
        if self.origin not in EUROSTAR_STATIONS or self.destination not in EUROSTAR_STATIONS:
            raise ValueError("Eurostar stations must be in the approved station allowlist")
        if self.origin == self.destination:
            raise ValueError("Eurostar origin and destination must differ")

    def leg_stations(self, direction: Direction) -> tuple[str, str]:
        if direction == "outbound":
            return self.origin, self.destination
        return self.destination, self.origin

    def leg_route_heading(self, direction: Direction) -> str:
        leg_origin, leg_destination = self.leg_stations(direction)
        return f"{_ROUTE_CITY[leg_origin]}{_ROUTE_CITY[leg_destination]}"

    def query(self) -> dict[str, str]:
        return {
            "adult": str(self.adults),
            "origin": EUROSTAR_STATIONS[self.origin],
            "destination": EUROSTAR_STATIONS[self.destination],
            "outbound": self.outbound.isoformat(),
            "inbound": self.inbound.isoformat(),
        }

    def address(self) -> str:
        # The public search starts on the outbound page. A return selection
        # depends on the active tab and isn't included in this shareable link.
        return f"{_ORIGIN}{_SEARCH_PATH}?{urlencode(self.query())}"


@dataclass(frozen=True)
class EurostarOffer:
    details: TicketDetails
    arrival: time
    validation: OfferValidation


@dataclass(frozen=True)
class EurostarResults:
    status: Literal["results", "no_trips", "sold_out", "read_error"]
    offers: tuple[EurostarOffer, ...] = ()


@dataclass(frozen=True)
class EurostarSummary:
    present: bool
    displayed_total: Decimal | None = None
    currency: str | None = None
    fees: tuple[OfferFee, ...] | None = None
    conditional_fees: tuple[str, ...] = ()


@dataclass(frozen=True)
class EurostarRoundTripValidation:
    search: EurostarSearch
    outbound: EurostarOffer
    inbound: EurostarOffer
    outbound_group_amount: Decimal | None
    inbound_group_amount: Decimal | None
    computed_total: Decimal | None
    displayed_total: Decimal | None
    total_status: CheckStatus
    fees_status: CheckStatus
    fees: tuple[OfferFee, ...] | None
    conditional_fees: tuple[str, ...]
    checks: dict[str, CheckStatus]

    @property
    def status(self) -> CheckStatus:
        if "mismatch" in self.checks.values():
            return "mismatch"
        if "unverified" in self.checks.values():
            return "unverified"
        return "verified"


def _parse_eur_amount(text: str) -> Decimal | None:
    match = _PRICE.search(" ".join(text.split()))
    if match is None:
        return None
    return Decimal(f"{match[1]}.{match[2] or '00'}")


def _url_matches_search(url: str, search: EurostarSearch, *, direction: Direction | None = None) -> bool:
    parts = urlsplit(url)
    query = parse_qs(parts.query, keep_blank_values=True)
    if (
        parts.scheme != "https"
        or parts.netloc != "www.eurostar.com"
        or parts.path != _SEARCH_PATH
        or parts.fragment
    ):
        return False
    observed_direction = query.pop("direction", ["outbound"])
    if direction is not None and observed_direction != [direction]:
        return False
    if direction is None and observed_direction not in (["outbound"], ["inbound"]):
        return False
    return query == {key: [value] for key, value in search.query().items()}


def read_eurostar_results(
    page: Page, *, search: EurostarSearch, direction: Direction,
) -> EurostarResults:
    """Read an open search page without navigating, clicking, or calling a model."""
    error = EurostarResults("read_error")
    if direction not in ("outbound", "inbound"):
        return error
    origin, destination = search.leg_stations(direction)
    departure = search.outbound if direction == "outbound" else search.inbound
    try:
        if not _url_matches_search(page.url, search, direction=direction):
            return error
        data = page.evaluate(_READ_RESULTS, {
            "direction": direction,
            "origin": origin,
            "destination": destination,
            "route": search.leg_route_heading(direction),
            "adults": search.adults,
        })
    except (Error, ValueError):
        return error
    if data is None:
        return error

    offers = []
    for card in data["cards"]:
        timing = _TRAIN_TIMING.fullmatch(card["timing"])
        if timing is None or timing[2] != departure.isoformat() or "Direct" not in card["label"]:
            continue
        try:
            departure_time = time.fromisoformat(timing[3])
            arrival_time = time.fromisoformat(timing[4])
        except ValueError:
            continue
        price = _PRICE.fullmatch(" ".join(card["price"].split()))
        sold_out = bool(_SOLD_OUT.search(card["label"]))
        if not sold_out and (card["disabled"] or price is None or "par adulte" not in card["label"]):
            continue
        details = TicketDetails(
            carrier="Eurostar", departure=departure, origin_station=origin,
            destination_station=destination, departure_time=departure_time,
            trip_id=timing[1], adults=search.adults,
        )
        amount = Decimal(f"{price[1]}.{price[2] or '00'}") if price and not sold_out else None
        quote = OfferQuote(
            source=ResearchSource(
                source_id=f"eurostar-{direction}-{timing[1]}",
                url=search.address(),
                searched_at=datetime.now(timezone.utc),
            ),
            amount=amount,
            currency="EUR" if amount is not None else None,
            unit="per_adult" if amount is not None else None,
            availability="sold_out" if sold_out else "available",
        )
        request = TicketDetails(
            carrier="Eurostar", departure=departure, origin_station=origin,
            destination_station=destination, departure_time=departure_time,
            adults=search.adults,
        )
        offers.append(EurostarOffer(details, arrival_time, validate_ticket(request, details, quote)))

    if any(offer.validation.quote.availability == "available" for offer in offers):
        return EurostarResults("results", tuple(offers))
    if offers and len(offers) == len(data["cards"]):
        return EurostarResults("sold_out", tuple(offers))
    if not data["cards"] and _NO_TRAINS.search(data["text"]):
        return EurostarResults("no_trips")
    return error


def parse_eurostar_summary(
    *,
    present: bool,
    total_text: str,
    container_text: str,
) -> EurostarSummary:
    """Parse displayed group total, mandatory fees, and conditional refund/exchange terms."""
    if not present:
        return EurostarSummary(present=False)
    displayed_total = _parse_eur_amount(total_text)
    if displayed_total is None and container_text:
        total_match = re.search(
            r"(?:total|prix total)[^\n0-9]*([0-9]+(?:,[0-9]{2})?\s*€)",
            container_text,
            re.IGNORECASE,
        )
        if total_match is not None:
            displayed_total = _parse_eur_amount(total_match.group(1))
    currency = "EUR" if displayed_total is not None else None

    conditional_fees = tuple(
        dict.fromkeys(
            " ".join(match.group(1).split())
            for match in _CONDITIONAL_FEE.finditer(container_text)
        )
    )

    mandatory_fees: list[OfferFee] = []
    for match in _MANDATORY_FEE.finditer(container_text):
        fee_name = " ".join(match.group(1).split())
        fee_amount = Decimal(f"{match.group(2)}.{match.group(3) or '00'}")
        mandatory_fees.append(
            OfferFee(
                name=fee_name,
                included=False,
                amount=fee_amount,
                currency="EUR",
                unit="group",
            )
        )

    fees: tuple[OfferFee, ...] | None
    if mandatory_fees:
        fees = tuple(mandatory_fees)
    elif _NO_EXTRA_FEE.search(container_text):
        fees = ()
    else:
        fees = None

    return EurostarSummary(
        present=True,
        displayed_total=displayed_total,
        currency=currency,
        fees=fees,
        conditional_fees=conditional_fees,
    )


def read_eurostar_summary(page: Page, *, search: EurostarSearch) -> EurostarSummary:
    """Read the displayed round-trip group total and fee notices on /search/fr-fr."""
    try:
        if not _url_matches_search(page.url, search, direction=None):
            return EurostarSummary(present=False)
        data = page.evaluate(_READ_SUMMARY)
    except (Error, ValueError):
        return EurostarSummary(present=False)
    if not isinstance(data, dict):
        return EurostarSummary(present=False)
    return parse_eurostar_summary(
        present=bool(data.get("present")),
        total_text=str(data.get("totalText") or ""),
        container_text=str(data.get("containerText") or ""),
    )


def pick_standard_offer(
    results: EurostarResults,
    *,
    preferred_trip_id: str | None = None,
) -> EurostarOffer | None:
    """Deterministically pick an available Standard offer (preferred train or lowest price)."""
    if results.status != "results":
        return None
    available = [
        offer for offer in results.offers
        if offer.validation.quote.availability == "available"
        and offer.validation.quote.amount is not None
        and offer.details.trip_id is not None
    ]
    if not available:
        return None
    if preferred_trip_id is not None:
        for offer in available:
            if offer.details.trip_id == preferred_trip_id:
                return offer
        return None
    return min(
        available,
        key=lambda offer: (
            offer.validation.quote.amount,
            offer.details.departure_time or time.max,
            offer.details.trip_id or "",
        ),
    )


def validate_eurostar_round_trip(
    *,
    search: EurostarSearch,
    outbound: EurostarOffer,
    inbound: EurostarOffer,
    summary: EurostarSummary,
) -> EurostarRoundTripValidation:
    """Validate two selected Eurostar Standard legs and group total independently of fees (B19.4)."""
    out_unit_price = outbound.validation.quote.amount
    in_unit_price = inbound.validation.quote.amount
    outbound_group = (
        (out_unit_price * search.adults).quantize(Decimal("0.01"))
        if out_unit_price is not None and outbound.validation.quote.unit == "per_adult"
        else None
    )
    inbound_group = (
        (in_unit_price * search.adults).quantize(Decimal("0.01"))
        if in_unit_price is not None and inbound.validation.quote.unit == "per_adult"
        else None
    )
    mandatory_extra = Decimal("0.00")
    if summary.fees:
        for fee in summary.fees:
            if not fee.included and fee.amount is not None:
                mandatory_extra += fee.amount

    computed_total = (
        (outbound_group + inbound_group + mandatory_extra).quantize(Decimal("0.01"))
        if outbound_group is not None and inbound_group is not None
        else None
    )

    if computed_total is None or summary.displayed_total is None:
        total_status: CheckStatus = "unverified"
    elif computed_total == summary.displayed_total:
        total_status = "verified"
    else:
        total_status = "mismatch"

    if summary.fees is not None and all(fee.included or fee.is_priced for fee in summary.fees):
        fees_status: CheckStatus = "verified"
    else:
        fees_status = "unverified"

    checks: dict[str, CheckStatus] = {}
    for prefix, offer in (("outbound", outbound), ("inbound", inbound)):
        for key, value in offer.validation.checks.items():
            if key == "fees":
                continue
            checks[f"{prefix}_{key}"] = value
    checks["total"] = total_status
    checks["fees"] = fees_status

    return EurostarRoundTripValidation(
        search=search,
        outbound=outbound,
        inbound=inbound,
        outbound_group_amount=outbound_group,
        inbound_group_amount=inbound_group,
        computed_total=computed_total,
        displayed_total=summary.displayed_total,
        total_status=total_status,
        fees_status=fees_status,
        fees=summary.fees,
        conditional_fees=summary.conditional_fees,
        checks=checks,
    )
