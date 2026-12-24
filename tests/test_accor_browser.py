from dataclasses import FrozenInstanceError
from datetime import date, datetime, timezone
import unittest

from travel_planner.browser.accor import (
    ACCOR_ORIGIN_RULE,
    ACCOR_PROVIDER,
    AccorHotelRef,
    AccorSearchRequest,
    build_accor_search,
    extract_accor_hotel,
    parse_accor_booking_url,
    replay_accor_search,
)
from travel_planner.browser.policy import BrowserPolicy, check_url_allowed
from travel_planner.research_models import ResearchResult, ResearchSource, StayCandidate

B01_PROPERTY_URL = "https://all.accor.com/hotel/1937/index.en.shtml"
B01_BOOKING_URL = (
    "https://all.accor.com/booking/en/accor/hotel/1937"
    "?dateIn=2026-12-23&nights=2&compositions=2"
    "&stayplus=false&snu=false&accessibleRooms=false"
    "&hideWDR=false&productCode=null&hideHotelDetails=true"
)


class AccorBrowserAdapterTests(unittest.TestCase):
    def test_builds_exact_b01_booking_url_from_spec_property_url(self) -> None:
        req = build_accor_search(
            B01_PROPERTY_URL,
            check_in=date(2026, 12, 23),
            check_out=date(2026, 12, 25),
            adults=2,
            rooms=1,
        )
        self.assertIsInstance(req, AccorSearchRequest)
        self.assertEqual(req.provider, ACCOR_PROVIDER)
        self.assertEqual(req.hotel_id, "1937")
        self.assertEqual(req.locale, "en")
        self.assertEqual(req.nights, 2)
        self.assertEqual(req.adults, 2)
        self.assertEqual(req.rooms, 1)
        self.assertEqual(req.property_url, B01_PROPERTY_URL)
        self.assertEqual(req.booking_url, B01_BOOKING_URL)
        self.assertFalse(req.dom_state_verified)

        policy = BrowserPolicy(allowed_origins=(ACCOR_ORIGIN_RULE,))
        self.assertTrue(check_url_allowed(req.booking_url, policy).allowed)
        self.assertTrue(check_url_allowed(req.property_url, policy).allowed)
        self.assertFalse(
            check_url_allowed("https://www.all.accor.com/hotel/1937/index.en.shtml", policy).allowed
        )

    def test_replays_two_nights_from_a_research_candidate(self) -> None:
        research = ResearchResult(stays=[StayCandidate(
            name="ibis Paris Gare de Lyon Ledru Rollin",
            source=ResearchSource(
                source_id="fixture", url=B01_PROPERTY_URL,
                searched_at=datetime(2026, 12, 22, tzinfo=timezone.utc),
            ),
        )])
        initial = build_accor_search(
            str(research.stays[0].source.url),
            check_in=date(2027, 1, 7), check_out=date(2027, 1, 9),
        )
        replay = replay_accor_search(
            initial, check_in=date(2027, 1, 14), check_out=date(2027, 1, 16),
        )
        self.assertEqual((replay.hotel_id, replay.nights, replay.adults, replay.rooms), ("1937", 2, 2, 1))
        self.assertEqual(replay.check_in, date(2027, 1, 14))
        self.assertFalse(replay.dom_state_verified)

    def test_strips_tokens_and_supports_alphanumeric_rid_and_booking_path(self) -> None:
        tokenized = (
            "https://all.accor.com/booking/en/accor/hotel/1937"
            "?dateIn=2026-12-23&nights=2&compositions=2"
            "&token=SECRET_SESSION_TOKEN&jwt=EYJ_FAKE&utm_source=research"
        )
        parsed = parse_accor_booking_url(tokenized)
        self.assertEqual(parsed.booking_url, B01_BOOKING_URL)
        self.assertNotIn("SECRET_SESSION_TOKEN", parsed.booking_url)
        self.assertNotIn("EYJ_FAKE", parsed.booking_url)
        self.assertNotIn("token=", parsed.booking_url)

        ref = extract_accor_hotel("https://all.accor.com/hotel/a0f4/index.fr.shtml?token=XYZ")
        self.assertEqual(
            ref,
            AccorHotelRef(
                provider="accor",
                hotel_id="A0F4",
                locale="fr",
                property_url="https://all.accor.com/hotel/A0F4/index.fr.shtml",
            ),
        )

    def test_replay_changes_dates_while_preserving_hotel_id_guests_and_rooms(self) -> None:
        initial = build_accor_search(
            B01_PROPERTY_URL,
            check_in=date(2026, 12, 23),
            check_out=date(2026, 12, 25),
            adults=2,
            rooms=1,
        )
        replayed = replay_accor_search(
            initial,
            check_in=date(2027, 1, 10),
            check_out=date(2027, 1, 13),
        )
        self.assertEqual(replayed.hotel_id, "1937")
        self.assertEqual(replayed.adults, 2)
        self.assertEqual(replayed.rooms, 1)
        self.assertEqual(replayed.nights, 3)
        self.assertEqual(replayed.check_in, date(2027, 1, 10))
        self.assertEqual(replayed.check_out, date(2027, 1, 13))
        self.assertIn("dateIn=2027-01-10&nights=3&compositions=2", replayed.booking_url)
        self.assertFalse(replayed.dom_state_verified)

        tokenized_3_adults = (
            "https://all.accor.com/booking/fr/accor/hotel/1937"
            "?dateIn=2026-12-23&nights=2&compositions=3&token=LEAK_ME"
        )
        replayed_from_url = replay_accor_search(
            tokenized_3_adults,
            check_in=date(2027, 2, 1),
            check_out=date(2027, 2, 4),
        )
        self.assertEqual(replayed_from_url.hotel_id, "1937")
        self.assertEqual(replayed_from_url.locale, "fr")
        self.assertEqual(replayed_from_url.adults, 3)
        self.assertEqual(replayed_from_url.rooms, 1)
        self.assertEqual(replayed_from_url.nights, 3)
        self.assertNotIn("LEAK_ME", replayed_from_url.booking_url)
        self.assertTrue(
            replayed_from_url.booking_url.startswith(
                "https://all.accor.com/booking/fr/accor/hotel/1937?dateIn=2027-02-01&nights=3&compositions=3"
            )
        )

    def test_rejects_disallowed_domains_schemes_ports_userinfo_fragments_and_redirects(self) -> None:
        bad_urls = (
            "http://all.accor.com/hotel/1937/index.en.shtml",
            "https://www.all.accor.com/hotel/1937/index.en.shtml",
            "https://booking.all.accor.com/hotel/1937/index.en.shtml",
            "https://accor.com/hotel/1937/index.en.shtml",
            "https://evil-accor.com/hotel/1937/index.en.shtml",
            "https://all.accor.com:8443/hotel/1937/index.en.shtml",
            "https://user:pass@all.accor.com/hotel/1937/index.en.shtml",
            "https://all.accor.com@evil.invalid/hotel/1937/index.en.shtml",
            "https://all.accor.com/hotel/1937/index.en.shtml#rooms",
            "https://all.accor.com/hotel/1937/index.en.shtml#",
            "https://all.accor.com/hotel/1937/index.en.shtml?redirect=https://evil.invalid",
            "https://all.accor.com/hotel/1937/index.en.shtml?next=//evil.invalid/steal",
            "https://all.accor.com/hotel/1937/index.en.shtml?ref=https://evil.invalid/a",
            "https://all.accor.com/hotel/1937/index.en.shtml?ref=https%3A%2F%2Fevil.invalid",
            "javascript:alert(1)",
        )
        for bad_url in bad_urls:
            with self.subTest(url=bad_url):
                with self.assertRaises(ValueError):
                    extract_accor_hotel(bad_url)

    def test_rejects_invalid_paths_dates_and_party_sizes(self) -> None:
        bad_paths = (
            "https://all.accor.com/",
            "https://all.accor.com/hotel/lyon/index.en.shtml",
            "https://all.accor.com/hotel/paris/index.en.shtml",
            "https://all.accor.com/hotel/1937/reviews.en.shtml",
            "https://all.accor.com/hotel/1937/../1938/index.en.shtml",
            "https://all.accor.com/hotel/%31937/index.en.shtml",
            "https://all.accor.com/booking/en/other/hotel/1937",
            "https://all.accor.com/hotel/1937/index.en.shtml;jsessionid=1",
        )
        for bad_path in bad_paths:
            with self.subTest(path=bad_path):
                with self.assertRaises(ValueError):
                    extract_accor_hotel(bad_path)

        bad_stays = (
            (date(2026, 12, 23), date(2026, 12, 23), 2, 1),
            (date(2026, 12, 25), date(2026, 12, 23), 2, 1),
            (datetime(2026, 12, 23, 10, 0), date(2026, 12, 25), 2, 1),
            (date(2026, 12, 23), date(2026, 12, 25), 0, 1),
            (date(2026, 12, 23), date(2026, 12, 25), -2, 1),
            (date(2026, 12, 23), date(2026, 12, 25), True, 1),
            (date(2026, 12, 23), date(2026, 12, 25), 2, 0),
            (date(2026, 12, 23), date(2026, 12, 25), 2, 2),
            (date(2026, 12, 23), date(2026, 12, 25), 2, True),
        )
        for check_in, check_out, adults, rooms in bad_stays:
            with self.subTest(check_in=check_in, check_out=check_out, adults=adults, rooms=rooms):
                with self.assertRaises(ValueError):
                    build_accor_search(
                        B01_PROPERTY_URL,
                        check_in=check_in,  # type: ignore[arg-type]
                        check_out=check_out,
                        adults=adults,  # type: ignore[arg-type]
                        rooms=rooms,  # type: ignore[arg-type]
                    )

        with self.assertRaises(ValueError):
            parse_accor_booking_url(B01_PROPERTY_URL)
        with self.assertRaises(ValueError):
            parse_accor_booking_url(
                "https://all.accor.com/booking/en/accor/hotel/1937?dateIn=2026-12-23&nights=2&compositions=2,2"
            )

        with self.assertRaisesRegex(ValueError, "Check-out is outside"):
            parse_accor_booking_url(
                "https://all.accor.com/booking/en/accor/hotel/1937?dateIn=9999-12-31&nights=2&compositions=2"
            )

        req = build_accor_search(
            B01_PROPERTY_URL,
            check_in=date(2026, 12, 23),
            check_out=date(2026, 12, 25),
        )
        with self.assertRaises(FrozenInstanceError):
            req.hotel_id = "9999"  # type: ignore[misc]
