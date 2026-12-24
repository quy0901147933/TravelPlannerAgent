"""Compare a public offer with the requested trip or stay."""

from datetime import date, time
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator

from ..research_models import CurrencyCode, NonBlankText, PriceAmount, ResearchSource

CheckStatus = Literal["verified", "mismatch", "unverified"]
PartyCount = Annotated[PositiveInt, Field(strict=True)]


class TicketDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    carrier: NonBlankText | None = None
    departure: date | None = None
    origin_station: NonBlankText | None = None
    destination_station: NonBlankText | None = None
    departure_time: time | None = None
    trip_id: NonBlankText | None = None
    adults: PartyCount | None = None


class StayDetails(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: NonBlankText | None = None
    address: NonBlankText | None = None
    check_in: date | None = None
    check_out: date | None = None
    guests: PartyCount | None = None
    rooms: PartyCount | None = None

    @model_validator(mode="after")
    def check_stay_dates(self) -> "StayDetails":
        if self.check_in and self.check_out and self.check_out <= self.check_in:
            raise ValueError("Check-out must follow check-in")
        return self


class OfferFee(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    name: NonBlankText
    included: bool
    amount: PriceAmount | None = None
    currency: CurrencyCode | None = None
    unit: NonBlankText | None = None

    @property
    def is_priced(self) -> bool:
        return self.amount is not None and self.currency is not None and self.unit is not None


class OfferQuote(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    source: ResearchSource
    amount: PriceAmount | None = None
    currency: CurrencyCode | None = None
    unit: NonBlankText | None = None
    # None means the source did not establish the fee conditions.
    # An empty tuple means the source explicitly rules out additional fees.
    fees: tuple[OfferFee, ...] | None = None
    # Availability applies to the selected party or room allocation.
    availability: Literal["available", "sold_out", "unverified"] = "unverified"


class OfferValidation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    checks: dict[str, CheckStatus]
    quote: OfferQuote

    @property
    def status(self) -> CheckStatus:
        if "mismatch" in self.checks.values():
            return "mismatch"
        if "unverified" in self.checks.values():
            return "unverified"
        return "verified"


def _compare(expected: object, observed: object) -> CheckStatus:
    if expected is None or observed is None:
        return "unverified"
    if isinstance(expected, str) and isinstance(observed, str):
        expected = " ".join(normalize("NFC", expected).casefold().split())
        observed = " ".join(normalize("NFC", observed).casefold().split())
    return "verified" if expected == observed else "mismatch"


def _validate_details(
    requested: TicketDetails | StayDetails,
    observed: TicketDetails | StayDetails,
    fields: tuple[str, ...],
) -> dict[str, CheckStatus]:
    return {
        field: _compare(getattr(requested, field), getattr(observed, field))
        for field in fields
    }


def _with_quote(checks: dict[str, CheckStatus], quote: OfferQuote) -> OfferValidation:
    checks["price"] = (
        "verified" if all(value is not None for value in (quote.amount, quote.currency, quote.unit))
        else "unverified"
    )
    checks["fees"] = (
        "verified" if quote.fees is not None and all(fee.included or fee.is_priced for fee in quote.fees)
        else "unverified"
    )
    checks["availability"] = "unverified" if quote.availability == "unverified" else "verified"
    return OfferValidation(checks=checks, quote=quote)


def validate_ticket(
    requested: TicketDetails, observed: TicketDetails, quote: OfferQuote,
) -> OfferValidation:
    """Check both stations in order and at least one train/bus identifier."""
    checks = _validate_details(
        requested, observed,
        ("carrier", "departure", "origin_station", "destination_station", "adults"),
    )
    identifiers = {
        field: _compare(getattr(requested, field), getattr(observed, field))
        for field in ("trip_id", "departure_time")
        if getattr(requested, field) is not None
    }
    # One identifier can establish the trip, but another cannot contradict it.
    if "mismatch" in identifiers.values():
        checks["trip"] = "mismatch"
    elif "verified" in identifiers.values():
        checks["trip"] = "verified"
    else:
        checks["trip"] = "unverified"
    return _with_quote(checks, quote)


def validate_stay(
    requested: StayDetails, observed: StayDetails, quote: OfferQuote,
) -> OfferValidation:
    """Check property identity and occupancy for the entire requested stay."""
    checks = _validate_details(
        requested, observed, ("name", "address", "check_in", "check_out", "guests", "rooms"),
    )
    return _with_quote(checks, quote)
