"""Filtering, redaction, and classification helpers for Browser Agent observations."""

from dataclasses import dataclass
import json
import re
from typing import Iterable
from urllib.parse import unquote, urlsplit

from .contracts import BrowserObservation, HandoffSignal

HANDOFF_SIGNAL_ORDER: tuple[HandoffSignal, ...] = (
    "login",
    "2fa",
    "captcha",
    "payment",
    "sensitive_input",
)

_ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\ufeff]")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f\xa0]")
_WHITESPACE_RE = re.compile(r"\s+")
_TOKEN_PARAM_SEGMENT_RE = re.compile(
    r"^(?:token|auth|session|key|code|secret|password|csrf|jwt)=",
    re.IGNORECASE,
)
_OPAQUE_SECRET_SEGMENT_RE = re.compile(r"^(?=.*[A-Za-z])(?=.*\d)[A-Za-z0-9_-]{32,}$")
_EMBEDDED_URL_RE = re.compile(r"https?://[^\s<>'\"`]+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_CARD_DIGITS_RE = re.compile(r"(?<!\d)(?:\d[ -]?){12,18}\d(?!\d)")
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|token|auth|secret|csrf|session|api_key|apikey|cvv|cvc|otp|code)\s*[:=]\s*([^\s&,;]+)"
)

_NON_VALUE_INPUT_TYPES = frozenset({"button", "submit", "reset", "image"})
_CARD_CHECK_EXCLUDED_INPUT_TYPES = frozenset({"button", "submit", "reset", "image", "checkbox", "radio"})
_CLICKABLE_TAGS = frozenset({"button", "a"})

_TWO_FA_TERMS = (
    "otp",
    "2fa",
    "mfa",
    "totp",
    "one-time",
    "one time",
    "verification code",
    "mã xác thực",
    "ma xac thuc",
    "mã otp",
    "ma otp",
    "code de vérification",
)

_LOGIN_TERMS = (
    "password",
    "passwd",
    "pwd",
    "passcode",
    "mật khẩu",
    "mat khau",
    "mot de passe",
)

_PAYMENT_INPUT_TERMS = (
    "card_number",
    "card-number",
    "cardnumber",
    "credit card",
    "debit card",
    "số thẻ",
    "so the",
    "cvv",
    "cvc",
    "csc",
    "iban",
    "bic",
    "swift",
    "cardholder",
    "numéro de carte",
    "expiry",
)

_OTHER_SENSITIVE_TERMS = (
    "email",
    "e-mail",
    "phone",
    "telephone",
    "điện thoại",
    "dien thoai",
    "passport",
    "hộ chiếu",
    "ho chieu",
    "cccd",
    "cmnd",
    "ssn",
    "csrf",
    "api_key",
    "apikey",
    "access_token",
    "auth_token",
    "refresh_token",
    "session_id",
    "secret",
    "private_key",
)

_PAYMENT_CLICK_TERMS = (
    "thanh toán",
    "thanh toan",
    "trả tiền",
    "tra tien",
    "đặt và trả",
    "dat va tra",
    "mua ngay",
    "xác nhận thanh toán",
    "pay",
    "pay now",
    "checkout",
    "check out",
    "complete purchase",
    "confirm booking",
    "place order",
    "buy now",
    "payer",
    "réserver et payer",
    "commander",
)

_PAYMENT_PATH_SEGMENTS = frozenset({"pay", "payment", "payments", "checkout", "billing"})


@dataclass(frozen=True)
class FieldClassification:
    is_sensitive: bool
    is_payment: bool
    handoff_signals: tuple[HandoffSignal, ...] = ()


def order_handoff_signals(signals: Iterable[HandoffSignal]) -> tuple[HandoffSignal, ...]:
    present = set(signals)
    return tuple(signal for signal in HANDOFF_SIGNAL_ORDER if signal in present)


def normalize_display_text(text: str | None, *, max_length: int = 240) -> str:
    if not text:
        return ""
    cleaned = _ZERO_WIDTH_RE.sub("", text)
    cleaned = _CONTROL_RE.sub(" ", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if max_length < 1:
        return ""
    if len(cleaned) <= max_length:
        return cleaned
    if max_length == 1:
        return cleaned[:1]
    return cleaned[: max_length - 1].rstrip() + "…"


def sanitize_input_value(value: str | None, *, max_length: int = 240) -> str:
    if value is None:
        return ""
    cleaned = _ZERO_WIDTH_RE.sub("", value)
    cleaned = _CONTROL_RE.sub(" ", cleaned)
    if max_length < 1:
        return ""
    if len(cleaned) <= max_length:
        return cleaned
    if max_length == 1:
        return cleaned[:1]
    return cleaned[: max_length - 1].rstrip() + "…"


def sanitize_observation_url(raw_url: str) -> str:
    if not isinstance(raw_url, str):
        return ""
    stripped = raw_url.strip()
    if not stripped:
        return ""
    if stripped.lower() == "about:blank":
        return "about:blank"
    try:
        parsed = urlsplit(stripped)
        port = parsed.port
    except ValueError:
        return ""
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return ""
    host = parsed.hostname
    if not host:
        return ""
    host = host.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    default_port = 443 if scheme == "https" else 80
    port_part = f":{port}" if port is not None and port != default_port else ""

    raw_path = parsed.path or "/"
    sanitized_segments: list[str] = []
    for segment in raw_path.split("/"):
        base_segment = segment.split(";", 1)[0]
        if not base_segment:
            sanitized_segments.append("")
            continue
        decoded = unquote(base_segment)
        if (
            any(char in decoded for char in "@%/?#;\\")
            or _CONTROL_RE.search(decoded)
            or _TOKEN_PARAM_SEGMENT_RE.match(decoded)
            or _OPAQUE_SECRET_SEGMENT_RE.match(decoded)
        ):
            sanitized_segments.append("[redacted]")
        else:
            sanitized_segments.append(base_segment)
    clean_path = "/".join(sanitized_segments)
    if not clean_path.startswith("/"):
        clean_path = "/" + clean_path
    return f"{scheme}://{host}{port_part}{clean_path}"


def _build_phrase_pattern(terms: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(terms, key=len, reverse=True)
    parts = [rf"(?<![\w]){re.escape(term)}(?![\w])" for term in ordered]
    return re.compile("|".join(parts), re.IGNORECASE)


_TWO_FA_RE = _build_phrase_pattern(_TWO_FA_TERMS)
_LOGIN_RE = _build_phrase_pattern(_LOGIN_TERMS)
_PAYMENT_INPUT_RE = _build_phrase_pattern(_PAYMENT_INPUT_TERMS)
_OTHER_SENSITIVE_RE = _build_phrase_pattern(_OTHER_SENSITIVE_TERMS)
_PAYMENT_CLICK_RE = _build_phrase_pattern(_PAYMENT_CLICK_TERMS)


def _normalize_haystack(values: tuple[str, ...]) -> str:
    # Replace underscores and hyphens only for token matching alongside original forms
    normalized_parts = []
    for value in values:
        if not value:
            continue
        folded = normalize_display_text(value, max_length=240).casefold()
        normalized_parts.append(folded)
        if "_" in folded or "-" in folded:
            normalized_parts.append(folded.replace("_", " ").replace("-", " "))
    return " ".join(normalized_parts)


def _url_targets_payment(raw_url: str) -> bool:
    if not raw_url:
        return False
    try:
        parsed = urlsplit(raw_url.strip())
    except ValueError:
        return False
    segments = [seg.split(";", 1)[0].casefold() for seg in unquote(parsed.path or "").split("/") if seg]
    return any(segment in _PAYMENT_PATH_SEGMENTS for segment in segments)


def classify_control(
    *,
    tag_name: str,
    input_type: str = "",
    name: str = "",
    dom_id: str = "",
    autocomplete: str = "",
    label: str = "",
    aria_label: str = "",
    placeholder: str = "",
    href: str = "",
    form_action: str = "",
) -> FieldClassification:
    """Classify a DOM control without ever reading data-testid."""
    tag = (tag_name or "").strip().lower()
    itype = (input_type or "").strip().lower()
    ac_tokens = {tok.strip().lower() for tok in (autocomplete or "").split() if tok.strip()}

    # Hidden inputs (e.g. csrf_token) are redacted without emitting noisy handoff signals.
    if tag == "input" and itype == "hidden":
        return FieldClassification(is_sensitive=True, is_payment=False, handoff_signals=())

    haystack = _normalize_haystack((name, dom_id, label, aria_label, placeholder))
    is_value_control = (tag in {"textarea", "select"}) or (
        tag == "input" and itype not in _NON_VALUE_INPUT_TYPES
    )
    is_card_value_control = (tag in {"textarea", "select"}) or (
        tag == "input" and itype not in _CARD_CHECK_EXCLUDED_INPUT_TYPES
    )
    is_clickable_control = (tag in _CLICKABLE_TAGS) or (
        tag == "input" and itype in {"submit", "button", "reset", "image"}
    )

    if is_value_control:
        if "one-time-code" in ac_tokens or _TWO_FA_RE.search(haystack):
            return FieldClassification(
                is_sensitive=True,
                is_payment=False,
                handoff_signals=("2fa", "sensitive_input"),
            )
        if (
            itype == "password"
            or bool(ac_tokens & {"current-password", "new-password", "username"})
            or _LOGIN_RE.search(haystack)
        ):
            return FieldClassification(
                is_sensitive=True,
                is_payment=False,
                handoff_signals=("login", "sensitive_input"),
            )
        if is_card_value_control and (
            any(tok.startswith("cc-") for tok in ac_tokens)
            or bool(ac_tokens & {"transaction-amount", "transaction-currency"})
            or _PAYMENT_INPUT_RE.search(haystack)
        ):
            return FieldClassification(
                is_sensitive=True,
                is_payment=True,
                handoff_signals=("payment", "sensitive_input"),
            )
        if (
            itype in {"email", "tel"}
            or bool(ac_tokens & {"email", "tel", "tel-national", "passport"})
            or _OTHER_SENSITIVE_RE.search(haystack)
        ):
            return FieldClassification(
                is_sensitive=True,
                is_payment=False,
                handoff_signals=("sensitive_input",),
            )

    if is_clickable_control:
        click_haystack = _normalize_haystack((label, aria_label, name, dom_id))
        if (
            _PAYMENT_CLICK_RE.search(click_haystack)
            or _url_targets_payment(href)
            or _url_targets_payment(form_action)
        ):
            return FieldClassification(
                is_sensitive=False,
                is_payment=True,
                handoff_signals=("payment",),
            )

    return FieldClassification(is_sensitive=False, is_payment=False, handoff_signals=())


def serialize_observation(observation: BrowserObservation) -> dict[str, object]:
    """Convert a sanitized BrowserObservation into a JSON-safe dictionary."""
    clean_url = sanitize_observation_url(observation.url)
    if observation.url != clean_url:
        raise ValueError("Observation URL must be sanitized before serialization")
    return {
        "tab_id": observation.tab_id,
        "url": clean_url,
        "snapshot_id": observation.snapshot_id,
        "elements": [
            {
                "element_id": element.element_id,
                "role": element.role,
                "label": element.label,
                "value": element.value,
                "disabled": element.disabled,
                "checked": element.checked,
                "result_id": element.result_id,
            }
            for element in observation.elements
        ],
        "results": [
            {
                "result_id": card.result_id,
                "title": card.title,
                "price_text": card.price_text,
                "details": card.details,
                "action_element_ids": list(card.action_element_ids),
            }
            for card in observation.results
        ],
        "handoff_signals": list(observation.handoff_signals),
        "redacted_field_count": observation.redacted_field_count,
    }


def observation_to_log_json(observation: BrowserObservation) -> str:
    # Logs retain diagnostics without including form values or page-authored text.
    return json.dumps({
        "tab_id": observation.tab_id,
        "snapshot_id": observation.snapshot_id,
        "element_count": len(observation.elements),
        "result_count": len(observation.results),
        "handoff_signals": observation.handoff_signals,
        "redacted_field_count": observation.redacted_field_count,
    }, ensure_ascii=False)


def redact_for_log(text: str, *, max_length: int = 160) -> str:
    """Redact URLs, card-like digit runs, and secret key/value pairs for safe logging."""
    if not text:
        return ""
    redacted = _EMBEDDED_URL_RE.sub(
        lambda match: sanitize_observation_url(match.group(0)) or "[redacted-url]",
        text,
    )
    redacted = _KV_SECRET_RE.sub(lambda match: f"{match.group(1)}=[redacted]", redacted)
    redacted = _CARD_DIGITS_RE.sub("[redacted-digits]", redacted)
    redacted = _EMAIL_RE.sub("[redacted-email]", redacted)
    return normalize_display_text(redacted, max_length=max_length)
