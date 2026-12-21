import hashlib
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from travel_planner.agents.gtfs import GTFSFeed, lookup_gtfs


FIXTURE_DIR = Path(__file__).parent / "fixtures" / "gtfs"
OUTBOUND = date(2027, 1, 2)
INBOUND = date(2027, 1, 4)
STOPS = {"bruxelles": ("BRU", "BRN"), "paris": ("PAR", "PAR2")}
RAIL = GTFSFeed("rail", "rail.zip", "https://example.com/rail", "train", STOPS)
BUS = GTFSFeed("bus", "bus.zip", "https://example.com/bus", "bus", STOPS)


class GTFSTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.feed_dir = Path(temp.name)

    def write_feed(self, feed, *, skip=(), overrides=None):
        path = self.feed_dir / feed.filename
        overrides = overrides or {}
        with ZipFile(path, "w") as archive:
            for file in sorted(FIXTURE_DIR.glob("*.txt")):
                if file.name not in skip:
                    archive.writestr(file.name, overrides.get(file.name, file.read_bytes()))
        return path

    def lookup(self, *, origin="Brussels", outbound=OUTBOUND, inbound=INBOUND, feeds=(RAIL,)):
        return lookup_gtfs(origin, "Paris", outbound, inbound, feed_dir=self.feed_dir, feeds=feeds)

    def test_both_directions_calendar_and_stop_permissions_for_each_feed(self):
        for feed in (RAIL, BUS):
            with self.subTest(feed=feed.key):
                path = self.write_feed(feed)
                result = self.lookup(feeds=(feed,))
                self.assertEqual(
                    [item.schedule.trip_id for item in result.outbound],
                    ["overnight", "regular", "second-station", "added"],
                )
                self.assertEqual([item.schedule.trip_id for item in result.inbound], ["reverse"])
                self.assertEqual(result.gtfs_errors, {})
                self.assertEqual(result.missing_reasons, {})
                _, regular, second_station, _ = result.outbound
                self.assertEqual(regular.schedule.boarding_stop_id, "BRU1")
                self.assertEqual(regular.schedule.alighting_stop_name, "Paris Nord")
                self.assertEqual(second_station.schedule.boarding_stop_id, "BRN")
                self.assertEqual(second_station.schedule.alighting_stop_id, "PAR2")
                self.assertEqual(regular.schedule.operator, "Fixture Transport")
                self.assertEqual(regular.mode, feed.mode)
                self.assertEqual(regular.duration.status, "scheduled")
                self.assertEqual(regular.duration.minutes, 82)
                self.assertEqual(regular.price.status, "unverified")
                self.assertEqual(regular.source.sha256, hashlib.sha256(path.read_bytes()).hexdigest())

    def test_boarding_day_can_differ_from_service_day(self):
        self.write_feed(RAIL)
        overnight = self.lookup().outbound[0].schedule
        self.assertEqual(overnight.service_date, date(2027, 1, 1))
        self.assertEqual(overnight.departure_at.isoformat(), "2027-01-02T00:15:00+01:00")
        self.assertEqual(overnight.arrival_at.isoformat(), "2027-01-02T03:45:00+01:00")
        self.assertEqual(self.lookup(outbound=date(2027, 1, 1)).outbound, [])

    def test_feed_can_have_only_calendar_dates(self):
        self.write_feed(RAIL, skip=("calendar.txt",))
        result = self.lookup()
        self.assertEqual([item.schedule.trip_id for item in result.outbound], ["added"])
        self.assertIn("Ngoài kỳ lịch", result.gtfs_errors["rail"])

    def test_in_range_without_trips_differs_from_outside_coverage(self):
        self.write_feed(RAIL)
        result = self.lookup(outbound=date(2027, 1, 3), inbound=date(2027, 1, 6))
        self.assertIn("Không tìm thấy chuyến", result.missing_reasons["outbound"])
        self.assertIn("Chưa tra được", result.missing_reasons["inbound"])
        self.assertIn("inbound 2027-01-06", result.gtfs_errors["rail"])

    def test_unmapped_city_is_reported_as_such(self):
        self.write_feed(RAIL)
        result = self.lookup(origin="Lyon")
        self.assertEqual(result.outbound, [])
        self.assertIn("Thiếu ánh xạ", result.gtfs_errors["rail"])

    def test_missing_or_corrupt_feed_does_not_hide_the_other(self):
        self.write_feed(RAIL)
        with self.subTest("missing ZIP"):
            result = self.lookup(feeds=(BUS, RAIL))
            self.assertEqual(len(result.outbound), 4)
            self.assertIn("Thiếu file", result.gtfs_errors["bus"])
        with self.subTest("corrupt ZIP"):
            (self.feed_dir / BUS.filename).write_bytes(b"not a zip")
            result = self.lookup(feeds=(BUS, RAIL))
            self.assertEqual(len(result.inbound), 1)
            self.assertIn("Feed GTFS lỗi", result.gtfs_errors["bus"])
        with self.subTest("invalid table"):
            self.write_feed(BUS, overrides={"trips.txt": "trip_id\nwrong\n"})
            result = self.lookup(feeds=(RAIL, BUS))
            self.assertEqual(len(result.outbound), 4)
            self.assertIn("thiếu cột", result.gtfs_errors["bus"])
