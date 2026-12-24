from datetime import date, datetime, time, timezone
import unittest

from playwright.sync_api import sync_playwright

from travel_planner.browser.link_verification import verify_reopen
from travel_planner.browser.validation import OfferQuote, TicketDetails, validate_ticket
from travel_planner.research_models import ResearchSource


class BrowserLinkVerificationTests(unittest.TestCase):
    def test_booking_tab_and_search_in_distinct_browser_contexts(self):
        ticket = TicketDetails(
            carrier="BlaBlaCar Bus",
            departure=date(2027, 1, 7),
            origin_station="Bruxelles Gare du Midi",
            destination_station="Paris Bercy",
            departure_time=time(10, 30),
            adults=2,
        )
        address = "https://example.invalid/fixture"
        quote = OfferQuote(source=ResearchSource(
            source_id="fixture", url=address, searched_at=datetime.now(timezone.utc),
        ))
        full_report = validate_ticket(ticket, ticket, quote)

        def read_fixture(page, mode):
            shown = page.locator("#result").inner_text()
            if mode == "general":
                observed = TicketDetails()
            else:
                observed = ticket.model_copy(update={"adults": int(shown) if shown else None})
            return validate_ticket(ticket, observed, quote)

        def open_and_check(page, mode):
            # Fulfil the only request in memory. Every other request is aborted.
            def route_fixture(route):
                if route.request.url == address:
                    route.fulfill(
                        status=200, content_type="text/html",
                        body=(
                            '<div id="result"></div><script>'
                            'document.getElementById("result").textContent = '
                            f'"{mode}" === "public" || localStorage.getItem("adults") === "2"'
                            ' ? "2" : "";</script>'
                        ),
                    )
                else:
                    route.abort()

            self.assertEqual(page.context.cookies(), [])
            page.context.route("**/*", route_fixture)
            page.goto(address)
            return read_fixture(page, mode)

        with sync_playwright() as pw, pw.chromium.launch() as browser, browser.new_context() as old:
            original = old.new_page()
            open_and_check(original, "public")
            original.evaluate('localStorage.setItem("adults", "2")')
            original_report = open_and_check(original, "session")
            self.assertEqual(original_report.checks["adults"], "verified")
            self.assertEqual(len(browser.contexts), 1)

            def verify(mode, reselectable_fields=frozenset()):
                return verify_reopen(
                    browser, target="ticket",
                    open_and_check=lambda page: open_and_check(page, mode),
                    reselectable_fields=reselectable_fields,
                    original_page=original,
                    check_original=lambda page: read_fixture(page, "session"),
                )

            self.assertEqual(verify("public").label, "Đặt vé")
            self.assertEqual(verify("session").label, "Tiếp tục trong tab đang mở")
            original.locator("#result").evaluate('(node) => { node.textContent = "1" }')
            self.assertEqual(verify("session").label, "Tra cứu")
            original.close()
            self.assertEqual(verify("general").label, "Tra cứu")
            self.assertEqual(verify("session").label, "Tra cứu")
            conditional = verify("session", frozenset({"adults"}))
            self.assertEqual(conditional.label, "Đặt vé")
            self.assertEqual(conditional.reselection, ("số người lớn",))
            self.assertEqual(len(browser.contexts), 1)
