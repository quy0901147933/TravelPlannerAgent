from datetime import date
from decimal import Decimal
import unittest

from playwright.sync_api import sync_playwright

from travel_planner.browser.eurostar import EurostarSearch, read_eurostar_results


def card(direction, timing, price, *, disabled=False, label="Eurostar Standard, Direct"):
    region = f"search-results-{direction}"
    aria_disabled = str(disabled).lower()
    return f"""
        <article data-testid="{region}-item">
          <div id="train-timing-{timing}">Votre voyage</div>
          <button data-testid="{region}-tab" aria-disabled="{aria_disabled}">
            <span data-testid="{region}-journey-price">{price}</span>
            par adulte {label}
          </button>
          <button data-testid="{region}-tab">175 € par adulte Eurostar Premier, Direct</button>
        </article>"""


def render(direction, cards, *, adults=2, suffix=""):
    cities = "BruxellesParis" if direction == "outbound" else "ParisBruxelles"
    return f"""
        <p>Bruxelles-Midi</p><p>Paris Gare du Nord</p><p>{adults} adultes</p>
        <h1 data-testid="journey-direction-header">{cities}{suffix}</h1>
        <main data-testid="search-results-{direction}">{cards}</main>
    """


class EurostarBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        playwright = sync_playwright().start()
        cls.addClassCleanup(playwright.stop)
        cls.browser = playwright.chromium.launch()
        cls.addClassCleanup(cls.browser.close)

    def setUp(self):
        self.search = EurostarSearch(date(2027, 1, 7), date(2027, 1, 9))
        self.context = self.browser.new_context()
        self.addCleanup(self.context.close)
        self.page = self.context.new_page()

    def open(self, url, markup):
        def serve(route):
            if route.request.url == url:
                route.fulfill(status=200, content_type="text/html; charset=utf-8", body=markup)
            else:
                route.abort()
        self.page.route("**/*", serve)
        self.page.goto(url)
        self.page.unroute("**/*", serve)

    def test_round_trip_standard_prices_stay_with_their_own_cards(self):
        trip_cards = (
            card("outbound", "9300-2027-01-07-06:03-07:35", "35 €")
            + card("outbound", "9400-2027-01-07-06:03-07:35", "49,50 €")
        )
        self.open(self.search.address(), render("outbound", trip_cards))
        outward = read_eurostar_results(self.page, search=self.search, direction="outbound")
        self.assertEqual(outward.status, "results")
        self.assertEqual(
            [(offer.details.trip_id, offer.validation.quote.amount) for offer in outward.offers],
            [("9300", Decimal("35.00")), ("9400", Decimal("49.50"))],
        )
        self.assertEqual(outward.offers[0].validation.checks["fees"], "unverified")

        url = f"{self.search.address()}&direction=inbound"
        markup = render("inbound", card("inbound", "9311-2027-01-09-07:55-09:17", "59 €"),
                        suffix="<span>(voyage retour)</span>")
        self.open(url, markup)
        inward = read_eurostar_results(self.page, search=self.search, direction="inbound")
        self.assertEqual(inward.status, "results")
        returned = inward.offers[0]
        self.assertEqual(returned.details.origin_station, "Paris Gare du Nord")
        self.assertEqual(returned.details.destination_station, "Bruxelles-Midi")
        self.assertEqual(returned.validation.quote.amount, Decimal("59.00"))
        self.assertEqual(returned.validation.quote.unit, "per_adult")
        self.assertEqual(returned.validation.checks["trip"], "verified")

    def test_wrong_party_direction_and_stale_departure_are_read_errors(self):
        valid_card = card("outbound", "9300-2027-01-07-06:03-07:35", "35 €")
        wrong_date = card("outbound", "9300-2027-01-08-06:03-07:35", "35 €")
        cases = (
            (self.search.address(), render("outbound", valid_card, adults=3), "outbound"),
            (self.search.address(), render("outbound", valid_card), "inbound"),
            (self.search.address(), render("outbound", wrong_date), "outbound"),
            (self.search.address(), render("outbound", valid_card, suffix=" (voyage retour)"), "outbound"),
            (f"{self.search.address()}&adult=2", render("outbound", valid_card), "outbound"),
        )
        for url, markup, direction in cases:
            with self.subTest(url=url, direction=direction, markup=markup):
                self.open(url, markup)
                result = read_eurostar_results(self.page, search=self.search, direction=direction)
                self.assertEqual(result.status, "read_error")

    def test_empty_sold_out_and_disabled_are_distinct(self):
        timing = "9300-2027-01-07-06:03-07:35"
        cases = {
            "no_trips": "Aucun train disponible",
            "sold_out": card("outbound", timing, "", disabled=True, label="Eurostar Standard, Direct, complet"),
            "read_error": card("outbound", timing, "", disabled=True),
        }
        for status, content in cases.items():
            with self.subTest(status=status):
                self.open(self.search.address(), render("outbound", content))
                result = read_eurostar_results(self.page, search=self.search, direction="outbound")
                self.assertEqual(result.status, status)
