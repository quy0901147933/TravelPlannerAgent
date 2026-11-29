from tavily import TavilyClient
from pydantic import ValidationError
from datetime import datetime, timezone
import requests
from tavily.errors import (
    BadRequestError,
    ForbiddenError,
    InvalidAPIKeyError,
    UsageLimitExceededError,
)
import signal
import threading
import time
from contextlib import contextmanager

from travel_planner.models import SearchInput, SearchResult, SearchResponse

class SearchToolError(Exception):
    """Lỗi cơ sở của tool tìm kiếm."""


class SearchConfigurationError(SearchToolError):
    """Thiếu hoặc sai cấu hình của ứng dụng."""


class SearchAuthenticationError(SearchToolError):
    """API key không hợp lệ hoặc không có quyền."""


class SearchQuotaError(SearchToolError):
    """Hết quota hoặc bị giới hạn tần suất."""


class SearchTemporaryError(SearchToolError):
    """Lỗi kết nối hoặc dịch vụ tạm thời; có thể retry."""


class SearchTimeoutError(SearchTemporaryError):
    """Một lần thử hoặc toàn bộ lời gọi hết thời gian."""


class SearchResponseDataError(SearchToolError):
    """Phản hồi sai cấu trúc hoặc toàn bộ kết quả không hợp lệ."""

class SearchDeadlineExceeded(SearchToolError):
    """Đã hết thời hạn tổng; không được retry."""


@contextmanager
def enforce_timeout(seconds: float, error_type, message: str):
    if threading.current_thread() is not threading.main_thread():
        raise SearchConfigurationError(
            "Cơ chế timeout hiện tại phải chạy trong main thread."
        )

    if seconds <= 0:
        raise error_type(message)

    def handle_timeout(signum, frame):
        raise error_type(message)

    previous_handler = signal.getsignal(signal.SIGALRM)
    previous_timer = signal.getitimer(signal.ITIMER_REAL)
    started = time.monotonic()

    # Nếu đã có giới hạn bên ngoài, giữ giới hạn gần nhất.
    duration = seconds
    if previous_timer[0] > 0:
        duration = min(duration, previous_timer[0])

    handler = handle_timeout
    if 0 < previous_timer[0] <= seconds:
        handler = previous_handler

    signal.signal(signal.SIGALRM, handler)
    signal.setitimer(signal.ITIMER_REAL, duration)

    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous_handler)

        # Khôi phục ngân sách còn lại của bộ đếm bên ngoài.
        if previous_timer[0] > 0:
            elapsed = time.monotonic() - started
            remaining = max(previous_timer[0] - elapsed, 0.000001)

            signal.setitimer(
                signal.ITIMER_REAL,
                remaining,
                previous_timer[1],
            )

class _TavilySearchSession(requests.Session):
    def post(self, url, *args, **kwargs):
        response = super().post(url, *args, **kwargs)
        if response.status_code == 200:
            payload = response.json()
            if not isinstance(payload, dict) or not isinstance(
                payload.get("results"), list
            ):
                raise SearchResponseDataError("Tavily response requires a results list.")
        return response


def fetch_search_results(
    query: str,
    max_results: int,
    api_key: str,
    timeout: float = 10,
) -> dict:
    # Session được đóng kể cả khi có lỗi.
    with _TavilySearchSession() as session:
        client = TavilyClient(
            api_key=api_key,
            session=session,
        )

        try:
            return client.search(
                query=query,
                max_results=max_results,
                search_depth="basic",
                include_answer=False,
                include_raw_content=False,
                timeout=timeout,
            )

        except (InvalidAPIKeyError, ForbiddenError):
            raise SearchAuthenticationError(
                "API key không hợp lệ hoặc không có quyền tìm kiếm."
            ) from None

        except UsageLimitExceededError:
            raise SearchQuotaError(
                "Tavily đã hết quota hoặc bị giới hạn tần suất."
            ) from None

        except BadRequestError:
            raise SearchToolError(
                "Tavily từ chối yêu cầu tìm kiếm."
            ) from None

        except (TimeoutError, requests.exceptions.Timeout):
            raise SearchTimeoutError(
                "Tavily phản hồi quá thời gian chờ."
            ) from None

        except requests.exceptions.ConnectionError:
            raise SearchTemporaryError(
                "Không thể kết nối tới Tavily."
            ) from None

        except requests.exceptions.HTTPError as error:
            status = (
                error.response.status_code
                if error.response is not None
                else None
            )

            if status in (500, 502, 503, 504):
                raise SearchTemporaryError(
                    "Dịch vụ Tavily tạm thời gặp lỗi."
                ) from None

            raise SearchToolError(
                "Tavily trả về lỗi HTTP không được retry."
            ) from None

        except requests.exceptions.JSONDecodeError:
            raise SearchResponseDataError(
                "Tavily trả về dữ liệu JSON không hợp lệ."
            ) from None

        except requests.exceptions.RequestException:
            raise SearchToolError(
                "Yêu cầu tới Tavily thất bại."
            ) from None

def fetch_with_retry(
    query: str,
    max_results: int,
    api_key: str,
    deadline: float,
) -> dict:
    for attempt in range(2):
        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise SearchDeadlineExceeded(
                "Tìm kiếm đã vượt thời hạn tổng 22 giây."
            )

        attempt_timeout = min(10.0, remaining)

        try:
            with enforce_timeout(
                seconds=attempt_timeout,
                error_type=SearchTimeoutError,
                message="Lần tìm kiếm vượt thời gian cho phép.",
            ):
                return fetch_search_results(
                    query=query,
                    max_results=max_results,
                    api_key=api_key,
                    timeout=attempt_timeout,
                )

        except SearchTemporaryError:
            remaining = deadline - time.monotonic()

            if remaining <= 0:
                raise SearchDeadlineExceeded(
                    "Tìm kiếm đã vượt thời hạn tổng 22 giây."
                ) from None

            # attempt=1 là lần thử thứ hai: không thử tiếp.
            if attempt == 1:
                raise

            # Không còn đủ thời gian chờ trước retry.
            if remaining <= 1.0:
                raise SearchDeadlineExceeded(
                    "Không còn đủ thời gian để retry."
                ) from None

            time.sleep(1.0)

    raise SearchToolError("Không thể hoàn thành tìm kiếm.")
def normalize_search_results(raw_results: object, max_results: int = 3) -> list[SearchResult]:
    limit = SearchInput(
        query="abc",
        max_input=max_results,
    ).max_input

    if not isinstance(raw_results , list):
        raise SearchResponseDataError("Response search must be list !")
    if not raw_results:
        return []

    normalized: list[SearchInput] = []
    seen_urls: set[str] = set()

    for item in raw_results:
        if not isinstance(item , dict):
            continue
        url = item.get("url")
        content = item.get("content")
        title = item.get("title")

        if not isinstance(url , str):
            continue
        if not isinstance(content , str):
            continue
        url = url.strip()
        content = content.strip()

        if not url or not content:
            continue

        if title is None:
            title = ""

        try:
            result = SearchResult.model_validate({
               "title": title,
               "url": url,
               "content": content[:3000],
            })
        except ValidationError:
            continue

        if url in seen_urls:
            continue

        seen_urls.add(url)
        normalized.append(result)

        if len(normalized) >= limit:
            break

    if not normalized:
        raise SearchResponseDataError(
            "Phản hồi có kết quả nhưng không có kết quả hợp lệ."
        )

    return normalized

def search_travel_info(
    query: str,
    api_key: str,
    max_results: int = 3,
) -> SearchResponse:
    deadline = time.monotonic() + 22.0

    with enforce_timeout(
        seconds=22.0,
        error_type=SearchDeadlineExceeded,
        message="Tìm kiếm đã vượt thời hạn tổng 22 giây.",
    ):
        search_input = SearchInput(
            query=query,
            max_input=max_results,
        )

        if not isinstance(api_key, str) or not api_key.strip():
            raise SearchConfigurationError(
                "Chưa cấu hình TAVILY_API_KEY."
            )

        searched_at = datetime.now(timezone.utc)

        raw_response = fetch_with_retry(
            query=search_input.query,
            max_results=search_input.max_input,
            api_key=api_key.strip(),
            deadline=deadline,
        )

        if not isinstance(raw_response, dict):
            raise SearchResponseDataError(
                "Phản hồi Tavily phải là dictionary."
            )

        results = normalize_search_results(
            raw_results=raw_response.get("results"),
            max_results=search_input.max_input,
        )

        response = SearchResponse(
            query=search_input.query,
            searched_at=searched_at,
            results=results,
        )

        if time.monotonic() >= deadline:
            raise SearchDeadlineExceeded(
                "Tìm kiếm đã vượt thời hạn tổng 22 giây."
            )

        return response


if __name__ == '__main__':
    response = fetch_search_results(
        query="Strasbourg museums",
        max_results=3,
        api_key=api_key,
    )
