"""Look up direct intercity trips in locally downloaded GTFS Schedule archives."""

import csv
import hashlib
import io
import os
import zlib
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Iterator, Mapping
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from ..transport_models import (
    GTFSSource,
    ScheduledTrip,
    TransportCandidate,
    TransportDirection,
    TransportDuration,
    TransportResult,
)


@dataclass(frozen=True)
class GTFSFeed:
    key: str
    filename: str
    url: str
    mode: str
    city_stops: Mapping[str, tuple[str, ...]]


DEFAULT_FEEDS = (
    GTFSFeed(
        "eurostar", "eurostar.zip", "https://transport.data.gouv.fr/resources/82199",
        "train", {"bruxelles": ("bruxelles_midi_station_area",), "paris": ("paris_nord_station_area",)},
    ),
    GTFSFeed(
        "blablacar_bus", "blablacar-bus.zip", "https://transport.data.gouv.fr/resources/52605",
        "bus",
        {"bruxelles": ("ZYR", "BRN", "BXA"),
         "paris": ("XPB", "CDG", "ORY", "XPD", "XSD", "MSY", "CHP", "PDS", "PDL",
                   "BFM", "VIN", "PPM", "ORS"),
         "lyon": ("XYL",),
         "strasbourg": ("XER",)},
    ),
)
_FEED_DIR = Path(__file__).resolve().parents[3] / "data" / "gtfs"
_WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_CITY_ALIASES = {"brussels": "bruxelles", "brussel": "bruxelles"}
_SECONDS_PER_DAY = 86400


class _MissingStops(ValueError):
    pass

#bộ tra cứu lịch vận hành (service calendar) trong bộ nhớ, đóng gói toàn bộ quy tắc ngày chạy của một feed GTFS
@dataclass
class _Calendar:
    weekly: dict[str, tuple[date, date, tuple[bool, ...]]]
    exceptions: dict[tuple[str, date], bool]
    first_date: date
    last_date: date

    def runs_on(self, service_id: str, day: date) -> bool:
        exception = self.exceptions.get((service_id, day))
        if exception is not None:
            return exception
        if service_id not in self.weekly:
            return False
        start, end, weekdays = self.weekly[service_id]
        return start <= day <= end and weekdays[day.weekday()]

'''
Mở một file CSV bên trong ZipFile (archive), đọc bằng csv.DictReader (hỗ trợ UTF-8 BOM utf-8-sig, chế độ strict=True).
Kiểm tra file phải có đủ các cột bắt buộc (columns) và không có dòng nào bị thiếu/thừa cột (None in row hoặc giá trị None). Nếu sai sẽ ném ValueError.'''
def _rows(archive: ZipFile, name: str, *columns: str) -> Iterator[dict[str, str]]:
    with archive.open(name) as raw, io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if not set(columns).issubset(reader.fieldnames or ()):
            raise ValueError(f"{name} thiếu cột bắt buộc.")
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError(f"{name} có dòng sai định dạng.")
            yield row

#Chuyển chuỗi ngày dạng YYYYMMDD (chuẩn GTFS, ví dụ "20261205") thành đối tượng date.
def _date(value: str) -> date:
    return datetime.strptime(value, "%Y%m%d").date()

'''Đọc calendar.txt (nếu có): lấy service_id, khoảng start_date–end_date (bắt lỗi nếu start > end), và 7 cờ thứ trong tuần ("1" → True).
Đọc calendar_dates.txt (nếu có): lấy các ngày ngoại lệ ("1" → chạy thêm True, "2" → nghỉ False).
Nếu cả hai file đều không có dữ liệu ngày nào (service_dates rỗng) → báo lỗi "Feed thiếu dữ liệu ngày chạy.".
Cuối cùng trả về _Calendar(weekly, exceptions, min(service_dates), max(service_dates)).
'''
def _read_calendar(archive: ZipFile) -> _Calendar:
    weekly = {}
    exceptions = {}
    service_dates = []
    if "calendar.txt" in archive.namelist():
        for row in _rows(archive, "calendar.txt", "service_id", "start_date", "end_date", *_WEEKDAYS):
            start, end = _date(row["start_date"]), _date(row["end_date"])
            if start > end:
                raise ValueError("calendar.txt có khoảng ngày sai.")
            weekly[row["service_id"]] = (start, end, tuple(row[day] == "1" for day in _WEEKDAYS))
            service_dates.extend((start, end))
    if "calendar_dates.txt" in archive.namelist():
        for row in _rows(archive, "calendar_dates.txt", "service_id", "date", "exception_type"):
            day = _date(row["date"])
            exceptions[row["service_id"], day] = {"1": True, "2": False}[row["exception_type"]]
            service_dates.append(day)
    if not service_dates:
        raise ValueError("Feed thiếu dữ liệu ngày chạy.")
    return _Calendar(weekly, exceptions, min(service_dates), max(service_dates))

#Tìm toàn bộ stop_id (ga/bến và các ke/cổng con của nó) thuộc về một thành phố city
def _resolve_stops(
    city: str, feed: GTFSFeed, stops: dict[str, dict[str, str]],
) -> set[str]:
    name = city.strip().casefold()
    roots = set(feed.city_stops.get(_CITY_ALIASES.get(name, name), ())) & stops.keys()
    # A configured station ID also matches its platform IDs in stop_times.txt.
    matching = {
        stop_id for stop_id, row in stops.items()
        if stop_id in roots or row.get("parent_station") in roots
    }
    if not matching:
        raise _MissingStops(f"Thiếu ánh xạ ga/bến cho {city}.")
    return matching

#Đổi chuỗi giờ chuẩn GTFS ("HH:MM:SS") sang tổng số giây tính từ 00:00:00.
def _seconds(value: str) -> int:
    hours, minutes, seconds = map(int, value.split(":"))
    if hours < 0 or not 0 <= minutes < 60 or not 0 <= seconds < 60:
        raise ValueError(f"Giờ GTFS không hợp lệ: {value}.")
    return hours * 3600 + minutes * 60 + seconds

#boarding_day: Ngày thực tế bạn đứng ở bến để lên xe (ví dụ: ngày 10/12).
#service_day: Ngày "ca chạy" của chuyến xe trong calendar.txt
#Suy ra các ngày dịch vụ (service_day) có thể ứng với thời điểm lên xe boarding_day
def _service_days(boarding_day: date, departure: int) -> Iterator[date]:
    # Consider the adjacent day on either side for changes in the UTC offset.
    day_offset = departure // _SECONDS_PER_DAY
    for offset in range(day_offset - 1, day_offset + 2):
        ordinal = boarding_day.toordinal() - offset
        if 1 <= ordinal <= date.max.toordinal():
            yield date.fromordinal(ordinal)

#Tìm tất cả các cặp (điểm_lên, điểm_xuống) hợp lệ trong một chuyến
def _legs(
    rows: list[dict[str, str]], boarding_ids: set[str], alighting_ids: set[str],
) -> Iterator[tuple[dict[str, str], dict[str, str]]]:
    # Only ordinary pickup and drop-off are offered in this lookup.
    boarding_stops = []
    for row in rows:
        stop_id = row["stop_id"]
        if (stop_id in alighting_ids and row["arrival_time"]
                and row.get("drop_off_type", "") in ("", "0")):
            for boarding in boarding_stops:
                if int(boarding["stop_sequence"]) < int(row["stop_sequence"]):
                    yield boarding, row
        if (stop_id in boarding_ids and row["departure_time"]
                and row.get("pickup_type", "") in ("", "0")):
            boarding_stops.append(row)

#_find_trips (hàm nội bộ, xử lý 1 feed)
def _find_trips(
    feed: GTFSFeed, archive: ZipFile, source: GTFSSource, calendar: _Calendar,
    origin: str, destination: str, departure_day: date, return_day: date,
) -> dict[TransportDirection, list[TransportCandidate]]:
    stops = {row["stop_id"]: row for row in _rows(archive, "stops.txt", "stop_id", "stop_name")}
    origin_ids = _resolve_stops(origin, feed, stops)
    destination_ids = _resolve_stops(destination, feed, stops)
    agencies = list(_rows(archive, "agency.txt", "agency_name", "agency_timezone"))
    operators = {row.get("agency_id", ""): row["agency_name"] for row in agencies}
    default_operator = agencies[0]["agency_name"] if len(agencies) == 1 else None
    agency_zones = {row["agency_timezone"] for row in agencies}
    if len(agency_zones) != 1:
        raise ValueError("Feed phải có một múi giờ lịch chạy chung.")
    zone = ZoneInfo(agency_zones.pop())
    routes = {row["route_id"]: row for row in _rows(archive, "routes.txt", "route_id")}
    trips = {row["trip_id"]: row for row in _rows(archive, "trips.txt", "trip_id", "service_id", "route_id")}
    times_by_trip = defaultdict(list)
    relevant_ids = origin_ids | destination_ids
    for row in _rows(archive, "stop_times.txt", "trip_id", "stop_id", "stop_sequence",
                     "arrival_time", "departure_time"):
        if row["stop_id"] in relevant_ids:
            times_by_trip[row["trip_id"]].append(row)

    found = {"outbound": [], "inbound": []}
    searches = {
        "outbound": (origin, destination, origin_ids, destination_ids, departure_day),
        "inbound": (destination, origin, destination_ids, origin_ids, return_day),
    }
    for trip_id, rows in times_by_trip.items():
        rows.sort(key=lambda row: int(row["stop_sequence"]))
        trip = trips[trip_id]
        route = routes[trip["route_id"]]
        operator = operators.get(route.get("agency_id", ""), default_operator)
        if operator is None:
            raise ValueError("Không xác định được hãng của tuyến.")
        for direction, (start, end, boarding_ids, alighting_ids, boarding_day) in searches.items():
            for boarding, alighting in _legs(rows, boarding_ids, alighting_ids):
                departure = _seconds(boarding["departure_time"])
                arrival = _seconds(alighting["arrival_time"])
                if arrival <= departure:
                    raise ValueError(f"Giờ đi/đến không hợp lệ ở chuyến {trip_id}.")
                for day in _service_days(boarding_day, departure):
                    if not calendar.runs_on(trip["service_id"], day):
                        continue
                    # The schedule clock is measured from local noon minus 12 elapsed hours.
                    noon = datetime.combine(day, time(12), zone).astimezone(timezone.utc)
                    start_time = noon + timedelta(seconds=departure - 43200)
                    departure_at = start_time.astimezone(zone)
                    if departure_at.date() != boarding_day:
                        continue
                    arrival_at = (start_time + timedelta(seconds=arrival - departure)).astimezone(zone)
                    found[direction].append(TransportCandidate(
                        mode=feed.mode, origin=start, destination=end, source=source,
                        duration=TransportDuration(status="scheduled", minutes=(arrival - departure + 59) // 60),
                        schedule=ScheduledTrip(
                            operator=operator, trip_id=trip_id, service_date=day,
                            trip_number=trip.get("trip_short_name", "").strip() or None,
                            boarding_stop_id=boarding["stop_id"],
                            boarding_stop_name=stops[boarding["stop_id"]]["stop_name"],
                            alighting_stop_id=alighting["stop_id"],
                            alighting_stop_name=stops[alighting["stop_id"]]["stop_name"],
                            departure_at=departure_at, arrival_at=arrival_at,
                        ),
                    ))
    return found

#lookup_gtfs (hàm public, điều phối nhiều feed)
def lookup_gtfs(
    origin: str, destination: str, departure_day: date, return_day: date,
    *, feed_dir: Path = _FEED_DIR, feeds: tuple[GTFSFeed, ...] = DEFAULT_FEEDS,
) -> TransportResult:
    """Return scheduled trips for both boarding dates without network access."""
    result = TransportResult()
    dates: dict[TransportDirection, date] = {"outbound": departure_day, "inbound": return_day}
    searched: set[TransportDirection] = set()
    for feed in feeds:
        try:
            with (feed_dir / feed.filename).open("rb") as file:
                downloaded_at = datetime.fromtimestamp(os.fstat(file.fileno()).st_mtime, timezone.utc)
                data = file.read()
            source = GTFSSource(url=feed.url, downloaded_at=downloaded_at, sha256=hashlib.sha256(data).hexdigest())
            with ZipFile(io.BytesIO(data)) as archive:
                calendar = _read_calendar(archive)
                matches = _find_trips(feed, archive, source, calendar, origin, destination, departure_day, return_day)
        except FileNotFoundError:
            result.gtfs_errors[feed.key] = f"Thiếu file {feed.filename}."
            continue
        except _MissingStops as error:
            result.gtfs_errors[feed.key] = str(error)
            continue
        except (
            BadZipFile, OSError, ValueError, KeyError, csv.Error, zlib.error, RuntimeError, OverflowError,
        ) as error:
            result.gtfs_errors[feed.key] = f"Feed GTFS lỗi: {error or type(error).__name__}."
            continue

        outside = []
        for direction, day in dates.items():
            if matches[direction] or calendar.first_date <= day <= calendar.last_date:
                searched.add(direction)
                getattr(result, direction).extend(matches[direction])
            else:
                outside.append(f"{direction} {day.isoformat()}")
        if outside:
            result.gtfs_errors[feed.key] = f"Ngoài kỳ lịch: {', '.join(outside)}."

    for direction in dates:
        candidates = getattr(result, direction)
        candidates.sort(key=lambda item: item.schedule.departure_at.astimezone(timezone.utc))
        if not candidates:
            result.missing_reasons[direction] = (
                "Không tìm thấy chuyến trực tiếp." if direction in searched
                else "Chưa tra được lịch từ feed GTFS nào."
            )
    return result
