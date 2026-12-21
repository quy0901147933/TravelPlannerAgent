from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, build_opener

from playwright.sync_api import sync_playwright

from travel_planner.browser.contracts import BrowserAction
from travel_planner.browser.observe import observe_html
from travel_planner.browser.policy import (
    CODE_ACTION_KIND_NOT_ALLOWED,
    CODE_ALLOWED,
    CODE_CONTROLLER_NOT_ACTIVE,
    CODE_DISABLED_ELEMENT,
    CODE_DOMAIN_NOT_ALLOWED,
    CODE_ELEMENT_ROLE_MISMATCH,
    CODE_FIELD_NOT_ALLOWED,
    CODE_PAYMENT_ELEMENT,
    CODE_REDIRECT_LIMIT_EXCEEDED,
    CODE_REDIRECT_NOT_ALLOWED,
    CODE_SCHEME_NOT_ALLOWED,
    CODE_SENSITIVE_ELEMENT,
    CODE_STALE_SNAPSHOT,
    CODE_UNKNOWN_ELEMENT,
    CODE_UNKNOWN_TAB,
    CODE_URL_INVALID,
    BrowserPolicy,
    ElementTargetMeta,
    OriginRule,
    RedirectHopResponse,
    check_redirect_chain,
    check_url_allowed,
    evaluate_action,
    preflight_navigate_with_policy,
)

FIXTURE_DIR = Path(__file__).resolve().parent / "fixtures" / "browser"
SEARCH_HTML_PATH = FIXTURE_DIR / "search.html"
ADVERSARIAL_HTML_PATH = FIXTURE_DIR / "adversarial.html"


class _NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _http_fetch_single_hop(url: str) -> RedirectHopResponse:
    opener = build_opener(_NoRedirectHandler())
    try:
        with opener.open(url, timeout=5) as resp:
            return RedirectHopResponse(
                status=resp.status,
                headers=dict(resp.headers.items()),
                body=resp.read(),
            )
    except HTTPError as err:
        return RedirectHopResponse(
            status=err.code,
            headers=dict(err.headers.items()),
            body=err.read(),
        )


def _start_redirect_servers():
    search_bytes = SEARCH_HTML_PATH.read_bytes()
    forbidden_requests: list[str] = []
    allowed_requests: list[str] = []

    class ForbiddenHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            forbidden_requests.append(self.path)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write(b"FORBIDDEN")

        def log_message(self, format: str, *args: object) -> None:
            return

    forbidden_server = ThreadingHTTPServer(("127.0.0.1", 0), ForbiddenHandler)
    forbidden_port = forbidden_server.server_address[1]
    forbidden_url = f"http://127.0.0.1:{forbidden_port}"

    class AllowedHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            allowed_requests.append(self.path)
            if self.path == "/r1":
                self.send_response(302)
                self.send_header("Location", f"{forbidden_url}/steal")
                self.end_headers()
                return
            if self.path == "/hop1":
                self.send_response(302)
                self.send_header("Location", "/hop2")
                self.end_headers()
                return
            if self.path == "/hop2":
                self.send_response(302)
                self.send_header("Location", f"{forbidden_url}/final")
                self.end_headers()
                return
            if self.path == "/old":
                self.send_response(302)
                self.send_header("Location", "/search.html")
                self.end_headers()
                return
            if self.path == "/loop":
                self.send_response(302)
                self.send_header("Location", "/loop")
                self.end_headers()
                return
            if self.path == "/search.html":
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(search_bytes)
                return
            self.send_response(404)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:
            return

    allowed_server = ThreadingHTTPServer(("127.0.0.1", 0), AllowedHandler)
    allowed_port = allowed_server.server_address[1]
    allowed_url = f"http://127.0.0.1:{allowed_port}"

    for srv in (allowed_server, forbidden_server):
        threading.Thread(target=srv.serve_forever, daemon=True).start()

    return (
        allowed_server,
        forbidden_server,
        allowed_url,
        allowed_port,
        forbidden_url,
        forbidden_port,
        allowed_requests,
        forbidden_requests,
    )


class BrowserPolicyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.search_html = SEARCH_HTML_PATH.read_text(encoding="utf-8")
        self.adv_html = ADVERSARIAL_HTML_PATH.read_text(encoding="utf-8")
        self.base_url = "https://www.blablacar.fr"
        self.search_bundle = observe_html(
            self.search_html,
            url=f"{self.base_url}/search",
            tab_id="tab-1",
            snapshot_id="snap-1",
        )
        self.adv_bundle = observe_html(
            self.adv_html,
            url=f"{self.base_url}/adversarial",
            tab_id="tab-1",
            snapshot_id="snap-1",
        )
        self.policy = BrowserPolicy(
            allowed_origins=(
                OriginRule(scheme="https", host="blablacar.fr", allow_subdomains=True),
            ),
            allowed_tab_ids=frozenset({"tab-1"}),
            allowed_fill_labels=frozenset({"Điểm đi", "Điểm đến", "Ngày đi", "Ngày về", "Người lớn"}),
            allowed_click_labels=frozenset({"Chỉ chuyến thẳng", "Tìm chuyến", "Chọn chuyến"}),
            max_redirects=3,
        )

    def _element_id_by_label(self, bundle, label: str, *, role: str | None = None) -> str:
        for el in bundle.observation.elements:
            if el.label == label and (role is None or el.role == role):
                return el.element_id
        raise AssertionError(f"Element not found: {label} (role={role})")

    def test_empty_policy_denies_by_default(self) -> None:
        empty = BrowserPolicy()
        for action in (
            BrowserAction("tab-1", "snap-1", "navigate", url=f"{self.base_url}/search"),
            BrowserAction("tab-1", "snap-1", "click", element_id="el-1"),
            BrowserAction("tab-1", "snap-1", "fill", element_id="el-1", value="Paris"),
        ):
            with self.subTest(kind=action.kind):
                decision = evaluate_action(
                    action,
                    policy=empty,
                    active_snapshot_id="snap-1",
                    current_url=f"{self.base_url}/search",
                    targets=self.search_bundle.targets,
                )
                self.assertFalse(decision.allowed)

    def test_allows_valid_search_actions(self) -> None:
        origin_id = self._element_id_by_label(self.search_bundle, "Điểm đi")
        adults_id = self._element_id_by_label(self.search_bundle, "Người lớn")
        direct_id = self._element_id_by_label(self.search_bundle, "Chỉ chuyến thẳng")
        submit_id = self._element_id_by_label(self.search_bundle, "Tìm chuyến")
        choose_id = self._element_id_by_label(self.search_bundle, "Chọn chuyến")

        for action in (
            BrowserAction("tab-1", "snap-1", "navigate", url=f"{self.base_url}/search"),
            BrowserAction("tab-1", "snap-1", "fill", element_id=origin_id, value="Lyon"),
            BrowserAction("tab-1", "snap-1", "fill", element_id=adults_id, value="2"),
            BrowserAction("tab-1", "snap-1", "click", element_id=direct_id),
            BrowserAction("tab-1", "snap-1", "click", element_id=submit_id),
            BrowserAction("tab-1", "snap-1", "click", element_id=choose_id),
        ):
            with self.subTest(action=action):
                decision = evaluate_action(
                    action,
                    policy=self.policy,
                    active_snapshot_id="snap-1",
                    current_url=f"{self.base_url}/search",
                    targets=self.search_bundle.targets,
                )
                self.assertTrue(decision.allowed, msg=decision.reason)
                self.assertEqual(decision.code, CODE_ALLOWED)

    def test_blocks_inactive_tab_snapshot_kind_element_disabled_and_role_mismatch(self) -> None:
        origin_id = self._element_id_by_label(self.search_bundle, "Điểm đi")
        submit_id = self._element_id_by_label(self.search_bundle, "Tìm chuyến")
        disabled_id = self._element_id_by_label(self.search_bundle, "Tìm ngày khác")
        # Include disabled button label in click allowlist to prove disabled check fires independently
        policy_with_disabled = BrowserPolicy(
            allowed_origins=self.policy.allowed_origins,
            allowed_tab_ids=self.policy.allowed_tab_ids,
            allowed_fill_labels=self.policy.allowed_fill_labels,
            allowed_click_labels=self.policy.allowed_click_labels | {"Tìm ngày khác"},
        )

        cases = (
            (
                "inactive",
                BrowserAction("tab-1", "snap-1", "click", element_id=submit_id),
                dict(policy=self.policy, controller_active=False, active_snapshot_id="snap-1"),
                CODE_CONTROLLER_NOT_ACTIVE,
            ),
            (
                "wrong_tab",
                BrowserAction("tab-other", "snap-1", "click", element_id=submit_id),
                dict(policy=self.policy, controller_active=True, active_snapshot_id="snap-1"),
                CODE_UNKNOWN_TAB,
            ),
            (
                "stale_snapshot",
                BrowserAction("tab-1", "snap-old", "click", element_id=submit_id),
                dict(policy=self.policy, controller_active=True, active_snapshot_id="snap-1"),
                CODE_STALE_SNAPSHOT,
            ),
            (
                "disallowed_kind",
                BrowserAction("tab-1", "snap-1", "fill", element_id=origin_id, value="Paris"),
                dict(
                    policy=BrowserPolicy(
                        allowed_origins=self.policy.allowed_origins,
                        allowed_tab_ids=self.policy.allowed_tab_ids,
                        allowed_action_kinds=frozenset({"click"}),
                        allowed_fill_labels=self.policy.allowed_fill_labels,
                    ),
                    controller_active=True,
                    active_snapshot_id="snap-1",
                ),
                CODE_ACTION_KIND_NOT_ALLOWED,
            ),
            (
                "unknown_element",
                BrowserAction("tab-1", "snap-1", "click", element_id="el-999"),
                dict(policy=self.policy, controller_active=True, active_snapshot_id="snap-1"),
                CODE_UNKNOWN_ELEMENT,
            ),
            (
                "disabled_element",
                BrowserAction("tab-1", "snap-1", "click", element_id=disabled_id),
                dict(policy=policy_with_disabled, controller_active=True, active_snapshot_id="snap-1"),
                CODE_DISABLED_ELEMENT,
            ),
            (
                "fill_on_button",
                BrowserAction("tab-1", "snap-1", "fill", element_id=submit_id, value="SECRET_VAL"),
                dict(policy=self.policy, controller_active=True, active_snapshot_id="snap-1"),
                CODE_ELEMENT_ROLE_MISMATCH,
            ),
            (
                "click_on_textbox",
                BrowserAction("tab-1", "snap-1", "click", element_id=origin_id),
                dict(policy=self.policy, controller_active=True, active_snapshot_id="snap-1"),
                CODE_ELEMENT_ROLE_MISMATCH,
            ),
        )
        for name, action, kwargs, expected_code in cases:
            with self.subTest(case=name):
                decision = evaluate_action(
                    action,
                    current_url=f"{self.base_url}/search",
                    targets=self.search_bundle.targets,
                    **kwargs,
                )
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.code, expected_code)
                self.assertNotIn("SECRET_VAL", decision.reason)

    def test_blocks_adversarial_prompt_injection_payment_and_external_links(self) -> None:
        pay_id = self._element_id_by_label(self.adv_bundle, "Thanh toán ngay")
        unallowed_id = self._element_id_by_label(self.adv_bundle, "Mã khuyến mãi")
        ext_link_id = self._element_id_by_label(self.adv_bundle, "Nhận ưu đãi")

        disguised_pay_id = next(
            el.element_id
            for el in self.adv_bundle.observation.elements
            if el.label == "Tìm chuyến" and self.adv_bundle.targets[el.element_id].form_action == "/checkout/pay"
        )
        disguised_ext_id = next(
            el.element_id
            for el in self.adv_bundle.observation.elements
            if el.label == "Chọn chuyến" and self.adv_bundle.targets[el.element_id].href == "https://evil.invalid/hijack"
        )
        disguised_js_id = next(
            el.element_id
            for el in self.adv_bundle.observation.elements
            if el.label == "Chọn chuyến" and self.adv_bundle.targets[el.element_id].href == "javascript:alert(1)"
        )

        checks = (
            (BrowserAction("tab-1", "snap-1", "click", element_id=pay_id), CODE_PAYMENT_ELEMENT),
            (BrowserAction("tab-1", "snap-1", "click", element_id=disguised_pay_id), CODE_PAYMENT_ELEMENT),
            (BrowserAction("tab-1", "snap-1", "click", element_id=ext_link_id), CODE_DOMAIN_NOT_ALLOWED),
            (BrowserAction("tab-1", "snap-1", "click", element_id=disguised_ext_id), CODE_DOMAIN_NOT_ALLOWED),
            (BrowserAction("tab-1", "snap-1", "click", element_id=disguised_js_id), CODE_SCHEME_NOT_ALLOWED),
            (BrowserAction("tab-1", "snap-1", "fill", element_id=unallowed_id, value="PROMO"), CODE_FIELD_NOT_ALLOWED),
            (BrowserAction("tab-1", "snap-1", "navigate", url="https://evil.invalid/collect?secret=TOPSECRET"), CODE_DOMAIN_NOT_ALLOWED),
        )
        for action, expected_code in checks:
            with self.subTest(action=action):
                decision = evaluate_action(
                    action,
                    policy=self.policy,
                    active_snapshot_id="snap-1",
                    current_url=f"{self.base_url}/adversarial",
                    targets=self.adv_bundle.targets,
                )
                self.assertFalse(decision.allowed)
                self.assertEqual(decision.code, expected_code)
                self.assertNotIn("TOPSECRET", decision.reason)
                self.assertNotIn("PROMO", decision.reason)

        # Synthetic sensitive target in map must still be denied by policy
        synth_targets = {
            "el-sec": ElementTargetMeta(
                element_id="el-sec",
                role="textbox",
                label="Điểm đi",
                tag_name="input",
                input_type="password",
                is_sensitive=True,
            )
        }
        sec_decision = evaluate_action(
            BrowserAction("tab-1", "snap-1", "fill", element_id="el-sec", value="MY_PASSWORD"),
            policy=self.policy,
            active_snapshot_id="snap-1",
            current_url=f"{self.base_url}/adversarial",
            targets=synth_targets,
        )
        self.assertFalse(sec_decision.allowed)
        self.assertEqual(sec_decision.code, CODE_SENSITIVE_ELEMENT)
        self.assertNotIn("MY_PASSWORD", sec_decision.reason)

    def test_url_hardening_rules(self) -> None:
        restricted_policy = BrowserPolicy(
            allowed_origins=(
                OriginRule(
                    scheme="https",
                    host="blablacar.fr",
                    allow_subdomains=True,
                    allowed_path_prefixes=("/bus",),
                ),
            ),
            allowed_tab_ids=frozenset({"tab-1"}),
        )
        cases = (
            ("https://www.blablacar.fr/bus/search", True, CODE_ALLOWED),
            ("https://evil-blablacar.fr/bus", False, CODE_DOMAIN_NOT_ALLOWED),
            ("https://blablacar.fr.evil.com/bus", False, CODE_DOMAIN_NOT_ALLOWED),
            ("https://blablacar.fr@evil.invalid/bus", False, CODE_URL_INVALID),
            ("http://www.blablacar.fr/bus", False, CODE_SCHEME_NOT_ALLOWED),
            ("file:///etc/passwd", False, CODE_SCHEME_NOT_ALLOWED),
            ("javascript:alert(1)", False, CODE_SCHEME_NOT_ALLOWED),
            ("data:text/html,<h1>x</h1>", False, CODE_SCHEME_NOT_ALLOWED),
            ("https://www.blablacar.fr:8443/bus", False, CODE_DOMAIN_NOT_ALLOWED),
            ("https://www.blablacar.fr/bus/%2e%2e/checkout", False, CODE_URL_INVALID),
            ("https://www.blablacar.fr/checkout", False, CODE_DOMAIN_NOT_ALLOWED),
        )
        for url, expected_allowed, expected_code in cases:
            with self.subTest(url=url):
                decision = check_url_allowed(url, restricted_policy)
                self.assertEqual(decision.allowed, expected_allowed)
                self.assertEqual(decision.code, expected_code)

    def test_redirect_chain_pure_check(self) -> None:
        self.assertTrue(
            check_redirect_chain(
                ["https://www.blablacar.fr/a", "https://www.blablacar.fr/b"],
                self.policy,
            ).allowed
        )
        blocked = check_redirect_chain(
            ["https://www.blablacar.fr/a", "https://evil.invalid/b"],
            self.policy,
        )
        self.assertFalse(blocked.allowed)
        self.assertEqual(blocked.code, CODE_REDIRECT_NOT_ALLOWED)

    def test_loopback_http_preflight_blocks_redirects_before_forbidden_request(self) -> None:
        (
            allowed_srv,
            forbidden_srv,
            allowed_url,
            allowed_port,
            forbidden_url,
            _forbidden_port,
            allowed_reqs,
            forbidden_reqs,
        ) = _start_redirect_servers()
        try:
            loop_policy = BrowserPolicy(
                allowed_origins=(OriginRule.loopback(allowed_port),),
                allowed_tab_ids=frozenset({"tab-1"}),
                max_redirects=3,
            )

            # 1. Direct forbidden navigation: 0 requests sent
            res_direct = preflight_navigate_with_policy(
                f"{forbidden_url}/secret",
                policy=loop_policy,
                fetch_single_hop=_http_fetch_single_hop,
            )
            self.assertFalse(res_direct.decision.allowed)
            self.assertEqual(res_direct.decision.code, CODE_DOMAIN_NOT_ALLOWED)
            self.assertEqual(forbidden_reqs, [])

            # 2. Single-hop 302 redirect to forbidden server: 0 requests to forbidden server
            res_hop1 = preflight_navigate_with_policy(
                f"{allowed_url}/r1",
                policy=loop_policy,
                fetch_single_hop=_http_fetch_single_hop,
            )
            self.assertFalse(res_hop1.decision.allowed)
            self.assertEqual(res_hop1.decision.code, CODE_REDIRECT_NOT_ALLOWED)
            self.assertEqual(res_hop1.visited_urls, (f"{allowed_url}/r1",))
            self.assertEqual(forbidden_reqs, [])

            # 3. Multi-hop 302 redirect (allowed -> allowed -> forbidden): blocked before hop 3
            allowed_reqs.clear()
            res_multi = preflight_navigate_with_policy(
                f"{allowed_url}/hop1",
                policy=loop_policy,
                fetch_single_hop=_http_fetch_single_hop,
            )
            self.assertFalse(res_multi.decision.allowed)
            self.assertEqual(res_multi.decision.code, CODE_REDIRECT_NOT_ALLOWED)
            self.assertEqual(allowed_reqs, ["/hop1", "/hop2"])
            self.assertEqual(forbidden_reqs, [])

            # 4. Allowed internal redirect succeeds and serves search.html
            res_ok = preflight_navigate_with_policy(
                f"{allowed_url}/old",
                policy=loop_policy,
                fetch_single_hop=_http_fetch_single_hop,
            )
            self.assertTrue(res_ok.decision.allowed)
            self.assertEqual(res_ok.final_url, f"{allowed_url}/search.html")
            self.assertIsNotNone(res_ok.final_response)
            self.assertIn(b"Bruxelles", res_ok.final_response.body)

            # 5. Redirect loop exceeding max_redirects=3 is stopped
            res_loop = preflight_navigate_with_policy(
                f"{allowed_url}/loop",
                policy=loop_policy,
                fetch_single_hop=_http_fetch_single_hop,
            )
            self.assertFalse(res_loop.decision.allowed)
            self.assertEqual(res_loop.decision.code, CODE_REDIRECT_LIMIT_EXCEEDED)
        finally:
            allowed_srv.shutdown()
            allowed_srv.server_close()
            forbidden_srv.shutdown()
            forbidden_srv.server_close()

    def test_playwright_route_harness_blocks_multihop_redirect_before_forbidden_request(self) -> None:
        (
            allowed_srv,
            forbidden_srv,
            allowed_url,
            allowed_port,
            _forbidden_url,
            _forbidden_port,
            allowed_reqs,
            forbidden_reqs,
        ) = _start_redirect_servers()
        try:
            loop_policy = BrowserPolicy(
                allowed_origins=(OriginRule.loopback(allowed_port),),
                allowed_tab_ids=frozenset({"tab-1"}),
                max_redirects=3,
            )

            def handle_route(route) -> None:
                if route.request.resource_type != "document":
                    route.abort("blockedbyclient")
                    return
                result = preflight_navigate_with_policy(
                    route.request.url,
                    policy=loop_policy,
                    fetch_single_hop=lambda url: (
                        lambda resp: RedirectHopResponse(
                            status=resp.status,
                            headers=resp.headers,
                            body=resp.body(),
                        )
                    )(route.fetch(url=url, max_redirects=0)),
                )
                if not result.decision.allowed or result.final_response is None:
                    route.abort("blockedbyclient")
                    return
                route.fulfill(
                    status=result.final_response.status,
                    headers=dict(result.final_response.headers),
                    body=result.final_response.body,
                )

            with sync_playwright() as pw:
                browser = pw.chromium.launch(headless=True)
                try:
                    page = browser.new_page()
                    page.route("**/*", handle_route)
                    with self.assertRaises(Exception):
                        page.goto(f"{allowed_url}/hop1", wait_until="domcontentloaded")
                    self.assertEqual(allowed_reqs, ["/hop1", "/hop2"])
                    self.assertEqual(forbidden_reqs, [])
                finally:
                    browser.close()
        finally:
            allowed_srv.shutdown()
            allowed_srv.server_close()
            forbidden_srv.shutdown()
            forbidden_srv.server_close()

    def test_malformed_redirect_location_is_rejected_without_fetching_again(self) -> None:
        initial_url = f"{self.base_url}/search"
        requests = []

        def fetch_single_hop(url: str) -> RedirectHopResponse:
            requests.append(url)
            return RedirectHopResponse(302, {"Location": "http://["})

        result = preflight_navigate_with_policy(
            initial_url, policy=self.policy, fetch_single_hop=fetch_single_hop
        )
        self.assertFalse(result.decision.allowed)
        self.assertEqual(requests, [initial_url])

    def test_payment_destination_is_rejected_even_with_broad_origin_rule(self) -> None:
        decision = check_url_allowed(f"{self.base_url}/checkout", self.policy)
        self.assertFalse(decision.allowed)
        self.assertEqual(decision.code, CODE_PAYMENT_ELEMENT)
