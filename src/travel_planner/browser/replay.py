"""Replay a verified workflow without asking a model or searching Tavily."""

from dataclasses import dataclass, replace
from typing import Literal
from urllib.parse import urlsplit

from playwright.sync_api import Error, Page, Route

from .blablacar import BlaBlaCarResults, read_blabla_bus_results
from .controller import BrowserController
from .handoff import handoff_reason
from .search_loop import BrowserSearchGoal, SearchRun, run_fixture_search
from .workflow import BlaBlaCarWorkflow, FIXTURE_CONTROLS

_PUBLIC_ROOTS = ("blablacar.fr", "blablacar.com")


def fixture_labels(controller: BrowserController, tab_id: str) -> dict[str, str | None]:
    return {key: controller.fixture_control_label(tab_id, key) for key in FIXTURE_CONTROLS}


def replay_fixture(
    workflow: BlaBlaCarWorkflow, controller: BrowserController, tab_id: str, goal: BrowserSearchGoal
) -> SearchRun:
    """Apply the workflow only when labels match the trusted fixture controls."""
    observation = controller.observe(tab_id)
    if handoff_reason(observation) is not None:
        return run_fixture_search(controller, tab_id, goal, None)

    labels = fixture_labels(controller, tab_id)
    accepted = {key: label for key, label in labels.items()
                if label is not None and label in workflow.fixture_labels[key]}
    if len(accepted) != len(FIXTURE_CONTROLS):
        controller.stop()
        return SearchRun("observation_failed", steps=0, model_calls=0, observation=observation)
    controller.bind_fixture_labels(tab_id, accepted)
    result = run_fixture_search(controller, tab_id, goal, None, control_labels=accepted)
    if result.status == "verified" and not controller.fixture_result_matches(tab_id, {
        "origin": goal.origin,
        "destination": goal.destination,
        "departure": goal.departure.isoformat(),
        "adults": str(goal.adults),
    }):
        controller.stop()
        return replace(result, status="verification_failed")
    return result


@dataclass(frozen=True)
class LiveReplay:
    status: Literal["results", "no_trips", "sold_out", "read_error", "access_blocked"]
    results: BlaBlaCarResults | None = None
    http_status: int | None = None


def replay_public_search(
    page: Page, workflow: BlaBlaCarWorkflow, goal: BrowserSearchGoal, *, timeout_ms: int = 15000
) -> LiveReplay:
    """Open one public search in a fresh Playwright page and read its results.

    Use a dedicated context with service workers blocked. The route guard stays
    attached after the call so a blocked page cannot resume agent navigation.
    """
    if page.url != "about:blank" or not 1 <= timeout_ms <= 60000:
        raise ValueError("Replay requires a fresh page and a bounded timeout")
    address = workflow.search_address(goal)
    attempted = False
    http_status = None

    def guard(route: Route) -> None:
        nonlocal attempted, http_status
        request = route.request
        try:
            if request.is_navigation_request():
                if attempted or request.url != address or request.method != "GET" or request.frame != page.main_frame:
                    route.abort()
                    return
                attempted = True
                response = route.fetch(max_redirects=0, max_retries=0, timeout=timeout_ms)
                try:
                    http_status = response.status
                    if 300 <= response.status < 400:
                        route.abort()
                    else:
                        route.fulfill(response=response)
                finally:
                    response.dispose()
                return
            # Public-site resources only. Never follow a redirect for any
            # request issued by this supervised, read-only replay session.
            target = urlsplit(request.url)
            host = target.hostname or ""
            if (
                request.method != "GET" or target.scheme != "https"
                or target.username is not None or target.password is not None
                or target.port not in (443, None)
                or not any(host == root or host.endswith("." + root) for root in _PUBLIC_ROOTS)
            ):
                route.abort()
                return
            response = route.fetch(max_redirects=0, max_retries=0, timeout=min(timeout_ms, 5000))
            try:
                if 300 <= response.status < 400:
                    route.abort()
                else:
                    route.fulfill(response=response)
            finally:
                response.dispose()
        except (Error, ValueError):
            try:
                route.abort()
            except Error:
                pass

    page.context.route("**/*", guard)
    page.context.route_web_socket("**/*", lambda socket: socket.close())
    page.context.on("page", lambda new_page: new_page.close())
    try:
        page.goto(address, wait_until="domcontentloaded", timeout=timeout_ms)
        if http_status in (401, 403, 429):
            return LiveReplay("access_blocked", http_status=http_status)
        if http_status != 200:
            return LiveReplay("read_error", http_status=http_status)
        page.locator("#content-BUS").wait_for(state="visible", timeout=timeout_ms)
        if page.locator('iframe[src*="captcha"], iframe[title*="CAPTCHA" i]').count():
            return LiveReplay("access_blocked", http_status=http_status)
        results = read_blabla_bus_results(
            page, origin=goal.origin, destination=goal.destination,
            departure=goal.departure, adults=goal.adults,
        )
        return LiveReplay(results.status, results, http_status)
    except Error:
        return LiveReplay("read_error", http_status=http_status)
