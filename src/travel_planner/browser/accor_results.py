"""Read the public Accor rate and its independent pricing-conditions total."""

from dataclasses import dataclass
from decimal import Decimal
import re

ROOM = "Standard Room with 1 double bed"
CARD = ".hotel-accommodations-offers__item:visible"
RATE = "li.hotel-accommodation-offers-content__block:visible"
EUROS = r"€\s*((?:[0-9]{1,3}(?:[ ,.\u00a0\u202f][0-9]{3})+|[0-9]+)[.,][0-9]{2})(?![0-9])"


def _amount(raw: str) -> Decimal:
    return Decimal(re.sub(r"\D", "", raw)) / 100


def _lines(text: str) -> list[str]:
    return [" ".join(line.split()) for line in text.splitlines() if line.strip()]


@dataclass(frozen=True)
class AccorRate:
    name: str
    public: Decimal
    member: Decimal | None
    conditions: tuple[str, ...]


def room_list_status(text: str, *, has_cards: bool) -> str:
    if has_cards:
        return "no_matching_room"
    lines = {line.casefold().rstrip(".") for line in _lines(text)}
    if lines & {"no rooms available", "no rooms are available for your search"}:
        return "sold_out"
    if lines & {"no rooms match your search", "no rooms match your criteria"}:
        return "no_matching_room"
    return "results_unverified"


def parse_rate(text: str, *, adults: int, nights: int) -> AccorRate | None:
    lines = _lines(text)
    occupancy = f"{adults} {'adult' if adults == 1 else 'adults'}"
    duration = f"{nights} {'night' if nights == 1 else 'nights'}"
    if not lines or occupancy not in lines or duration not in lines:
        return None
    public = [m[1] for line in lines if (m := re.fullmatch("Public rate " + EUROS, line))]
    if len(public) != 1:
        return None
    member = None
    if "Member rate" in lines:
        index = lines.index("Member rate") + 1
        match = re.fullmatch(EUROS, lines[index]) if index < len(lines) else None
        if match:
            member = _amount(match[1])
    conditions = tuple(line for line in lines[1:] if line.startswith((
        "Non-refundable", "Cancel ", "No prepayment", "Online payment", "Breakfast included",
    )))
    return AccorRate(lines[0], _amount(public[0]), member, conditions)


def parse_conditions(text: str, *, hotel: str, rate: AccorRate) -> tuple[Decimal | None, tuple[str, ...]]:
    lines = _lines(text)
    if not {hotel, ROOM, rate.name, "Total", "Breakdown of taxes and fees"} <= set(lines):
        return None, ()
    total_lines = lines[lines.index("Total") + 1:lines.index("Breakdown of taxes and fees")]
    totals = [_amount(value) for line in total_lines if not line.startswith("Included:")
              for value in re.findall(EUROS, line)]
    if len(totals) == 1 and rate.member is None:
        total = totals[0]
    elif len(totals) == 2 and rate.member is not None and totals[1] == rate.member:
        total = totals[0]
    else:
        total = None
    fee_lines = lines[lines.index("Breakdown of taxes and fees") + 1:]
    if "Tariff sale terms" in fee_lines:
        fee_lines = fee_lines[:fee_lines.index("Tariff sale terms")]
    return total, tuple(fee_lines)
