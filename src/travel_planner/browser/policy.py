"""Default-deny permission policy for Browser Agent actions and redirects."""

from dataclasses import dataclass
import ipaddress
from typing import Callable, Literal, Mapping, Sequence
from urllib.parse import unquote, urljoin, urlsplit

from .contracts import ActionKind, BrowserAction, PermissionDecision
from .sanitizer import classify_control, normalize_display_text

CODE_ALLOWED = "ALLOWED"
CODE_CONTROLLER_NOT_ACTIVE = "CONTROLLER_NOT_ACTIVE"
CODE_UNKNOWN_TAB = "UNKNOWN_TAB"
CODE_STALE_SNAPSHOT = "STALE_SNAPSHOT"
CODE_URL_INVALID = "URL_INVALID"
CODE_SCHEME_NOT_ALLOWED = "SCHEME_NOT_ALLOWED"
CODE_DOMAIN_NOT_ALLOWED = "DOMAIN_NOT_ALLOWED"
CODE_REDIRECT_NOT_ALLOWED = "REDIRECT_NOT_ALLOWED"
CODE_REDIRECT_LIMIT_EXCEEDED = "REDIRECT_LIMIT_EXCEEDED"
CODE_ACTION_KIND_NOT_ALLOWED = "ACTION_KIND_NOT_ALLOWED"
CODE_UNKNOWN_ELEMENT = "UNKNOWN_ELEMENT"
CODE_DISABLED_ELEMENT = "DISABLED_ELEMENT"
CODE_SENSITIVE_ELEMENT = "SENSITIVE_ELEMENT"
CODE_PAYMENT_ELEMENT = "PAYMENT_ELEMENT"
CODE_ELEMENT_ROLE_MISMATCH = "ELEMENT_ROLE_MISMATCH"
CODE_FIELD_NOT_ALLOWED = "FIELD_NOT_ALLOWED"

_FILLABLE_ROLES = frozenset({"textbox", "searchbox", "spinbutton"})
_CLICKABLE_ROLES = frozenset({"button", "link", "checkbox", "radio"})
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def normalize_policy_label(label: str) -> str:
    return normalize_display_text(label, max_length=240).casefold()


def _has_control_chars(value: str) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in value)


def _is_ip_literal(host: str) -> bool:
    cleaned = host.strip("[]")
    try:
        ipaddress.ip_address(cleaned)
    except ValueError:
        return False
    return True


@dataclass(frozen=True)
class ElementTargetMeta:
    """Internal target metadata kept outside LLM context and logs."""

    element_id: str
    role: str
    label: str
    tag_name: str
    input_type: str = ""
    disabled: bool = False
    readonly: bool = False
    is_sensitive: bool = False
    is_payment: bool = False
    href: str | None = None
    form_action: str | None = None
    result_id: str | None = None
    locator_selector: str = ""


@dataclass(frozen=True)
class OriginRule:
    scheme: Literal["https", "http"] = "https"
    host: str = ""
    allow_subdomains: bool = False
    port: int | None = None
    allowed_path_prefixes: tuple[str, ...] = ("/",)
    exact_paths: bool = False

    def __post_init__(self) -> None:
        if self.scheme not in ("https", "http"):
            raise ValueError("OriginRule scheme must be 'https' or 'http'")
        host = (self.host or "").strip().lower()
        if (
            not host
            or any(ch in host for ch in ("/", ":", "@"))
            or any(ch.isspace() for ch in host)
            or host.startswith(".")
            or host.endswith(".")
        ):
            raise ValueError("OriginRule requires a valid hostname")
        if self.port is not None and not (1 <= self.port <= 65535):
            raise ValueError("OriginRule port must be between 1 and 65535")
        prefixes = tuple(self.allowed_path_prefixes)
        if not prefixes or any(not isinstance(p, str) or not p.startswith("/") for p in prefixes):
            raise ValueError("OriginRule path prefixes must start with '/'")
        object.__setattr__(self, "host", host)
        object.__setattr__(self, "allowed_path_prefixes", prefixes)

    @classmethod
    def loopback(
        cls,
        port: int,
        *,
        allowed_path_prefixes: tuple[str, ...] = ("/",),
        exact_paths: bool = False,
    ) -> "OriginRule":
        return cls(
            scheme="http",
            host="127.0.0.1",
            allow_subdomains=False,
            port=port,
            allowed_path_prefixes=allowed_path_prefixes,
            exact_paths=exact_paths,
        )


@dataclass(frozen=True)
class BrowserPolicy:
    allowed_origins: tuple[OriginRule, ...] = ()
    allowed_tab_ids: frozenset[str] = frozenset()
    allowed_action_kinds: frozenset[ActionKind] = frozenset({"navigate", "click", "fill"})
    allowed_fill_labels: frozenset[str] = frozenset()
    allowed_click_labels: frozenset[str] = frozenset()
    max_redirects: int = 5
    max_fill_length: int = 200

    def __post_init__(self) -> None:
        object.__setattr__(self, "allowed_origins", tuple(self.allowed_origins))
        object.__setattr__(self, "allowed_tab_ids", frozenset(self.allowed_tab_ids))
        object.__setattr__(self, "allowed_action_kinds", frozenset(self.allowed_action_kinds))
        norm_fill = frozenset(
            label for raw in self.allowed_fill_labels if (label := normalize_policy_label(raw))
        )
        norm_click = frozenset(
            label for raw in self.allowed_click_labels if (label := normalize_policy_label(raw))
        )
        object.__setattr__(self, "allowed_fill_labels", norm_fill)
        object.__setattr__(self, "allowed_click_labels", norm_click)
        if self.max_redirects < 0:
            raise ValueError("max_redirects must be non-negative")
        if self.max_fill_length < 1:
            raise ValueError("max_fill_length must be positive")


def _host_matches_rule(host: str, rule: OriginRule) -> bool:
    if host == rule.host:
        return True
    if rule.allow_subdomains and not _is_ip_literal(rule.host) and not _is_ip_literal(host):
        return host.endswith("." + rule.host)
    return False


def _path_matches_rule(decoded_path: str, rule: OriginRule) -> bool:
    for prefix in rule.allowed_path_prefixes:
        if prefix == "/":
            if decoded_path.startswith("/"):
                return True
            continue
        clean_prefix = prefix.rstrip("/")
        if decoded_path == clean_prefix or decoded_path.startswith(clean_prefix + "/"):
            return True
    return False


def check_url_allowed(url: str, policy: BrowserPolicy) -> PermissionDecision:
    """Validate a single URL against policy allowlists without leaking raw URLs."""
    if not isinstance(url, str) or not url or "\\" in url or any(ch.isspace() for ch in url) or _has_control_chars(url):
        return PermissionDecision(False, CODE_URL_INVALID, "URL is missing or malformed")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError:
        return PermissionDecision(False, CODE_URL_INVALID, "URL could not be parsed safely")

    if not parsed.scheme:
        return PermissionDecision(False, CODE_URL_INVALID, "URL must include a scheme")
    scheme = parsed.scheme.lower()
    if scheme not in ("http", "https"):
        return PermissionDecision(False, CODE_SCHEME_NOT_ALLOWED, "URL scheme is not permitted")

    if parsed.username is not None or parsed.password is not None:
        return PermissionDecision(False, CODE_URL_INVALID, "URL userinfo is not permitted")
    host = parsed.hostname
    if not host:
        return PermissionDecision(False, CODE_URL_INVALID, "URL host is missing")
    host = host.lower()

    effective_port = port if port is not None else (443 if scheme == "https" else 80)
    decoded_path = unquote(parsed.path or "/")
    if (
        _has_control_chars(decoded_path)
        or any(ch in decoded_path for ch in "\\%?#;")
        or decoded_path.count("/") != (parsed.path or "/").count("/")
        or {".", ".."}.intersection(decoded_path.split("/"))
    ):
        return PermissionDecision(False, CODE_URL_INVALID, "URL path traversal is not permitted")

    if not policy.allowed_origins:
        return PermissionDecision(False, CODE_DOMAIN_NOT_ALLOWED, "No origin is allowlisted")

    matched_host_wrong_scheme = False
    for rule in policy.allowed_origins:
        if not _host_matches_rule(host, rule):
            continue
        rule_default_port = 443 if rule.scheme == "https" else 80
        rule_port = rule.port if rule.port is not None else rule_default_port
        if rule.scheme != scheme:
            matched_host_wrong_scheme = True
            continue
        if effective_port != rule_port:
            continue
        path_allowed = (
            parsed.path in rule.allowed_path_prefixes and not parsed.query and not parsed.fragment
            if rule.exact_paths else _path_matches_rule(decoded_path, rule)
        )
        if path_allowed:
            if classify_control(tag_name="a", href=decoded_path).is_payment:
                return PermissionDecision(False, CODE_PAYMENT_ELEMENT, "Payment destination is blocked")
            return PermissionDecision(True, CODE_ALLOWED, "URL matches allowlisted origin")

    if matched_host_wrong_scheme:
        return PermissionDecision(False, CODE_SCHEME_NOT_ALLOWED, "URL scheme does not match rule")
    return PermissionDecision(False, CODE_DOMAIN_NOT_ALLOWED, "URL origin or path is not allowlisted")


def resolve_redirect_target(source_url: str, location_header: str) -> str | None:
    if not isinstance(location_header, str):
        return None
    if not location_header.strip() or _has_control_chars(location_header):
        return None
    if not isinstance(source_url, str) or not source_url.strip():
        return None
    try:
        cleaned_location = location_header.strip()
        if "\\" in cleaned_location or cleaned_location.startswith("///"):
            return None
        return urljoin(source_url, cleaned_location)
    except ValueError:
        return None


def check_redirect_hop(
    *,
    source_url: str,
    location_header: str,
    policy: BrowserPolicy,
    hop_index: int = 1,
) -> PermissionDecision:
    if hop_index < 1 or hop_index > policy.max_redirects:
        return PermissionDecision(
            False,
            CODE_REDIRECT_LIMIT_EXCEEDED,
            "Redirect hop count exceeded policy limit",
        )
    source_decision = check_url_allowed(source_url, policy)
    if not source_decision.allowed:
        return source_decision
    target_url = resolve_redirect_target(source_url, location_header)
    if target_url is None:
        return PermissionDecision(False, CODE_URL_INVALID, "Redirect location header is invalid")
    target_decision = check_url_allowed(target_url, policy)
    if not target_decision.allowed:
        return PermissionDecision(
            False,
            CODE_REDIRECT_NOT_ALLOWED,
            "Redirect target is outside allowed policy",
        )
    return PermissionDecision(True, CODE_ALLOWED, "Redirect target is permitted")


def check_redirect_chain(urls: Sequence[str], policy: BrowserPolicy) -> PermissionDecision:
    if not urls:
        return PermissionDecision(False, CODE_URL_INVALID, "Redirect chain cannot be empty")
    initial_decision = check_url_allowed(urls[0], policy)
    if not initial_decision.allowed:
        return initial_decision
    if len(urls) - 1 > policy.max_redirects:
        return PermissionDecision(
            False,
            CODE_REDIRECT_LIMIT_EXCEEDED,
            "Redirect chain exceeded policy limit",
        )
    for hop_url in urls[1:]:
        if not check_url_allowed(hop_url, policy).allowed:
            return PermissionDecision(
                False,
                CODE_REDIRECT_NOT_ALLOWED,
                "Redirect chain contains an unauthorized destination",
            )
    return PermissionDecision(True, CODE_ALLOWED, "Redirect chain is permitted")


@dataclass(frozen=True)
class RedirectHopResponse:
    status: int
    headers: Mapping[str, str]
    body: bytes = b""


@dataclass(frozen=True)
class PreflightNavigationResult:
    decision: PermissionDecision
    final_url: str
    visited_urls: tuple[str, ...]
    final_response: RedirectHopResponse | None = None


def _get_header_ci(headers: Mapping[str, str], name: str) -> str | None:
    target = name.lower()
    for key, value in headers.items():
        if key.lower() == target:
            return value
    return None


def preflight_navigate_with_policy(
    initial_url: str,
    *,
    policy: BrowserPolicy,
    fetch_single_hop: Callable[[str], RedirectHopResponse],
) -> PreflightNavigationResult:
    """Follow redirects one hop at a time, blocking unauthorized targets before fetching."""
    initial_decision = check_url_allowed(initial_url, policy)
    if not initial_decision.allowed:
        return PreflightNavigationResult(
            decision=initial_decision,
            final_url=initial_url if isinstance(initial_url, str) else "",
            visited_urls=(),
            final_response=None,
        )

    current_url = initial_url
    visited: list[str] = []
    hop_count = 0

    while True:
        response = fetch_single_hop(current_url)
        visited.append(current_url)
        if response.status not in _REDIRECT_STATUSES:
            return PreflightNavigationResult(
                decision=PermissionDecision(True, CODE_ALLOWED, "Navigation permitted"),
                final_url=current_url,
                visited_urls=tuple(visited),
                final_response=response,
            )

        location = _get_header_ci(response.headers, "location")
        if not location or not location.strip():
            return PreflightNavigationResult(
                decision=PermissionDecision(False, CODE_URL_INVALID, "Redirect missing location"),
                final_url=current_url,
                visited_urls=tuple(visited),
                final_response=None,
            )

        hop_count += 1
        hop_decision = check_redirect_hop(
            source_url=current_url,
            location_header=location,
            policy=policy,
            hop_index=hop_count,
        )
        if not hop_decision.allowed:
            return PreflightNavigationResult(
                decision=hop_decision,
                final_url=current_url,
                visited_urls=tuple(visited),
                final_response=None,
            )
        current_url = resolve_redirect_target(current_url, location) or ""


def evaluate_action(
    action: BrowserAction,
    *,
    policy: BrowserPolicy,
    controller_active: bool = True,
    active_snapshot_id: str | None,
    current_url: str | None,
    targets: Mapping[str, ElementTargetMeta] | None = None,
) -> PermissionDecision:
    """Default-deny permission check for a single BrowserAction."""
    if not isinstance(action, BrowserAction):
        return PermissionDecision(False, CODE_ACTION_KIND_NOT_ALLOWED, "Invalid action object")
    if not controller_active:
        return PermissionDecision(False, CODE_CONTROLLER_NOT_ACTIVE, "Controller is not active")
    if action.tab_id not in policy.allowed_tab_ids:
        return PermissionDecision(False, CODE_UNKNOWN_TAB, "Tab is not permitted by policy")
    if not active_snapshot_id or action.snapshot_id != active_snapshot_id:
        return PermissionDecision(False, CODE_STALE_SNAPSHOT, "Snapshot is no longer active")
    if action.kind not in policy.allowed_action_kinds:
        return PermissionDecision(False, CODE_ACTION_KIND_NOT_ALLOWED, "Action kind is blocked")

    if action.kind == "navigate":
        if (
            current_url is not None
            and current_url.strip()
            and current_url.strip().lower() != "about:blank"
        ):
            cur_decision = check_url_allowed(current_url, policy)
            if not cur_decision.allowed:
                return cur_decision
        return check_url_allowed(action.url or "", policy)

    if not current_url or not current_url.strip() or current_url.strip().lower() == "about:blank":
        return PermissionDecision(False, CODE_URL_INVALID, "Active tab has no permitted page URL")
    current_decision = check_url_allowed(current_url, policy)
    if not current_decision.allowed:
        return current_decision

    if targets is None or action.element_id not in targets:
        return PermissionDecision(False, CODE_UNKNOWN_ELEMENT, "Target element is not in snapshot")
    target = targets[action.element_id]
    if target.element_id != action.element_id:
        return PermissionDecision(False, CODE_UNKNOWN_ELEMENT, "Target element identity mismatch")

    recheck = classify_control(
        tag_name=target.tag_name,
        input_type=target.input_type,
        label=target.label,
        href=target.href or "",
        form_action=target.form_action or "",
    )
    if target.is_payment or recheck.is_payment:
        return PermissionDecision(False, CODE_PAYMENT_ELEMENT, "Payment action is blocked")
    if target.is_sensitive or recheck.is_sensitive:
        return PermissionDecision(False, CODE_SENSITIVE_ELEMENT, "Sensitive field is blocked")
    if target.disabled or (action.kind == "fill" and target.readonly):
        return PermissionDecision(False, CODE_DISABLED_ELEMENT, "Target element is not editable")

    if action.kind == "fill":
        editable_combobox = (
            target.role == "combobox" and target.tag_name == "input"
            and target.input_type in ("text", "search")
        )
        if target.role not in _FILLABLE_ROLES and not editable_combobox:
            return PermissionDecision(
                False,
                CODE_ELEMENT_ROLE_MISMATCH,
                "Element role does not permit fill",
            )
    elif action.kind == "click":
        if target.role not in _CLICKABLE_ROLES and not (
            target.role == "option" and target.tag_name == "button" and target.input_type == "button"
        ):
            return PermissionDecision(
                False,
                CODE_ELEMENT_ROLE_MISMATCH,
                "Element role does not permit click",
            )
        for destination in (target.href, target.form_action):
            if destination:
                resolved = resolve_redirect_target(current_url, destination)
                decision = check_url_allowed(resolved or "", policy)
                if not decision.allowed:
                    return decision

    norm_label = normalize_policy_label(target.label)
    if not norm_label:
        return PermissionDecision(False, CODE_FIELD_NOT_ALLOWED, "Element has no permitted label")

    if action.kind == "fill":
        if norm_label not in policy.allowed_fill_labels:
            return PermissionDecision(
                False,
                CODE_FIELD_NOT_ALLOWED,
                "Field label is not in fill allowlist",
            )
        if action.value is None or len(action.value) > policy.max_fill_length or "\x00" in action.value:
            return PermissionDecision(
                False,
                CODE_FIELD_NOT_ALLOWED,
                "Fill value violates policy constraints",
            )
    else:
        if norm_label not in policy.allowed_click_labels:
            return PermissionDecision(
                False,
                CODE_FIELD_NOT_ALLOWED,
                "Control label is not in click allowlist",
            )

    return PermissionDecision(True, CODE_ALLOWED, "Action is permitted by policy")
