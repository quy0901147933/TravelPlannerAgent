"""Tính chi phí vé nội thành từ bảng giá đã lưu, độc lập với API."""

from __future__ import annotations

import json
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Iterable
from zoneinfo import ZoneInfo

from ..transport_models import LocalFareEstimate, LocalFarePurchase


_TARIFFS = Path(__file__).resolve().parents[3] / "data" / "local_tariffs.json"
_DEFAULT_RIDES = {
    "Paris": ("metro", ("1",)),
    "Lyon": ("metro", ("1", "2")),
    "Strasbourg": ("tram", ("eurometropole_de_strasbourg",)),
}


@dataclass(frozen=True)
class LocalRide:
    """Một lượt cần vé sau khi đã xét quy tắc chuyển tuyến, hoặc một chặng đi bộ."""

    departure_at: datetime
    mode: str
    zones: tuple[str, ...] = ()


def estimate_local_fares(
    city: str,
    start_date: date,
    end_date: date,
    num_adults: int,
    *,
    rides: Iterable[LocalRide] | None = None,
) -> LocalFareEstimate:
    """So sánh vé cho nhóm người lớn đi cùng nhau, với hai ngày đầu/cuối tính cả.

    rides=None dùng hai lượt giả định mỗi ngày. Danh sách rỗng nghĩa là không
    cần vé. Mỗi lượt có giờ địa phương hoặc múi giờ tường minh, một phương
    tiện và các vùng đi qua. Chưa từng có thẻ được tính theo kênh mua trong JSON.
    """
    if start_date > end_date or type(num_adults) is not int or num_adults < 1:
        raise ValueError("Provide ordered trip dates and at least one adult.")
    catalog = json.loads(_TARIFFS.read_text(encoding="utf-8"))
    city = city.strip().title()
    if city not in catalog["cities"]:
        return LocalFareEstimate("unavailable", None, reason="Thành phố chưa có biểu phí.")
    city_tariffs = catalog["cities"][city]
    zone = ZoneInfo(city_tariffs["timezone"])

    assumption = None
    if rides is None:
        mode, zones = _DEFAULT_RIDES[city]
        assumption = (
            f"Giả định 2 lượt {mode} cần vé/người/ngày, lúc 09:00 và 17:00, "
            f"trong vùng {', '.join(zones)}."
        )
        rides = (
            LocalRide(datetime.combine(start_date + timedelta(days=day), time(hour), zone), mode, zones)
            for day in range((end_date - start_date).days + 1)
            for hour in (9, 17)
        )

    local_rides = []
    for ride in rides:
        when = ride.departure_at
        when = when.replace(tzinfo=zone) if when.tzinfo is None else when.astimezone(zone)
        if not start_date <= when.date() <= end_date:
            raise ValueError("A ride falls outside the trip dates.")
        if ride.mode != "walk":
            if not ride.zones:
                raise ValueError("Provide fare zones for each paid ride.")
            local_rides.append(LocalRide(when, ride.mode, ride.zones))
    local_rides.sort(key=lambda ride: ride.departure_at.astimezone(timezone.utc))
    if not local_rides:
        return LocalFareEstimate("calculated", 0)

    fares = city_tariffs["fares"]
    coverage = [
        [_covered_until(fare, local_rides, index) for fare in fares]
        for index in range(len(local_rides))
    ]
    if any(not any(end > index for end in options) for index, options in enumerate(coverage)):
        return LocalFareEstimate(
            "unavailable", None, assumption=assumption,
            reason="Chưa có vé được xác nhận cho ngày, vùng hoặc phương tiện của ít nhất một lượt.",
        )

    plan = _cheapest_plan(fares, coverage, num_adults)
    if plan is None:
        return LocalFareEstimate(
            "unavailable", None, assumption=assumption,
            reason="Bảng giá chưa đủ để lập phương án vé cho cả nhóm.",
        )
    total, support_fees, fare_indices = plan
    purchases = tuple(
        LocalFarePurchase(
            fares[index]["fare_id"], fares[index]["name"], quantity,
            fares[index]["price_cents"],
            tuple(dict.fromkeys([*fares[index]["source_urls"], fares[index]["support"]["source_url"]])),
        )
        for index, quantity in Counter(fare_indices).items()
    )
    return LocalFareEstimate(
        "estimated" if assumption else "calculated", total, support_fees, purchases, assumption,
    )


def _covered_until(fare, rides, index):
    """Trả vị trí lượt đầu tiên mà vé này không bao phủ."""
    validity = fare["validity"]
    start = rides[index].departure_at
    kind = validity["kind"]
    capacity = fare["rides"]
    if capacity is not None:
        # Với vé lượt, thời hạn tính riêng cho mỗi lượt đã gộp chuyển tuyến.
        stop = min(len(rides), index + capacity)
        expires = None
    else:
        stop = len(rides)
        if kind == "from_first_validation":
            expires = start.astimezone(timezone.utc) + timedelta(minutes=validity["minutes"])
        elif kind == "calendar_week":
            expires = _midnight(start, 7 - start.weekday())
        elif kind in {"calendar_days_from_first_validation", "calendar_days"}:
            expires = _midnight(start, validity["days"])
        elif kind == "days_from_first_validation":
            expires = start + timedelta(days=validity["days"])
        else:
            raise ValueError(f"Unknown pass validity: {kind}")

    zones = set(fare["zones"])
    for position in range(index, stop):
        ride = rides[position]
        day = ride.departure_at.date().isoformat()
        if (
            day < fare["effective_from"]
            or (fare["effective_to"] is not None and day > fare["effective_to"])
            or ride.mode not in fare["modes"]
            or not zones.issuperset(ride.zones)
            or (expires is not None and ride.departure_at.astimezone(timezone.utc) >=
                expires.astimezone(timezone.utc))
        ):
            return position
    return stop


def _midnight(start, offset_days):
    return datetime.combine(start.date() + timedelta(days=offset_days), time.min, start.tzinfo)


def _cheapest_plan(fares, coverage, adults):
    support_slots = {name: index for index, name in enumerate(dict.fromkeys(
        fare["support"]["name"] for fare in fares
    ))}
    max_group = min(adults, max(fare["passengers"]["max"] for fare in fares))

    @lru_cache(maxsize=None)
    def buy(index, group_size, owned):
        if index == len(coverage):
            return 0, 0, ()
        best = None
        for fare_index, end in enumerate(coverage[index]):
            if end <= index:
                continue
            fare = fares[fare_index]
            people = fare["passengers"]
            if people["min"] == people["max"] == 1:
                quantity = group_size
            elif people["min"] <= group_size <= people["max"]:
                quantity = 1
            else:
                continue

            support = fare["support"]
            slot = support_slots[support["name"]]
            new_supports = max(0, quantity - owned[slot])
            updated = owned[:slot] + (owned[slot] + new_supports,) + owned[slot + 1:]
            remaining = buy(end, group_size, updated)
            if remaining is None:
                continue
            fee = new_supports * support["first_purchase_cents"]
            candidate = (
                quantity * fare["price_cents"] + fee + remaining[0],
                fee + remaining[1],
                (fare_index,) * quantity + remaining[2],
            )
            if best is None or candidate[0] < best[0]:
                best = candidate
        return best

    # Mỗi nhóm nhỏ có thể đổi giữa vé cá nhân và vé chung theo từng chặng/ngày.
    group_plans = [None] + [buy(0, size, (0,) * len(support_slots)) for size in range(1, max_group + 1)]
    best_for_party = [(0, 0, ())]
    for count in range(1, adults + 1):
        options = []
        for size in range(1, min(count, max_group) + 1):
            group, rest = group_plans[size], best_for_party[count - size]
            if group is not None and rest is not None:
                options.append((group[0] + rest[0], group[1] + rest[1], group[2] + rest[2]))
        best_for_party.append(min(options, key=lambda plan: plan[0], default=None))
    return best_for_party[adults]
