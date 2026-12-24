from datetime import date
import unittest
from unittest.mock import Mock

from travel_planner.browser.blablacar import classify_bla_bus_panel, read_blabla_bus_results

DAY = date(2026, 12, 27)
GOAL = dict(origin="Bruxelles", destination="Paris", departure=DAY, adults=2)


def card(trip, price, *, label="Bruxelles Gare du Midi → Paris Bercy-Seine", sold_out=False):
    return {
        "href": f"/trip?id={trip}%7C{DAY}%7C{DAY}%7CZYR%7CXPB&pro_partner_id=OUIBUS&requested_seats=2",
        "label": label,
        "price": price,
        "sold_out": sold_out,
    }


class TestBlaBlaCarResults(unittest.TestCase):
    def test_keeps_prices_bound_to_trip_and_excludes_other_city(self):
        cards = [
            card(50326, "39\n,98\n€"),
            card(50320, "49,98 €"),
            card(1610, "69,98 €", label="Anvers → Paris"),
        ]
        result = classify_bla_bus_panel(cards, panel_text="", link_count=3, **GOAL)
        self.assertEqual(result.status, "results")
        self.assertEqual([(o.trip_id, o.party_price_cents) for o in result.offers],
                         [("50326", 3998), ("50320", 4998)])

    def test_distinguishes_sold_out_empty_and_read_error(self):
        sold = [card(50326, "", sold_out=True)]
        self.assertEqual(classify_bla_bus_panel(sold, panel_text="", link_count=1, **GOAL).status, "sold_out")
        self.assertEqual(classify_bla_bus_panel([], panel_text="Aucun trajet trouvé", link_count=0, **GOAL).status,
                         "no_trips")
        self.assertEqual(classify_bla_bus_panel([], panel_text="", link_count=0, **GOAL).status, "read_error")
        self.assertEqual(classify_bla_bus_panel([], panel_text="Aucun trajet trouvé", link_count=2, **GOAL).status,
                         "read_error")

    def test_read_requires_matching_party_and_waited_results(self):
        page = Mock(url=(
            "https://www.blablacar.fr/search?fn=Bruxelles&tn=Paris&db=2026-12-27"
            "&seats=2&transport_type=BUS&p0%5Bac%5D=adult&p1%5Bac%5D=adult"
        ))
        page.evaluate.return_value = {"busy": True}
        self.assertEqual(read_blabla_bus_results(page, **GOAL).status, "read_error")
        self.assertEqual(read_blabla_bus_results(page, **(GOAL | {"adults": 1})).status, "read_error")
        self.assertEqual(page.evaluate.call_count, 1)

    def test_reads_real_card_structure_in_chromium_with_network_blocked(self):
        from playwright.sync_api import sync_playwright

        html = """
        <section id="content-BUS">
          <div>
            <a href="/trip?id=50326%7C2026-12-27%7C2026-12-27%7CZYR%7CXPB&amp;pro_partner_id=OUIBUS&amp;requested_seats=2">
              06:40 Bruxelles Gare du Midi 10:30 Paris Bercy-Seine
            </a>
            <div id="pricing-1">39,98 €</div>
            <span>Bientôt complet</span>
          </div>
          <div>
            <a href="/trip?id=50320%7C2026-12-27%7C2026-12-27%7CZYR%7CXPB&amp;pro_partner_id=OUIBUS&amp;requested_seats=2">
              07:20 Bruxelles Gare du Midi 11:25 Paris Bercy-Seine
            </a>
            <div id="pricing-2">49,98 €</div>
          </div>
        </section>"""
        with sync_playwright() as pw, pw.chromium.launch(headless=True) as browser:
            context = browser.new_context(service_workers="block")
            context.route("**/*", lambda route: route.abort())
            url = (
                "https://www.blablacar.fr/search?fn=Bruxelles&tn=Paris&db=2026-12-27"
                "&seats=2&transport_type=BUS&p0%5Bac%5D=adult&p1%5Bac%5D=adult"
            )
            context.route(url, lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=html))
            page = context.new_page()
            page.goto(url)
            result = read_blabla_bus_results(page, **GOAL)
        self.assertEqual(result.status, "results")
        self.assertEqual([(o.trip_id, o.party_price_cents, o.availability) for o in result.offers],
                         [("50326", 3998, "listed"), ("50320", 4998, "listed")])


class TestBlaBlaCarB19Results(unittest.TestCase):
    def test_distinguishes_no_matching_carrier_and_filters_transfers(self):
        from travel_planner.browser.blablacar import (
            classify_blablacar_b19_panel,
            pick_blablacar_ouibus_offer,
        )

        busfor_only = [
            {
                "href": f"/trip?id=999%7C{DAY}%7C{DAY}%7CZYR%7CXPB&pro_partner_id=BUSFOR&requested_seats=2",
                "label": "08:00 Bruxelles → 12:00 Paris",
                "card_text": "08:00 Bruxelles Gare du Midi 12:00 Paris Bercy-Seine",
                "price": "29,98 €",
                "sold_out": False,
            }
        ]
        res = classify_blablacar_b19_panel(busfor_only, panel_text="", link_count=1, **GOAL)
        self.assertEqual(res.status, "no_matching_carrier")
        self.assertEqual(res.seen_other_cards, 1)

        mixed = busfor_only + [
            {
                "href": f"/trip?id=50326%7C{DAY}%7C{DAY}%7CZYR%7CXPB&pro_partner_id=OUIBUS&requested_seats=2",
                "label": "06:40 Bruxelles → 10:30 Paris",
                "card_text": "06:40 Bruxelles Gare du Midi 10:30 Paris Bercy-Seine Correspondance",
                "price": "19,98 €",
                "sold_out": False,
            },
            {
                "href": f"/trip?id=50320%7C{DAY}%7C{DAY}%7CZYR%7CXPB&pro_partner_id=OUIBUS&requested_seats=2",
                "label": "07:20 Bruxelles → 11:25 Paris",
                "card_text": "07:20 Bruxelles Gare du Midi 11:25 Paris Bercy-Seine",
                "price": "49,98 €",
                "sold_out": False,
            },
            {
                "href": f"/trip?id=50321%7C{DAY}%7C{DAY}%7CZYR%7CXPB&pro_partner_id=OUIBUS&requested_seats=2",
                "label": "06:30 Bruxelles → 10:25 Paris",
                "card_text": "06:30 Bruxelles Gare du Midi 10:25 Paris Bercy-Seine",
                "price": "49,98 €",
                "sold_out": False,
            },
        ]
        res2 = classify_blablacar_b19_panel(mixed, panel_text="", link_count=4, **GOAL)
        self.assertEqual(res2.status, "results")
        self.assertEqual(len(res2.offers), 2)
        picked = pick_blablacar_ouibus_offer(res2.offers)
        self.assertIsNotNone(picked)
        # Same price: tie-break by earlier departure time (06:30 < 07:20)
        self.assertEqual(picked.trip_id, "50321")

    def test_trip_detail_parser_checks_station_order_and_fees(self):
        from decimal import Decimal
        from travel_planner.browser.blablacar import parse_blablacar_trip_detail

        payload = {
            "url": (
                "https://www.blablacar.fr/trip?source=PRO_PARTNER"
                "&id=50326%7C2026-12-27%7C2026-12-27%7CZYR%7CXPB"
                "&pro_partner_id=OUIBUS&requested_seats=2"
            ),
            "price_text": "2 passagers\n39,98 €",
            "cta_text": "Réserver",
            "cancel_text": "Échangeable et remboursable sous forme de bon d'achat. Des frais peuvent s’appliquer.",
            "body_text": (
                "Détails du trajet\n"
                "06:40\nBruxelles\nGare du Midi\n"
                "10:30\nParis\nGare Routière Bercy-Seine\n"
                "2 passagers\n39,98 €\n"
                "BlaBlaCar Bus\n"
            ),
        }
        detail = parse_blablacar_trip_detail(
            payload,
            expected_origin="Bruxelles",
            expected_destination="Paris",
            expected_departure=DAY,
        )
        self.assertIsNotNone(detail)
        self.assertEqual(detail.carrier, "BlaBlaCar Bus")
        self.assertEqual(detail.trip_id, "50326")
        self.assertEqual(detail.adults, 2)
        self.assertEqual(detail.party_total, Decimal("39.98"))
        self.assertIsNone(detail.fee_included)
        self.assertTrue(detail.station_order_valid)
        self.assertTrue(detail.stopped_before_booking)
        self.assertEqual(detail.availability, "available")

        reversed_detail = parse_blablacar_trip_detail(
            payload,
            expected_origin="Paris",
            expected_destination="Bruxelles",
            expected_departure=DAY,
        )
        self.assertIsNotNone(reversed_detail)
        self.assertFalse(reversed_detail.station_order_valid)

    def test_two_part_busfor_id_returns_no_matching_carrier(self):
        from travel_planner.browser.blablacar import classify_blablacar_b19_panel

        busfor_cards = [
            {
                "href": (
                    "/trip?source=PRO_PARTNER"
                    "&id=2027-01-07%7CNDBkZTYyODctODY0Ni0xMWU2%3D"
                    "&pro_partner_id=BUSFOR&requested_seats=2"
                ),
                "label": "00:45 Bruxelles Bd. Roi Albert II 33 05:30 Paris Quai de Bercy 210",
                "card_text": "00:45 Bruxelles 05:30 Paris 22,37 €",
                "price": "22,37 €",
                "sold_out": False,
            }
        ]
        res = classify_blablacar_b19_panel(busfor_cards, panel_text="", link_count=1, **GOAL)
        self.assertEqual(res.status, "no_matching_carrier")
        self.assertEqual(res.seen_other_cards, 1)

    def test_trip_detail_extracts_time_across_duration_and_rejects_wrong_city_title(self):
        from datetime import time
        from travel_planner.browser.blablacar import parse_blablacar_trip_detail

        payload_duration = {
            "url": (
                "https://www.blablacar.fr/trip?source=PRO_PARTNER"
                "&id=50326%7C2026-12-27%7C2026-12-27%7CZYR%7CXPB"
                "&pro_partner_id=OUIBUS&requested_seats=2"
            ),
            "title": "Trajet de Bruxelles - Gare du Midi à Paris le Dimanche 27 décembre | BlaBlaCar",
            "price_text": "2 passagers\n39,98 €",
            "cta_text": "Réserver",
            "cancel_text": "",
            "body_text": (
                "06:40\n4h05\nBruxelles\nGare du Midi\n"
                "10:45\nParis\nGare Routière Bercy-Seine\n"
                "BlaBlaCar Bus\n"
            ),
        }
        detail = parse_blablacar_trip_detail(
            payload_duration,
            expected_origin="Bruxelles",
            expected_destination="Paris",
            expected_departure=DAY,
        )
        self.assertIsNotNone(detail)
        self.assertEqual(detail.departure_time, time(6, 40))
        self.assertTrue(detail.station_order_valid)

        payload_anvers = dict(
            payload_duration,
            title="Trajet de Anvers - Rooseveltplaats à Paris le Dimanche 27 décembre | BlaBlaCar",
        )
        bad_city = parse_blablacar_trip_detail(
            payload_anvers,
            expected_origin="Bruxelles",
            expected_destination="Paris",
            expected_departure=DAY,
        )
        self.assertIsNotNone(bad_city)
        self.assertFalse(bad_city.station_order_valid)

    def test_excludes_airport_stops_from_city_center_search(self):
        from travel_planner.browser.blablacar import classify_blablacar_b19_panel

        airport_cards = [
            {
                "href": f"/trip?id=98083%7C{DAY}%7C{DAY}%7CZYR%7CORY&pro_partner_id=OUIBUS&requested_seats=2",
                "label": "09:50 Bruxelles Gare du Midi 14:55 Aéroport Paris-Orly",
                "card_text": "09:50 Bruxelles Gare du Midi 14:55 Aéroport Paris-Orly 39,98 €",
                "price": "39,98 €",
                "sold_out": False,
            }
        ]
        res = classify_blablacar_b19_panel(airport_cards, panel_text="", link_count=1, **GOAL)
        self.assertEqual(res.status, "no_matching_carrier")
        self.assertEqual(res.seen_other_cards, 1)
