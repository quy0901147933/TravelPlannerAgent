"""Own a dedicated Chromium window for an offline browser fixture."""

from contextlib import ExitStack
from enum import Enum
import re
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import BrowserContext, Error, Frame, Page, Route, sync_playwright

from .contracts import BrowserAction, BrowserObservation, PermissionDecision
from .observe import ObservationBundle, observe_page, resolve_target_locator
from .policy import (
    BrowserPolicy,
    CODE_CONTROLLER_NOT_ACTIVE,
    CODE_FIELD_NOT_ALLOWED,
    CODE_STALE_SNAPSHOT,
    OriginRule,
    RedirectHopResponse,
    check_url_allowed,
    evaluate_action,
    preflight_navigate_with_policy,
)

_FIXTURE_PATH = re.compile(r"/[A-Za-z0-9._/-]*")
_FILL_CONTROLS = {
    "Điểm đi": "#search-form > input#origin[type=text]:not([form])",
    "Điểm đến": "#search-form > input#destination[type=text]:not([form])",
    "Ngày đi": "#search-form > input#departure-date[type=date]:not([form])",
    "Ngày về": "#search-form > input#return-date[type=date]:not([form])",
    "Người lớn": "#search-form > input#adults[type=number]:not([form])",
}
_CLICK_CONTROLS = {
    "Tìm chuyến": "#search-form > button[type=submit]:not([form]):not([formaction])",
    "Chỉ chuyến thẳng": "#search-form > input#direct[type=checkbox]:not([form])",
}
_FIXTURE_CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "base-uri 'none'; form-action 'none'; frame-src 'none'"
)


class SessionState(str, Enum):
    NEW = "new"
    ACTIVE = "active"
    STOPPED = "stopped"
    HANDED_OFF = "handed_off"
    CLOSED = "closed"


class BrowserController:
    """One trusted loopback fixture session, used on its creating thread.

    The caller owns the controller until explicit close. Leaving an enclosing
    controller context closes the window, including after handoff.
    """

    def __init__(self, *, headless: bool = False) -> None:
        self._headless = headless
        self._resources = ExitStack()
        self._state = SessionState.NEW
        self._context: BrowserContext | None = None
        self._page: Page | None = None
        self._tab_id: str | None = None
        self._policy = BrowserPolicy()
        self._snapshot: ObservationBundle | None = None
        self._loaded_url: str | None = None
        self._pending_document: tuple[str, bytes] | None = None

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def tab_open(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    def open_fixture(self, url: str, *, allowed_paths: tuple[str, ...] = ()) -> str:
        """Open an explicitly configured HTTP fixture on IPv4 loopback."""
        self._require_state(SessionState.NEW)
        port, path = self._validate_fixture_url(url)
        paths = (path, *allowed_paths)
        if any(not _FIXTURE_PATH.fullmatch(item) or {".", ".."}.intersection(item.split("/")) for item in paths):
            raise ValueError("Expected literal fixture paths")
        tab_id = uuid4().hex
        self._policy = BrowserPolicy(
            allowed_origins=(OriginRule.loopback(port, allowed_path_prefixes=paths, exact_paths=True),),
            allowed_tab_ids=frozenset({tab_id}),
            allowed_fill_labels=frozenset(_FILL_CONTROLS),
            allowed_click_labels=frozenset(_CLICK_CONTROLS),
        )
        self._tab_id = tab_id
        try:
            playwright = self._resources.enter_context(sync_playwright())
            browser = playwright.chromium.launch(headless=self._headless)
            self._resources.callback(browser.close)
            context = browser.new_context(service_workers="block", accept_downloads=False)
            self._resources.callback(context.close)
            self._context = context
            context.route("**/*", self._serve_document)
            context.route_web_socket("**/*", lambda socket: socket.close())

            page = context.new_page()
            self._page = page
            page.on("framenavigated", self._on_navigation)
            context.on("page", lambda new_page: new_page.close())
            result = self._navigate(url)
            if not result.allowed:
                raise RuntimeError(f"The configured fixture did not load ({result.code})")
        except BaseException:
            self.close()
            raise
        self._state = SessionState.ACTIVE
        return tab_id

    def read_title(self, tab_id: str) -> str:
        return self._require_agent_page(tab_id).title()

    def observe(self, tab_id: str) -> BrowserObservation:
        """Return the sanitized view and keep locator metadata inside Controller."""
        self._snapshot = None
        page = self._require_agent_page(tab_id)
        try:
            snapshot = observe_page(page, tab_id=tab_id, snapshot_id=uuid4().hex)
        except Error:
            raise RuntimeError("The fixture could not be observed") from None
        self._require_agent_page(tab_id)
        self._snapshot = snapshot
        return snapshot.observation

    def act(self, action: BrowserAction) -> PermissionDecision:
        """Apply one fixture action after checking the current tab and snapshot."""
        page = self._page
        if self._state != SessionState.ACTIVE or page is None or page.is_closed():
            return PermissionDecision(False, CODE_CONTROLLER_NOT_ACTIVE, "Controller is not active")
        snapshot = self._snapshot
        decision = evaluate_action(
            action,
            policy=self._policy,
            controller_active=self._state == SessionState.ACTIVE,
            active_snapshot_id=snapshot.observation.snapshot_id if snapshot else None,
            current_url=page.url,
            targets=snapshot.targets if snapshot else None,
        )
        if not decision.allowed:
            return decision
        assert snapshot is not None
        self._snapshot = None
        if page.url != self._loaded_url:
            return PermissionDecision(False, CODE_STALE_SNAPSHOT, "The page changed after observation")
        if action.kind == "navigate":
            return self._navigate(action.url or "")

        target = snapshot.targets[action.element_id or ""]
        stale = PermissionDecision(False, CODE_STALE_SNAPSHOT, "The page changed after observation")
        try:
            live = observe_page(page, tab_id=action.tab_id, snapshot_id=action.snapshot_id)
        except Error:
            return stale
        if live != snapshot or page.url != self._loaded_url or self._state != SessionState.ACTIVE:
            return stale

        selectors = _FILL_CONTROLS if action.kind == "fill" else _CLICK_CONTROLS
        allowed_selector = selectors.get(target.label)
        if not allowed_selector:
            return PermissionDecision(False, CODE_FIELD_NOT_ALLOWED, "No trusted fixture control matches")
        try:
            handle = resolve_target_locator(page, target).and_(
                page.locator(allowed_selector)
            ).element_handle(timeout=1000)
            try:
                if action.kind == "fill":
                    assert action.value is not None
                    handle.fill(action.value, timeout=1000)
                else:
                    handle.click(timeout=1000)
            finally:
                handle.dispose()
        except Error:
            return PermissionDecision(False, "CONTROL_UNAVAILABLE", "The fixture control is unavailable")
        if self._state != SessionState.ACTIVE or page.url != self._loaded_url:
            self.stop()
            return stale
        return decision

    def stop(self) -> None:
        """Disable further agent operations and keep the window open."""
        if self._state == SessionState.STOPPED:
            return
        self._require_state(SessionState.ACTIVE)
        self._snapshot = None
        self._state = SessionState.STOPPED

    def handoff(self) -> None:
        """Give the open window to the user and revoke agent operations."""
        if self._state == SessionState.HANDED_OFF and self.tab_open:
            return
        self._require_state(SessionState.ACTIVE, SessionState.STOPPED)
        if not self.tab_open:
            raise RuntimeError("No open tab to hand off")
        self._snapshot = None
        self._state = SessionState.HANDED_OFF

    def close(self) -> None:
        """Close the controlled window and release all browser resources."""
        if self._state == SessionState.CLOSED:
            return
        self._state = SessionState.CLOSED
        self._snapshot = None
        self._pending_document = None
        try:
            self._resources.close()
        finally:
            self._context = None
            self._page = None
            self._tab_id = None
            self._loaded_url = None

    def __enter__(self) -> "BrowserController":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _navigate(self, url: str) -> PermissionDecision:
        assert self._context is not None and self._page is not None

        def fetch_one(url: str) -> RedirectHopResponse:
            response = self._context.request.get(url, max_redirects=0, max_retries=0, timeout=5000)
            try:
                return RedirectHopResponse(
                    response.status, response.headers, response.body() if response.ok else b""
                )
            finally:
                response.dispose()

        failed = PermissionDecision(False, "FIXTURE_LOAD_FAILED", "The fixture document could not be loaded")
        try:
            result = preflight_navigate_with_policy(url, policy=self._policy, fetch_single_hop=fetch_one)
            if not result.decision.allowed:
                return result.decision
            response = result.final_response
            if (
                response is None
                or response.status != 200
                or response.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "text/html"
            ):
                return failed
            self._loaded_url = None
            self._pending_document = (result.final_url, response.body)
            # Render the validated final response at its real URL. Only this
            # one request can be fulfilled, and Chromium follows no HTTP hops.
            rendered = self._page.goto(result.final_url, wait_until="domcontentloaded", timeout=10000)
            if (
                rendered is None or not rendered.ok or self._page.url != result.final_url
                or self._state not in (SessionState.NEW, SessionState.ACTIVE)
            ):
                return failed
            self._loaded_url = result.final_url
            return result.decision
        except Error:
            return failed
        finally:
            self._pending_document = None

    def _serve_document(self, route: Route) -> None:
        request = route.request
        pending = self._pending_document
        primary_navigation = False
        if self._page is not None and request.is_navigation_request():
            try:
                primary_navigation = request.frame == self._page.main_frame
            except Error:
                pass  # A new popup may not yet have a frame.
        if (
            pending is None
            or request.url != pending[0]
            or request.method != "GET"
            or not primary_navigation
        ):
            if primary_navigation and self._state == SessionState.ACTIVE:
                self.stop()
            route.abort()
            return
        self._pending_document = None
        route.fulfill(
            status=200,
            body=pending[1],
            headers={
                "content-type": "text/html; charset=utf-8",
                "content-security-policy": _FIXTURE_CSP,
                "x-content-type-options": "nosniff",
            },
        )

    def _on_navigation(self, frame: Frame) -> None:
        if self._page is not None and frame == self._page.main_frame:
            self._snapshot = None

    def _require_agent_page(self, tab_id: str) -> Page:
        self._require_state(SessionState.ACTIVE)
        page = self._page
        if (
            tab_id != self._tab_id or page is None or page.is_closed()
            or page.url != self._loaded_url or not check_url_allowed(page.url, self._policy).allowed
        ):
            raise RuntimeError("The requested agent tab is unavailable")
        return page

    def _require_state(self, *allowed: SessionState) -> None:
        if self._state not in allowed:
            raise RuntimeError(f"Operation unavailable in browser state {self._state.value}")

    @staticmethod
    def _validate_fixture_url(url: str) -> tuple[int, str]:
        parsed = urlsplit(url)
        port = parsed.port
        if (
            not port
            or not _FIXTURE_PATH.fullmatch(parsed.path)
            or url != f"http://127.0.0.1:{port}{parsed.path}"
        ):
            raise ValueError("Expected an explicit HTTP fixture URL on 127.0.0.1")
        return port, parsed.path
