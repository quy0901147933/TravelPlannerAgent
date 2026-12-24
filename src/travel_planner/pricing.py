"""Normalize one ticket or stay option into a comparable group price."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from travel_planner.browser.validation import CheckStatus, OfferValidation, StayDetails
from .state import TripOffer

PriceStatus = Literal["verified", "unverified", "mismatch"]
_TICKET_UNITS = frozenset({"per_adult", "per_party"})
_STAY_UNIT = "per_stay"
_NIGHT_UNIT = "per_room_night"


@dataclass(frozen=True)
class NormalizedPrice:
    amount: Decimal | None
    currency: str | None
    status: PriceStatus
    fees_status: PriceStatus
    reason: str | None = None


@dataclass(frozen=True)
class _Component:
    amount: Decimal
    currency: str
    price_status: CheckStatus
    fees_status: CheckStatus


def normalize_offer(offer: TripOffer, *, adults: int, rooms: int = 1) -> NormalizedPrice:
    """Normalize one saved option, keeping partial results out of budget totals."""
    if offer.status in ("handoff", "error", "unavailable"):
        return _failed(offer.reason or offer.status, fees_status="unverified")
    if any(item.validation.quote.availability != "available" for item in offer.items):
        return _failed("Availability not confirmed", fees_status="unverified")
    if offer.provider != "accor":
        if any(item.details.adults != adults for item in offer.items):
            return _failed("Passenger count differs", status="mismatch", fees_status="unverified")
        legs = {item.scope: item.validation for item in offer.items}
        return normalize_ticket(legs.get("outbound"), legs.get("inbound"), adults=adults)

    if not offer.items:
        return _failed("Missing stay", fees_status="unverified")
    stay = offer.items[0].details
    if not isinstance(stay, StayDetails) or any(item.details != stay for item in offer.items):
        return _failed("Inconsistent stay", status="mismatch", fees_status="unverified")
    if not stay.check_in or not stay.check_out:
        return _failed("Missing stay dates", fees_status="unverified")
    if stay.guests != adults or stay.rooms != rooms:
        return _failed("Stay occupancy differs", fees_status="unverified")
    nights = {item.night: item.validation for item in offer.items if item.night is not None}
    return normalize_stay(
        stay=None if nights else offer.items[0].validation, nightly=nights or None,
        check_in=stay.check_in, check_out=stay.check_out, rooms=rooms,
    )


def normalize_ticket(
    outbound: OfferValidation | None,
    inbound: OfferValidation | None,
    *,
    adults: int,
) -> NormalizedPrice:
    """Price one round-trip option for the whole party."""
    party = _positive_count(adults, "adults")
    if isinstance(party, NormalizedPrice):
        return party

    outbound_price = _ticket_component(outbound, label="outbound", adults=party)
    inbound_price = _ticket_component(inbound, label="inbound", adults=party)
    return _combine((outbound_price, inbound_price), labels=("outbound", "inbound"))


def normalize_stay(
    *,
    stay: OfferValidation | None,
    nightly: Mapping[date, OfferValidation] | None,
    check_in: date,
    check_out: date,
    rooms: int,
) -> NormalizedPrice:
    """Price one stay option for the whole party using exactly one method."""
    room_count = _positive_count(rooms, "rooms")
    if isinstance(room_count, NormalizedPrice):
        return room_count
    if not isinstance(check_in, date) or not isinstance(check_out, date):
        return _failed("Stay dates are missing", fees_status="unverified")
    if check_out <= check_in:
        return _failed("Check-out must follow check-in", fees_status="unverified")
    if stay is not None and nightly is not None:
        return _failed("Stay pricing accepts only one method", fees_status="unverified")
    if stay is None and nightly is None:
        return _failed("Stay price is missing", fees_status="unverified")
    if stay is not None:
        return _combine((_stay_total(stay),), labels=("stay",))
    return _nightly_total(nightly, check_in=check_in, check_out=check_out, rooms=room_count)


def _ticket_component(
    validation: OfferValidation | None, *, label: str, adults: int,
) -> _Component | NormalizedPrice:
    parsed = _read_component(validation, label=label, allowed_units=_TICKET_UNITS)
    if isinstance(parsed, NormalizedPrice):
        return parsed
    amount = parsed.amount * adults if validation.quote.unit == "per_adult" else parsed.amount
    return _Component(amount, parsed.currency, parsed.price_status, parsed.fees_status)


def _stay_total(validation: OfferValidation) -> _Component | NormalizedPrice:
    return _read_component(validation, label="stay", allowed_units=frozenset({_STAY_UNIT}))


def _nightly_total(
    nightly: Mapping[date, OfferValidation],
    *,
    check_in: date,
    check_out: date,
    rooms: int,
) -> NormalizedPrice:
    nights = _stay_nights(check_in, check_out)
    duplicate = _duplicate_night(nightly)
    if duplicate is not None:
        return _failed(f"Duplicate stay night {duplicate.isoformat()}", fees_status="unverified")

    components: list[_Component | NormalizedPrice] = []
    labels: list[str] = []
    for night in nights:
        label = f"night {night.isoformat()}"
        labels.append(label)
        if night not in nightly:
            components.append(_failed(f"Missing {label} price", fees_status="unverified"))
            continue
        parsed = _read_component(
            nightly[night], label=label, allowed_units=frozenset({_NIGHT_UNIT}),
        )
        if isinstance(parsed, NormalizedPrice):
            components.append(parsed)
            continue
        components.append(
            _Component(
                parsed.amount * rooms, parsed.currency, parsed.price_status, parsed.fees_status,
            )
        )
    return _combine(tuple(components), labels=tuple(labels))


def _read_component(
    validation: OfferValidation | None,
    *,
    label: str,
    allowed_units: frozenset[str],
) -> _Component | NormalizedPrice:
    if validation is None:
        return _failed(f"Missing {label} price", fees_status="unverified")

    fees_status = _check(validation, "fees")
    if _has_mismatch(validation):
        return _failed(f"{label} check mismatch", status="mismatch", fees_status=fees_status)

    price_status = _check(validation, "price")
    quote = validation.quote
    if quote.availability == "sold_out":
        return _failed(f"{label} is sold out", fees_status=fees_status)
    if quote.amount is None:
        return _failed(f"Missing {label} price", fees_status=fees_status)
    if quote.currency is None:
        return _failed(f"Missing {label} currency", fees_status=fees_status)
    if quote.unit is None or quote.unit not in allowed_units:
        return _failed(f"Unsupported {label} unit", fees_status=fees_status)
    if price_status == "mismatch":
        return _failed(f"{label} check mismatch", status="mismatch", fees_status=fees_status)

    return _Component(quote.amount, quote.currency, price_status, fees_status)


def _combine(
    components: tuple[_Component | NormalizedPrice, ...],
    *,
    labels: tuple[str, ...],
) -> NormalizedPrice:
    failures = [item for item in components if isinstance(item, NormalizedPrice)]
    if failures:
        return _merge_failures(failures)

    priced = [item for item in components if isinstance(item, _Component)]
    currencies = {item.currency for item in priced}
    fees_status = _merge_status(item.fees_status for item in priced)
    if len(currencies) != 1:
        return _failed("Currency mismatch", fees_status=fees_status)

    amount = sum((item.amount for item in priced), Decimal("0"))
    unverified = [
        labels[index]
        for index, item in enumerate(priced)
        if item.price_status != "verified"
    ]
    if unverified:
        return NormalizedPrice(
            amount=None,
            currency=next(iter(currencies)),
            status="unverified",
            fees_status=fees_status,
            reason=f"Unverified {', '.join(unverified)} price",
        )
    return NormalizedPrice(
        amount=amount,
        currency=next(iter(currencies)),
        status="verified",
        fees_status=fees_status,
        reason=None,
    )


def _merge_failures(failures: list[NormalizedPrice]) -> NormalizedPrice:
    mismatch = next((item for item in failures if item.status == "mismatch"), None)
    chosen = mismatch or failures[0]
    fees_status = _merge_status(item.fees_status for item in failures)
    return NormalizedPrice(
        amount=None,
        currency=None,
        status="mismatch" if mismatch else "unverified",
        fees_status=fees_status,
        reason=chosen.reason,
    )


def _failed(
    reason: str,
    *,
    status: PriceStatus = "unverified",
    fees_status: PriceStatus,
    currency: str | None = None,
) -> NormalizedPrice:
    return NormalizedPrice(
        amount=None,
        currency=currency,
        status=status,
        fees_status=fees_status,
        reason=reason,
    )


def _positive_count(value: int, label: str) -> int | NormalizedPrice:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return _failed(f"Invalid {label}", fees_status="unverified")
    return value


def _stay_nights(check_in: date, check_out: date) -> tuple[date, ...]:
    nights: list[date] = []
    night = check_in
    while night < check_out:
        nights.append(night)
        night += timedelta(days=1)
    return tuple(nights)


def _duplicate_night(nightly: Mapping[date, OfferValidation]) -> date | None:
    seen: set[date] = set()
    for night in nightly:
        if night in seen:
            return night
        seen.add(night)
    return None


def _has_mismatch(validation: OfferValidation) -> bool:
    return "mismatch" in validation.checks.values()


def _check(validation: OfferValidation, name: str) -> CheckStatus:
    status = validation.checks.get(name, "unverified")
    if status in ("verified", "mismatch", "unverified"):
        return status
    return "unverified"


def _merge_status(statuses) -> PriceStatus:
    values = tuple(statuses)
    if any(status == "mismatch" for status in values):
        return "mismatch"
    if values and all(status == "verified" for status in values):
        return "verified"
    return "unverified"
