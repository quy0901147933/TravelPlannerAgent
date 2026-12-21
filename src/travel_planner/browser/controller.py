"""Own a dedicated Chromium window for an offline browser fixture."""

from contextlib import ExitStack
from enum import Enum
from urllib.parse import urlsplit
from uuid import uuid4

from playwright.sync_api import Page, Route, sync_playwright


class SessionState(str, Enum):
    NEW = "new"
    ACTIVE = "active"
    STOPPED = "stopped"
    HANDED_OFF = "handed_off"
    CLOSED = "closed"


class BrowserController:
    """One local fixture session, used on its creating thread.

    The caller owns the controller until explicit close. Leaving an enclosing
    controller context closes the window, including after handoff.
    """

    def __init__(self, *, headless: bool = False) -> None:
        self._headless = headless
        self._resources = ExitStack()
        self._state = SessionState.NEW
        self._page: Page | None = None
        self._tab_id: str | None = None

    @property
    def state(self) -> SessionState:
        return self._state

    @property
    def tab_open(self) -> bool:
        return self._page is not None and not self._page.is_closed()

    def open_fixture(self, url: str) -> str:
        """Open an explicitly configured HTTP fixture on IPv4 loopback."""
        self._require_state(SessionState.NEW)
        self._validate_fixture_url(url)
        try:
            playwright = self._resources.enter_context(sync_playwright())
            browser = playwright.chromium.launch(headless=self._headless)
            self._resources.callback(browser.close)
            context = browser.new_context(service_workers="block")
            self._resources.callback(context.close)
            page = context.new_page()
            self._page = page
            self._tab_id = uuid4().hex

            def serve_fixture(route: Route) -> None:
                request = route.request
                if (
                    request.url != url
                    or request.method != "GET"
                    or not request.is_navigation_request()
                    or request.frame != page.main_frame
                ):
                    route.abort()
                    return
                response = route.fetch(max_redirects=0, max_retries=0, timeout=5000)
                if not response.ok:
                    route.abort()
                    return
                route.fulfill(response=response)

            context.route("**/*", serve_fixture)
            response = page.goto(url, wait_until="domcontentloaded", timeout=10000)
            if response is None or not response.ok or page.url != url:
                raise RuntimeError("The configured fixture did not load")
        except BaseException:
            self.close()
            raise
        self._state = SessionState.ACTIVE
        return self._tab_id

    def read_title(self, tab_id: str) -> str:
        """Read a single value while the agent owns the expected tab."""
        self._require_state(SessionState.ACTIVE)
        if tab_id != self._tab_id or self._page is None or self._page.is_closed():
            raise RuntimeError("The requested agent tab is unavailable")
        return self._page.title()

    def stop(self) -> None:
        """Disable further agent operations and keep the window open."""
        if self._state == SessionState.STOPPED:
            return
        self._require_state(SessionState.ACTIVE)
        self._state = SessionState.STOPPED

    def handoff(self) -> None:
        """Give the open window to the user and revoke agent operations."""
        if self._state == SessionState.HANDED_OFF and self.tab_open:
            return
        self._require_state(SessionState.ACTIVE, SessionState.STOPPED)
        if not self.tab_open:
            raise RuntimeError("No open tab to hand off")
        self._state = SessionState.HANDED_OFF

    def close(self) -> None:
        """Close the controlled window and release all browser resources."""
        if self._state == SessionState.CLOSED:
            return
        self._state = SessionState.CLOSED
        try:
            self._resources.close()
        finally:
            self._page = None
            self._tab_id = None

    def __enter__(self) -> "BrowserController":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _require_state(self, *allowed: SessionState) -> None:
        if self._state not in allowed:
            raise RuntimeError(f"Operation unavailable in browser state {self._state.value}")

    @staticmethod
    def _validate_fixture_url(url: str) -> None:
        parsed = urlsplit(url)
        if (
            parsed.scheme != "http"
            or parsed.hostname != "127.0.0.1"
            or not parsed.port
            or parsed.netloc != f"127.0.0.1:{parsed.port}"
            or not parsed.path.startswith("/")
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("Expected an explicit HTTP fixture URL on 127.0.0.1")
