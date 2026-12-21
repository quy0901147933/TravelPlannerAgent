from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Iterable
from urllib.error import URLError
from zoneinfo import ZoneInfoNotFoundError

from pydantic import ValidationError

from ..integrations import tavily_search
from ..integrations.groq_tool_calling import send_groq_turn
from ..prompts.transport import TRANSPORT_EXTRACTION_PROMPT, TRANSPORT_RESPONSE_FORMAT
from ..research_models import PriceInfo, ResearchSource
from ..transport_models import LocalFareEstimate, TransportResult
from ..workflow import serialize_search_result
from .gtfs import lookup_gtfs
from .local_fares import LocalRide, estimate_local_fares

if TYPE_CHECKING:
    from ..models import TravelPreferences


_DIRECTIONS = ("outbound", "inbound")
_SEARCH_ERRORS = (
    URLError, TimeoutError, ValueError,
    getattr(tavily_search, "SearchToolError", URLError),
)
_STATEMENT = re.compile(r"[\r\n]+|(?<=[.!?])\s+")
_BRUSSELS_STATIONS = ("Bruxelles-Midi", "Brussels-South", "Brussel-Zuid")
_CITY_ALIASES = {
    "bruxelles": ("Brussels", *_BRUSSELS_STATIONS),
    "brussels": ("Bruxelles", *_BRUSSELS_STATIONS),
    "paris": ("Paris-Bercy", "Paris Nord", "Paris Gare du Nord", "Paris Bercy Seine"),
}
_ROUTE_SEPARATOR = r"\s*(?:→|->|\s[-–—>]\s|\b(?:to|vers|à|đến)\b)\s*"
_FRENCH_MONTHS = (
    "janvier", "février", "mars", "avril", "mai", "juin",
    "juillet", "août", "septembre", "octobre", "novembre", "décembre",
)
_FRENCH_DATE = rf"[0-3]?\d\s+(?:{'|'.join(_FRENCH_MONTHS)})\s+[12]\d{{3}}"
_DATE_TEXT = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|{_FRENCH_DATE})"
_DATE = re.compile(rf"\b{_DATE_TEXT}\b", re.I)
_PARTY = re.compile(r"\b(?:for|pour)\s+(\d+)\s+(?:adults?|people|passengers?|adultes?|personnes?)\b", re.I)
_ADULTS = re.compile(r"\b(?:for|pour)\s+(\d+)\s+adult(?:e)?s?\b", re.I)
_OTHER_PASSENGERS = re.compile(r"\b[1-9]\d*\s+(?:child(?:ren)?|infants?|kids?|enfants?|bébés?)\b", re.I)
_ROUND_TRIP = re.compile(r"\b(?:round[ -]trip|return (?:ticket|fare)|aller\s*[-–/]?\s*retour|khứ hồi)\b", re.I)
_APPROXIMATE = re.compile(r"\b(?:estimated|estimates?|average|indicative|approximate|estimé[e]?)\b", re.I)
_DEPARTURE_TIME = re.compile(
    rf"\b(?:departure(?: time)?|depart(?:s|ing)?|départ|khởi hành|"
    rf"{_DATE_TEXT})\s*(?:at\s+|à\s+|lúc\s+|:\s*)?"
    r"([01]?\d|2[0-3])\s*(?::|h)\s*([0-5]\d)\b", re.I,
)
_TRIP_NUMBER = re.compile(
    r"\b(?:(?:trip|train|bus|service)\s+(?:number|no\.?|id|n°|\#)|"
    r"(?:train|bus|service)\s+(?=\d{3,8}\b(?!-\d)))\s*"
    r"([0-9][\w-]*)(?![-\w])", re.I,
)
_ROUTE_END = (
    r"(?=\s*(?:[.,;:]?\s*$|[,;:]?\s*(?:\b(?:on|le|at|for|pour|ngày|departure|"
    r"departs?|départ|khởi hành|costs?|from|à partir de)\b|\d{4}-\d{2}-\d{2}\b)))"
)
_AMOUNT = r"\d+(?:[.,]\d{1,2})?"
_CURRENCY = r"EUR|€|USD|GBP|£|CHF"
_PRICE_UNIT = (
    r"person|personne|adult|adulte|ticket|billet|vé|ride|trajet|day|jour|"
    r"pass|group|groupe|vehicle|véhicule|người|nhóm"
)
_PER = r"per\s+|par\s+|/\s*"
_STARTING_PRICE = r"from|starting at|as low as|à partir de|dès"
_PRICE_QUALIFIER = rf"{_STARTING_PRICE}|about|around|approximately|environ"
_PRICE = re.compile(
    rf"(?<![\w.,−-])(?:(?P<qualifier>{_PRICE_QUALIFIER})\s+)?"
    rf"(?:(?P<prefix>{_CURRENCY})\s*)?"
    rf"(?P<amount>{_AMOUNT})(?:\s*[-–]\s*(?P<max>{_AMOUNT}))?"
    rf"(?(prefix)(?![\w]|[.,]\d)|\s*(?P<currency>{_CURRENCY})(?!\w))"
    rf"(?:\s*(?:{_PER})(?P<unit>{_PRICE_UNIT})\b)?", re.I,
)
_TOTAL = re.compile(r"\btotal\s*:?\s*$|^\s+(?:in total|au total|total)\b", re.I)
_UNITS = {
    "personne": "person", "adult": "person", "adulte": "person",
    "billet": "ticket", "trajet": "ride", "jour": "day", "groupe": "group",
    "véhicule": "vehicle", "vé": "ticket", "người": "person", "nhóm": "group",
}
_DURATION_LABEL = r"average duration|duration|travel time|durée|thời gian(?: trung bình)?|thời lượng"
_PRICE_LABEL = r"estimated price|price|fare|giá(?: ước tính)?"
_TIME_VALUE = (
    r"(?:(?:about|approximately|around|environ|khoảng)\s+)?"
    r"(?:(?P<hours>\d+)\s*(?:hours?|heures?|giờ|h)"
    r"(?:\s*(?P<extra>\d+)\s*(?:minutes?|phút|min|m))?"
    r"|(?P<minutes>\d+)\s*(?:minutes?|phút|min))"
)
_METRIC_LINE = re.compile(
    rf"(?:(?P<duration>{_DURATION_LABEL})|{_PRICE_LABEL})\b\s*:?\s*(?P<value>.*)", re.I,
)
_BLOCK_DURATION = re.compile(rf"{_TIME_VALUE}\.?", re.I)
_BLOCK_PRICE = re.compile(
    rf"(?:(?:{_PRICE_QUALIFIER})\s+)?(?:{_CURRENCY}|\$)?\s*"
    rf"{_AMOUNT}(?:\s*[-–]\s*{_AMOUNT})?\s*(?:{_CURRENCY})?"
    rf"(?:\s*(?:{_PER})(?:{_PRICE_UNIT}))?\.?", re.I,
)


def _name_pattern(*names):
    """Khớp tên đầy đủ, cho phép khác cách viết dấu cách và dấu gạch nối."""
    patterns = [
        r"[\s.'’–—-]+".join(re.escape(word) for word in re.findall(r"[^\W_]+", name))
        for name in names if re.search(r"[^\W_]", name)
    ]
    return rf"(?<!\w)(?:{'|'.join(patterns)})(?!\w)" if patterns else r"(?!)"


def _city_pattern(city, stops=()):
    """Tạo regex cho thành phố, tên thay thế và ga/bến trong lịch đã tra."""
    aliases = _CITY_ALIASES.get(city.casefold(), ())
    return _name_pattern(*_city_names(city), *aliases, *stops)


def _city_names(city):
    """Giữ tên thay thế của thành phố khi đối chiếu ga/bến của một chuyến cụ thể."""
    return ("Bruxelles", "Brussels", "Brussel") if city.casefold() in (
        "bruxelles", "brussels", "brussel",
    ) else (city,)


def _quoted_dates(quote):
    """Chuẩn hóa ngày ISO và ngày viết bằng tiếng Pháp có ghi rõ năm."""
    for value in _DATE.findall(quote):
        if "-" in value:
            yield value
            continue
        day, month, year = value.casefold().split()
        try:
            yield date(int(year), _FRENCH_MONTHS.index(month) + 1, int(day)).isoformat()
        except ValueError:
            yield value


@dataclass(frozen=True)
class _Route:
    origin: str
    destination: str
    travel_day: str
    boarding_names: tuple[str, ...] = ()
    alighting_names: tuple[str, ...] = ()

    def dates_match(self, dates):
        """Kiểm tra mọi ngày được nêu đều khớp ngày của chiều này."""
        return all(self.travel_day == day for day in dates)

    def matches(self, quote):
        destination = _city_pattern(self.destination, self.alighting_names)
        origin = _city_pattern(self.origin, self.boarding_names)
        return (
            re.search(origin + _ROUTE_SEPARATOR + destination, quote, re.I)
            and not re.search(destination + _ROUTE_SEPARATOR + origin, quote, re.I)
        )


@dataclass(frozen=True)
class _Source:
    reference: ResearchSource
    content: str
    title: str


def find_transport(
    client, preferences: TravelPreferences, *, max_searches: int = 2,
    local_rides: Iterable[LocalRide] | None = None,
) -> TransportResult:
    """Tra GTFS và tính vé nội thành offline trước khi bổ sung giá liên thành.

    local_rides=None dùng số lượt giả định. Danh sách rỗng nghĩa là không cần vé.
    max_searches chỉ điều khiển tìm kiếm liên thành, mỗi chiều một lượt.
    """
    if type(max_searches) is not int or not 0 <= max_searches <= 2:
        raise ValueError("max_searches must be an integer from 0 to 2.")
    origin = preferences.origin_city
    destination = preferences.destination_city
    departure_day = preferences.departure_day
    return_day = preferences.return_date
    adults = preferences.num_adults
    result = lookup_gtfs(origin, destination, departure_day, return_day)
    try:
        result.local_fare = estimate_local_fares(
            destination, departure_day, return_day, adults, rides=local_rides,
        )
    except (OSError, UnicodeError, json.JSONDecodeError, ZoneInfoNotFoundError):
        result.local_fare = LocalFareEstimate(
            "unavailable", None, reason="Không đọc được bảng giá hoặc múi giờ nội thành.",
        )
    if result.local_fare.reason:
        result.missing_reasons["local"] = result.local_fare.reason
    else:
        result.missing_reasons.pop("local", None)
    if max_searches == 0:
        return result

    departure = departure_day.isoformat()
    returning = return_day.isoformat()
    routes = {
        "outbound": (origin, destination, departure),
        "inbound": (destination, origin, returning),
    }
    key = os.environ.get("TAVILY_API_KEY", "").strip()
    if not key:
        result.search_errors["intercity"] = "Missing TAVILY_API_KEY."
        for group in _DIRECTIONS:
            if not getattr(result, group):
                result.missing_reasons.setdefault(group, "Search is not configured.")
        return result

    sources_by_direction = {direction: {} for direction in routes}
    source_count = 0
    for direction in _DIRECTIONS[:max_searches]:
        start, end, day = routes[direction]
        operators = sorted({
            trip.schedule.operator for trip in getattr(result, direction) if trip.schedule
        })
        carriers = " ou ".join(operators) or "train ou bus"
        passengers = "adulte" if adults == 1 else "adultes"
        query = f"{start} → {end} le {day}, prix billet aller simple pour {adults} {passengers}, {carriers}"
        sources = sources_by_direction[direction]
        try:
            response = tavily_search.search_travel_info(
                query=query, api_key=key, max_results=3,
            )
            payload = json.loads(serialize_search_result(response))
        except _SEARCH_ERRORS as exc:
            result.search_errors[direction] = f"Tavily search failed ({type(exc).__name__})."
            continue
        for entry in payload["results"]:
            source_id = f"src_{source_count + 1}"
            try:
                reference = ResearchSource(
                    source_id=source_id, url=entry["url"], searched_at=payload["searched_at"],
                )
            except ValidationError:
                continue
            # Bỏ dòng trống và khoảng trắng thừa; checker đối chiếu trên đúng văn bản gửi Groq.
            content = "\n".join(line.strip() for line in entry["content"].splitlines() if line.strip())
            if content:
                sources[source_id] = _Source(reference, content, entry["title"])
                source_count += 1

    if any(sources_by_direction.values()):
        data = {
            "trip": {
                "origin": origin, "destination": destination, "departure": departure,
                "return": returning, "adults": adults,
            },
            "sources": [
                {**source.reference.model_dump(mode="json"), "title": source.title,
                 "content": source.content, "direction": direction}
                for direction, sources in sources_by_direction.items()
                for source in sources.values()
            ],
        }
        message = [{"role": "user", "content": json.dumps(data, ensure_ascii=False)}]
        for attempt in range(2):
            try:
                reply = send_groq_turn(
                    client, message,
                    allow_tool=False, final_system_prompt=TRANSPORT_EXTRACTION_PROMPT,
                    response_format=TRANSPORT_RESPONSE_FORMAT,
                    temperature=0, reasoning_effort="low", max_completion_tokens=4096,
                )
            except Exception as error:
                code = _groq_error_code(error)
                if code == "json_validate_failed" and attempt == 0:
                    continue  # Lỗi ngẫu nhiên của constrained decoding: thử lại đúng một lần.
                # The SDK call is optional enrichment. Keep the GTFS result on a provider failure.
                detail = f"{type(error).__name__}: {code}" if code else type(error).__name__
                result.search_errors["groq"] = f"Groq extraction failed ({detail})."
                reply = None
            break
        fares = dict.fromkeys(_DIRECTIONS, ())
        if reply is not None:
            try:
                fares = _read_evidence(reply)
            except ValueError as error:
                result.search_errors["groq"] = str(error)

        for direction, (start, end, day) in routes.items():
            trips = getattr(result, direction)
            route = _Route(
                start, end, day,
                tuple(dict.fromkeys(trip.schedule.boarding_stop_name for trip in trips if trip.schedule)),
                tuple(dict.fromkeys(trip.schedule.alighting_stop_name for trip in trips if trip.schedule)),
            )
            references = _apply_fares(
                fares[direction], trips, sources_by_direction[direction],
                route, adults, result, direction,
            )
            if references:
                result.reference_prices[direction] = references

    if result.reference_prices or any(
        trip.price.status == "exact_trip_match" for trip in result.outbound + result.inbound
    ):
        result.price_notice = "Giá tham khảo, có thể thay đổi."
    for group in _DIRECTIONS:
        if getattr(result, group):
            result.missing_reasons.pop(group, None)
        else:
            reason = result.search_errors.get(group) or result.search_errors.get(
                "groq", "No sourced candidates found.",
            )
            result.missing_reasons.setdefault(group, reason)
    return result


def _groq_error_code(error):
    """Lấy mã lỗi (ví dụ json_validate_failed) từ body của lỗi Groq SDK."""
    body = getattr(error, "body", None)
    if not isinstance(body, dict):
        return None
    inner = body.get("error", body)
    code = inner.get("code") if isinstance(inner, dict) else None
    return code if isinstance(code, str) else None


def _read_evidence(reply):
    """Đọc JSON Groq và yêu cầu có mảng bằng chứng cho mỗi chiều."""
    if reply.role != "assistant" or reply.tool_calls or not isinstance(reply.content, str):
        raise ValueError("Groq returned an invalid Transport response.")
    try:
        payload = json.loads(reply.content)
    except ValueError as exc:
        raise ValueError("Groq returned invalid Transport JSON.") from exc
    if not isinstance(payload, dict) or any(
        not isinstance(payload.get(group), list) for group in _DIRECTIONS
    ):
        raise ValueError("Transport JSON must contain outbound and inbound arrays.")

    return payload


def _is_metric_block(lines, content):
    """Kiểm tra khối tuyến, giá và thời lượng xuất hiện liền nhau trong nguồn."""
    remaining = iter(lines[1:])
    for line in remaining:
        metric = _METRIC_LINE.fullmatch(line)
        if metric is None:
            return False
        pattern = _BLOCK_DURATION if metric["duration"] else _BLOCK_PRICE
        value = metric["value"] or next(remaining, "")
        if not pattern.fullmatch(value):
            return False

    source_lines = [" ".join(line.split()) for line in content.splitlines() if line.strip()]
    # Treat blank lines as formatting, but keep every nonblank line in order.
    return any(
        source_lines[start:start + len(lines)] == lines
        for start in range(len(source_lines) - len(lines) + 1)
    )


def _evidence(raw, sources, route):
    """Đối chiếu mã nguồn và câu trích với đúng chiều."""
    if not isinstance(raw, dict):
        return None
    source_id = raw.get("source_id")
    source = sources.get(source_id) if isinstance(source_id, str) else None
    quote = raw.get("evidence_quote")
    if source is None or not isinstance(quote, str) or not quote.strip():
        return None
    lines = [" ".join(line.split()) for line in quote.splitlines() if line.strip()]
    if not route.matches(lines[0]):
        return None
    if len(lines) > 1:
        if _is_metric_block(lines, source.content):
            return source.reference, "\n".join(lines)
        return None
    if any(lines[0] == " ".join(statement.split()) for statement in _STATEMENT.split(source.content)):
        return source.reference, lines[0]
    return None


def _quoted_price(raw, sources, route, adults):
    """Đối chiếu số tiền, tiền tệ, đơn vị, ngày và số khách với đoạn trích web.

    Trả báo giá có nguồn. Việc gắn báo giá vào chuyến cụ thể làm ở bước sau.
    """
    evidence = _evidence(raw, sources, route)
    if evidence is None:
        return None
    source, quote = evidence
    price = _source_price(source, quote, route, adults)
    if price is None:
        return None
    try:
        proposed = PriceInfo(
            source=source, amount=raw.get("amount"), max_amount=raw.get("max_amount"),
            currency=raw.get("currency"), unit=raw.get("unit"),
        )
    except ValidationError:
        return None
    if (proposed.amount, proposed.max_amount, proposed.currency, proposed.unit) == (
        price.amount, price.max_amount, price.currency, price.unit,
    ):
        return price
    return None


def _source_price(source, quote, route, adults):
    """Đọc giá từ nguyên văn sau khi đã xác nhận câu trích đúng chiều."""
    if _ROUND_TRIP.search(quote) or _OTHER_PASSENGERS.search(quote):
        return None
    dates = set(_quoted_dates(quote))
    parties = {int(count) for count in _PARTY.findall(quote)}
    if not route.dates_match(dates) or (parties and parties != {adults}):
        return None
    matches = list(_PRICE.finditer(quote))
    if len(matches) != 1:
        return None
    match = matches[0]
    amount = Decimal(match["amount"].replace(",", "."))
    maximum = Decimal(match["max"].replace(",", ".")) if match["max"] else None
    symbol = match["currency"] or match["prefix"]
    currency = {"€": "EUR", "£": "GBP"}.get(symbol, symbol.upper())
    qualifier = match["qualifier"] or ""
    is_starting_price = re.fullmatch(_STARTING_PRICE, qualifier, re.I) is not None
    if match["unit"]:
        unit = match["unit"].casefold()
        unit = f"per_{_UNITS.get(unit, unit)}"
    elif _TOTAL.search(quote[:match.start()]) or _TOTAL.search(quote[match.end():]):
        unit = "per_group"
    elif is_starting_price and not re.match(r"\s*(?:/|per\b|par\b)", quote[match.end():], re.I):
        unit = "unspecified"
    else:
        return None
    if unit == "per_group" and {int(count) for count in _ADULTS.findall(quote)} != {adults}:
        return None
    if maximum is not None and maximum < amount:
        return None
    if is_starting_price:
        status = "from_price"
    else:
        status = "estimated"
    return PriceInfo(
        status=status, source=source, amount=amount, max_amount=maximum, currency=currency,
        unit=unit, evidence_quote=quote, conditions=quote,
    )


def _exact_fare_matches(raw, price, route, adults, trips):
    """Tìm phương án GTFS có hãng, ngày, chặng và mã chuyến hoặc giờ trùng báo giá."""
    quote = price.evidence_quote
    if (
        price.status != "estimated" or price.max_amount is not None
        or price.unit not in ("per_person", "per_ticket", "per_group")
        or _PRICE.search(quote)["qualifier"] or _APPROXIMATE.search(quote) or "\n" in quote
        or raw.get("travel_date") != route.travel_day or set(_quoted_dates(quote)) != {route.travel_day}
        or (_PARTY.search(quote) and {int(count) for count in _ADULTS.findall(quote)} != {adults})
        or not isinstance(raw.get("operator"), str)
    ):
        return []

    times = {f"{int(hour):02d}:{minute}" for hour, minute in _DEPARTURE_TIME.findall(quote)}
    numbers = {number.casefold() for number in _TRIP_NUMBER.findall(quote)}
    departure = raw.get("departure_time")
    number = raw.get("trip_number")
    if (
        not (times or numbers)
        or (departure is not None and not isinstance(departure, str))
        or (number is not None and not isinstance(number, str))
        or times != ({departure} if departure else set())
        or numbers != ({number.casefold()} if number else set())
    ):
        return []

    matches = []
    for index, trip in enumerate(trips):
        schedule = trip.schedule
        if (
            schedule is None
            or raw["operator"].strip().casefold() != schedule.operator.casefold()
            or not re.search(_name_pattern(schedule.operator), quote, re.I)
            or schedule.departure_at.date().isoformat() != route.travel_day
            or (times and schedule.departure_at.strftime("%H:%M") not in times)
            or (numbers and not numbers.intersection(
                (schedule.trip_id.casefold(), (schedule.trip_number or "").casefold()),
            ))
        ):
            continue
        boarding = _name_pattern(schedule.boarding_stop_name, *_city_names(route.origin))
        alighting = _name_pattern(schedule.alighting_stop_name, *_city_names(route.destination))
        if re.search(boarding + _ROUTE_SEPARATOR + alighting + _ROUTE_END, quote, re.I):
            matches.append(index)
    return matches


def _apply_fares(items, trips, sources, route, adults, result, direction):
    """Gắn báo giá khớp duy nhất vào chuyến và giữ giá tham khảo riêng theo chiều."""
    references = {}
    exact = {}
    conflicts = set()
    for index, raw in enumerate(items, 1):
        price = _quoted_price(raw, sources, route, adults)
        if price is None:
            result.rejected_candidates.append(f"{direction}[{index}]: fare evidence could not be verified.")
            continue
        matches = _exact_fare_matches(raw, price, route, adults, trips)
        if len(matches) != 1:
            references.setdefault(price.evidence_quote, price)
            continue
        trip_index = matches[0]
        previous = exact.setdefault(trip_index, price)
        if (previous.amount, previous.currency, previous.unit) != (price.amount, price.currency, price.unit):
            conflicts.add(trip_index)

    for trip_index, price in exact.items():
        if trip_index in conflicts:
            result.rejected_candidates.append(
                f"{direction}: conflicting exact fares for trip {trips[trip_index].schedule.trip_id}.",
            )
        else:
            trips[trip_index].price = price.model_copy(update={"status": "exact_trip_match"})

    # Giữ mức "giá từ" rõ ràng ngay cả khi Groq bỏ qua hoặc không trích đúng.
    for source in sources.values():
        for statement in _STATEMENT.split(source.content):
            quote = " ".join(statement.split())
            if not route.matches(quote):
                continue
            price = _source_price(source.reference, quote, route, adults)
            if price is not None and price.status == "from_price":
                references.setdefault(quote, price)
    return list(references.values())
