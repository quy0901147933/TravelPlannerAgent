"""Semantic DOM observation and sensitive-data filtering for Browser Agent."""

from dataclasses import dataclass
from html.parser import HTMLParser
import re
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Mapping

from .contracts import BrowserElement, BrowserObservation, BrowserResultCard, HandoffSignal
from .policy import ElementTargetMeta, resolve_redirect_target
from .sanitizer import (
    classify_control,
    redact_for_log,
    order_handoff_signals,
    sanitize_observation_url,
)

if TYPE_CHECKING:
    from playwright.sync_api import Locator, Page

_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)
_IGNORED_CONTENT_TAGS = frozenset({"script", "style", "noscript", "template"})
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_INTERACTIVE_SKIP_BLOCK_TAGS = frozenset({"button", "a", "input", "select", "textarea", "label"})
_TEXT_BLOCK_TAGS = frozenset({"p", "span", "div", "li", "strong", "em", "small", "data", "dd", "dt"})
_ALLOWED_EXPLICIT_ROLES = frozenset(
    {"textbox", "searchbox", "spinbutton", "combobox", "button", "link", "checkbox", "radio"}
)
_VALUE_ROLES = frozenset({"textbox", "searchbox", "spinbutton", "combobox"})
_CHECKABLE_ROLES = frozenset({"checkbox", "radio"})

_PRICE_RE = re.compile(
    r"(?:(?:€|£|\$|\b(?:EUR|GBP|USD|CHF)\b)\s*\d{1,6}(?:[.,]\d{1,2})?"
    r"|\d{1,6}(?:[.,\s]\d{2,3})*\s*(?:€|£|\$|\b(?:EUR|GBP|USD|CHF)\b))",
    re.IGNORECASE,
)
_CAPTCHA_RE = re.compile(r"(recaptcha|hcaptcha|turnstile|captcha)", re.IGNORECASE)
_CAPTCHA_CLASS_ID_RE = re.compile(r"(g-recaptcha|h-captcha|cf-turnstile)", re.IGNORECASE)

_DOM_EXTRACTION_JS = r"""() => {
  const ALLOWED_ROLES = new Set([
    "textbox", "searchbox", "spinbutton", "combobox", "button", "link", "checkbox", "radio"
  ]);
  const HEADING_TAGS = new Set(["h1", "h2", "h3", "h4", "h5", "h6"]);
  const SKIP_TAGS = new Set(["script", "style", "noscript", "template"]);
  const BLOCK_TAGS = new Set(["p", "span", "div", "li", "strong", "em", "small", "data", "dd", "dt"]);
  const INTERACTIVE_BLOCK_TAGS = new Set(["button", "a", "input", "select", "textarea", "label"]);
  const CAPTCHA_RE = /(recaptcha|hcaptcha|turnstile|captcha)/i;
  const CAPTCHA_CLASS_ID_RE = /(g-recaptcha|h-captcha|cf-turnstile)/i;

  function xpathFor(el) {
    const parts = [];
    let cur = el;
    while (cur && cur.nodeType === 1) {
      const tag = cur.tagName.toLowerCase();
      let idx = 1;
      let sib = cur.previousElementSibling;
      while (sib) {
        if (sib.tagName.toLowerCase() === tag) idx += 1;
        sib = sib.previousElementSibling;
      }
      parts.push(`${tag}[${idx}]`);
      cur = cur.parentElement;
    }
    return `xpath=/${parts.reverse().join("/")}`;
  }

  function isHiddenSelf(el) {
    if (el.hasAttribute("hidden")) return true;
    const ariaHidden = el.getAttribute("aria-hidden");
    if (ariaHidden && ariaHidden.toLowerCase() === "true") return true;
    const style = window.getComputedStyle(el);
    if (style && (style.display === "none" || style.visibility === "hidden")) return true;
    return false;
  }

  function isHidden(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      if (isHiddenSelf(cur)) return true;
      cur = cur.parentElement;
    }
    return false;
  }

  function visibleText(el) {
    if (!el || SKIP_TAGS.has(el.tagName.toLowerCase()) || isHiddenSelf(el)) return "";
    let out = [];
    for (const child of el.childNodes) {
      if (child.nodeType === 3) {
        out.push(child.textContent || "");
      } else if (child.nodeType === 1) {
        const sub = visibleText(child);
        if (sub) out.push(sub);
      }
    }
    return out.join(" ").replace(/\s+/g, " ").trim();
  }

  function labelledByText(el) {
    const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean);
    if (!ids.length) return "";
    const parts = [];
    for (const id of ids) {
      const target = document.getElementById(id);
      if (target) {
        const txt = visibleText(target);
        if (txt) parts.push(txt);
      }
    }
    return parts.join(" ").trim();
  }

  function labelForElement(el) {
    const fromAriaIds = labelledByText(el);
    if (fromAriaIds) return fromAriaIds;
    const ariaLabel = (el.getAttribute("aria-label") || "").trim();
    if (ariaLabel) return ariaLabel;
    const tag = el.tagName.toLowerCase();
    const itype = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (el.id) {
        const lbl = Array.from(document.querySelectorAll("label[for]")).find(
          (node) => node.getAttribute("for") === el.id
        );
        if (lbl) {
          const txt = visibleText(lbl);
          if (txt) return txt;
        }
      }
      const parentLabel = el.closest("label");
      if (parentLabel) {
        const txt = visibleText(parentLabel);
        if (txt) return txt;
      }
      if (tag === "input" && (itype === "submit" || itype === "button" || itype === "reset")) {
        const val = (el.getAttribute("value") || "").trim();
        if (val) return val;
      }
      const ph = (el.getAttribute("placeholder") || "").trim();
      if (ph) return ph;
      const title = (el.getAttribute("title") || "").trim();
      if (title) return title;
      const name = (el.getAttribute("name") || "").trim();
      if (name) return name;
      return "";
    }
    const inner = visibleText(el);
    if (inner) return inner;
    return (el.getAttribute("title") || "").trim();
  }

  function isDisabled(el) {
    if (el.disabled || el.hasAttribute("disabled")) return true;
    const ariaDisabled = el.getAttribute("aria-disabled");
    if (ariaDisabled && ariaDisabled.toLowerCase() === "true") return true;
    let cur = el.parentElement;
    while (cur && cur.nodeType === 1) {
      if (cur.tagName.toLowerCase() === "fieldset" && cur.hasAttribute("disabled")) return true;
      cur = cur.parentElement;
    }
    return false;
  }

  function detectRole(el) {
    const explicit = (el.getAttribute("role") || "").trim().toLowerCase();
    if (ALLOWED_ROLES.has(explicit)) return explicit;
    const tag = el.tagName.toLowerCase();
    const itype = (el.getAttribute("type") || "").toLowerCase();
    if (tag === "button") return "button";
    if (tag === "a" && el.hasAttribute("href")) return "link";
    if (tag === "textarea") return "textbox";
    if (tag === "select") return "combobox";
    if (tag === "input") {
      if (itype === "submit" || itype === "button" || itype === "reset" || itype === "image") return "button";
      if (itype === "number") return "spinbutton";
      if (itype === "search") return "searchbox";
      if (itype === "checkbox") return "checkbox";
      if (itype === "radio") return "radio";
      return "textbox";
    }
    return "";
  }

  const allArticles = Array.from(document.querySelectorAll('article, [role="article"]')).filter(
    (el) => !isHidden(el)
  );
  const leafArticles = allArticles.filter(
    (el) => !allArticles.some((other) => other !== el && el.contains(other))
  );
  const articleIndexMap = new Map();
  const articles = leafArticles.map((art, i) => {
    const idx = i + 1;
    articleIndexMap.set(art, idx);
    let headingEl = null;
    let title = labelledByText(art) || (art.getAttribute("aria-label") || "").trim();
    if (!title) {
      headingEl = art.querySelector("h1, h2, h3, h4, h5, h6");
      if (headingEl && !isHidden(headingEl)) title = visibleText(headingEl);
    }
    const textBlocks = [];
    function walkArticle(node) {
      if (!node || node.nodeType !== 1) return;
      const tag = node.tagName.toLowerCase();
      if (SKIP_TAGS.has(tag) || isHiddenSelf(node)) return;
      if (headingEl && node === headingEl) return;
      if (node !== art && INTERACTIVE_BLOCK_TAGS.has(tag)) return;
      if (node !== art && HEADING_TAGS.has(tag) && !headingEl) return;
      if (node !== art && BLOCK_TAGS.has(tag)) {
        const hasChildBlock = Array.from(node.children).some((c) => {
          const ct = c.tagName.toLowerCase();
          return BLOCK_TAGS.has(ct) || HEADING_TAGS.has(ct) || INTERACTIVE_BLOCK_TAGS.has(ct);
        });
        if (!hasChildBlock) {
          const txt = visibleText(node);
          if (txt) textBlocks.push(txt);
          return;
        }
      }
      for (const child of node.children) walkArticle(child);
    }
    walkArticle(art);
    return { index: idx, title, text_blocks: textBlocks };
  });

  function articleIndexFor(el) {
    let cur = el;
    while (cur && cur.nodeType === 1) {
      if (articleIndexMap.has(cur)) return articleIndexMap.get(cur);
      cur = cur.parentElement;
    }
    return null;
  }

  const controls = [];
  const candidates = document.querySelectorAll(
    "input, textarea, select, button, a[href], [role]"
  );
  for (const el of candidates) {
    const tag = el.tagName.toLowerCase();
    const itype = (el.getAttribute("type") || "").toLowerCase();
    const role = detectRole(el);
    if (!role) continue;
    const isHiddenInput = tag === "input" && itype === "hidden";
    const hidden = isHidden(el);
    const form = el.form;
    const isSubmit = form && (
      (tag === "input" && ["submit", "image"].includes(el.type)) ||
      (tag === "button" && el.type === "submit")
    );
    let formAction = null;
    if (isSubmit) {
      const fa = (el.getAttribute("formaction") || "").trim();
      const parentFa = form ? (form.getAttribute("action") || "").trim() : "";
      formAction = fa ? el.formAction : (parentFa ? form.action : null);
    }
    let rawValue = null;
    if (tag === "select") {
      const sel = el.options && el.selectedIndex >= 0 ? el.options[el.selectedIndex] : null;
      rawValue = sel ? sel.value : "";
    } else if (tag === "input" || tag === "textarea") {
      rawValue = el.value != null ? String(el.value) : (el.getAttribute("value") || "");
    }
    const isCheckable = role === "checkbox" || role === "radio";
    controls.push({
      tag_name: tag,
      input_type: itype,
      role,
      name: el.getAttribute("name") || "",
      dom_id: el.id || "",
      autocomplete: el.getAttribute("autocomplete") || "",
      label: isHiddenInput ? "" : (
        labelForElement(el) || (location.hostname === "www.eurostar.com"
          && el.matches('[data-testid="header-bm-tabpanel-trains"] button[data-testid="adult-add"]')
          ? "Ajouter un adulte" : "")
      ),
      aria_label: el.getAttribute("aria-label") || "",
      placeholder: el.getAttribute("placeholder") || "",
      value: rawValue,
      disabled: isDisabled(el),
      readonly: Boolean(el.readOnly || el.hasAttribute("readonly")),
      checked: isCheckable
        ? (typeof el.checked === "boolean" ? el.checked : el.getAttribute("aria-checked"))
        : null,
      hidden: isHiddenInput ? true : hidden,
      is_hidden_input: isHiddenInput,
      href: tag === "a" && el.hasAttribute("href") ? el.href : null,
      form_action: formAction,
      article_index: articleIndexFor(el),
      locator_selector: xpathFor(el),
    });
  }

  let hasCaptcha = false;
  for (const frame of document.querySelectorAll("iframe")) {
    if (isHidden(frame) || !frame.getClientRects().length) continue;
    const src = frame.getAttribute("src") || "";
    const title = frame.getAttribute("title") || "";
    if (CAPTCHA_RE.test(src) || CAPTCHA_RE.test(title)) {
      hasCaptcha = true;
      break;
    }
  }
  if (!hasCaptcha) {
    for (const node of document.querySelectorAll("[id], [class]")) {
      if (isHidden(node)) continue;
      const cid = `${node.id || ""} ${node.getAttribute("class") || ""}`;
      if (CAPTCHA_CLASS_ID_RE.test(cid)) {
        hasCaptcha = true;
        break;
      }
    }
  }

  return {
    url: window.location.href,
    controls,
    articles,
    has_captcha: hasCaptcha,
    provider_session_paused: Array.from(document.querySelectorAll("h1, [role=heading]")).some(
      node => !isHidden(node) && node.textContent.trim() === "Your session is temporarily paused"
    ),
  };
}"""


@dataclass(frozen=True)
class ObservationBundle:
    """Sanitized observation paired with an immutable internal target map."""

    observation: BrowserObservation
    targets: Mapping[str, ElementTargetMeta]
    provider_session_paused: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.targets, MappingProxyType):
            object.__setattr__(self, "targets", MappingProxyType(dict(self.targets)))


class _Node:
    __slots__ = ("tag", "attrs", "parent", "children", "text_parts", "sibling_index")

    def __init__(
        self,
        tag: str,
        attrs: dict[str, str],
        parent: "_Node | None",
        sibling_index: int,
    ) -> None:
        self.tag = tag
        self.attrs = attrs
        self.parent = parent
        self.children: list[_Node] = []
        self.text_parts: list[str] = []
        self.sibling_index = sibling_index

    def attr(self, key: str, default: str = "") -> str:
        return self.attrs.get(key, default)

    def has_attr(self, key: str) -> bool:
        return key in self.attrs


class _DOMTreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Node("document", {}, None, 1)
        self._stack: list[_Node] = [self.root]
        self._ignored_depth = 0
        self.elements_by_id: dict[str, _Node] = {}
        self.labels_by_for: dict[str, _Node] = {}
        self.all_nodes: list[_Node] = []

    def _create_node(self, tag: str, attrs_list: list[tuple[str, str | None]]) -> _Node:
        attrs = {k.lower(): ("" if v is None else v) for k, v in attrs_list}
        parent = self._stack[-1]
        sib_idx = 1 + sum(1 for child in parent.children if child.tag == tag)
        node = _Node(tag, attrs, parent, sib_idx)
        parent.children.append(node)
        self.all_nodes.append(node)
        dom_id = attrs.get("id", "")
        if dom_id and dom_id not in self.elements_by_id:
            self.elements_by_id[dom_id] = node
        if tag == "label" and attrs.get("for") and attrs["for"] not in self.labels_by_for:
            self.labels_by_for[attrs["for"]] = node
        return node

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        node = self._create_node(lower, attrs)
        if lower in _VOID_TAGS:
            return
        self._stack.append(node)
        if lower in _IGNORED_CONTENT_TAGS:
            self._ignored_depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        lower = tag.lower()
        self._create_node(lower, attrs)

    def handle_endtag(self, tag: str) -> None:
        lower = tag.lower()
        if lower in _VOID_TAGS:
            return
        for pos in range(len(self._stack) - 1, 0, -1):
            if self._stack[pos].tag == lower:
                popped = self._stack[pos:]
                del self._stack[pos:]
                for node in popped:
                    if node.tag in _IGNORED_CONTENT_TAGS and self._ignored_depth > 0:
                        self._ignored_depth -= 1
                break

    def handle_data(self, data: str) -> None:
        if self._ignored_depth > 0 or not data:
            return
        self._stack[-1].text_parts.append(data)


def _xpath_for_node(node: _Node) -> str:
    parts: list[str] = []
    cur: _Node | None = node
    while cur is not None and cur.tag != "document":
        parts.append(f"{cur.tag}[{cur.sibling_index}]")
        cur = cur.parent
    parts.reverse()
    return f"xpath=/{'/'.join(parts)}"


def _is_hidden_self(node: _Node) -> bool:
    if node.has_attr("hidden"):
        return True
    if node.attr("aria-hidden").strip().lower() == "true":
        return True
    return False


def _is_hidden(node: _Node) -> bool:
    cur: _Node | None = node
    while cur is not None and cur.tag != "document":
        if _is_hidden_self(cur):
            return True
        cur = cur.parent
    return False


def _visible_text(node: _Node) -> str:
    if node.tag in _IGNORED_CONTENT_TAGS or _is_hidden_self(node):
        return ""
    parts: list[str] = list(node.text_parts)
    for child in node.children:
        sub = _visible_text(child)
        if sub:
            parts.append(sub)
    return redact_for_log(" ".join(parts), max_length=240)


def _labelled_by_text(node: _Node, builder: _DOMTreeBuilder) -> str:
    ids = [tok for tok in node.attr("aria-labelledby").split() if tok]
    if not ids:
        return ""
    parts: list[str] = []
    for ref_id in ids:
        target = builder.elements_by_id.get(ref_id)
        if target is not None:
            txt = _visible_text(target)
            if txt:
                parts.append(txt)
    return " ".join(parts).strip()


def _closest(node: _Node, tag: str) -> _Node | None:
    cur = node.parent
    while cur is not None and cur.tag != "document":
        if cur.tag == tag:
            return cur
        cur = cur.parent
    return None


def _is_disabled(node: _Node) -> bool:
    if node.has_attr("disabled"):
        return True
    if node.attr("aria-disabled").strip().lower() == "true":
        return True
    cur = node.parent
    while cur is not None and cur.tag != "document":
        if cur.tag == "fieldset" and cur.has_attr("disabled"):
            return True
        cur = cur.parent
    return False


def _detect_role(node: _Node) -> str:
    explicit = node.attr("role").strip().lower()
    if explicit in _ALLOWED_EXPLICIT_ROLES:
        return explicit
    tag = node.tag
    itype = node.attr("type").strip().lower()
    if tag == "button":
        return "button"
    if tag == "a" and node.has_attr("href"):
        return "link"
    if tag == "textarea":
        return "textbox"
    if tag == "select":
        return "combobox"
    if tag == "input":
        if itype in {"submit", "button", "reset", "image"}:
            return "button"
        if itype == "number":
            return "spinbutton"
        if itype == "search":
            return "searchbox"
        if itype == "checkbox":
            return "checkbox"
        if itype == "radio":
            return "radio"
        return "textbox"
    return ""


def _label_for_node(node: _Node, builder: _DOMTreeBuilder) -> str:
    from_ids = _labelled_by_text(node, builder)
    if from_ids:
        return from_ids
    aria_label = node.attr("aria-label").strip()
    if aria_label:
        return aria_label
    tag = node.tag
    itype = node.attr("type").strip().lower()
    if tag in {"input", "textarea", "select"}:
        dom_id = node.attr("id")
        if dom_id and dom_id in builder.labels_by_for:
            txt = _visible_text(builder.labels_by_for[dom_id])
            if txt:
                return txt
        parent_label = _closest(node, "label")
        if parent_label is not None:
            txt = _visible_text(parent_label)
            if txt:
                return txt
        if tag == "input" and itype in {"submit", "button", "reset"}:
            val = node.attr("value").strip()
            if val:
                return val
        return (
            node.attr("placeholder").strip()
            or node.attr("title").strip()
            or node.attr("name").strip()
        )
    inner = _visible_text(node)
    if inner:
        return inner
    return node.attr("title").strip()


def _select_value(node: _Node) -> str:
    first_val = ""
    for child in node.children:
        if child.tag == "option":
            val = child.attr("value") if child.has_attr("value") else _visible_text(child)
            if not first_val:
                first_val = val
            if child.has_attr("selected"):
                return val
    return first_val


def _is_descendant(candidate: _Node, ancestor: _Node) -> bool:
    cur = candidate.parent
    while cur is not None:
        if cur is ancestor:
            return True
        cur = cur.parent
    return False


def _extract_raw_from_html(html: str, *, url: str) -> dict[str, Any]:
    builder = _DOMTreeBuilder()
    builder.feed(html)
    builder.close()

    all_articles = [
        node
        for node in builder.all_nodes
        if (node.tag == "article" or node.attr("role").strip().lower() == "article")
        and not _is_hidden(node)
    ]
    leaf_articles = [
        art
        for art in all_articles
        if not any(other is not art and _is_descendant(other, art) for other in all_articles)
    ]
    article_index_map: dict[int, int] = {}
    articles: list[dict[str, Any]] = []

    for idx, art in enumerate(leaf_articles, start=1):
        article_index_map[id(art)] = idx
        heading_node: _Node | None = None
        title = _labelled_by_text(art, builder) or art.attr("aria-label").strip()
        if not title:
            for candidate in builder.all_nodes:
                if (
                    candidate.tag in _HEADING_TAGS
                    and _is_descendant(candidate, art)
                    and not _is_hidden(candidate)
                ):
                    heading_node = candidate
                    title = _visible_text(candidate)
                    break

        text_blocks: list[str] = []

        def walk_article(node: _Node) -> None:
            if node.tag in _IGNORED_CONTENT_TAGS or _is_hidden_self(node):
                return
            if heading_node is not None and node is heading_node:
                return
            if node is not art and node.tag in _INTERACTIVE_SKIP_BLOCK_TAGS:
                return
            if node is not art and node.tag in _HEADING_TAGS and heading_node is None:
                return
            if node is not art and node.tag in _TEXT_BLOCK_TAGS:
                has_child_block = any(
                    c.tag in _TEXT_BLOCK_TAGS
                    or c.tag in _HEADING_TAGS
                    or c.tag in _INTERACTIVE_SKIP_BLOCK_TAGS
                    for c in node.children
                )
                if not has_child_block:
                    txt = _visible_text(node)
                    if txt:
                        text_blocks.append(txt)
                    return
            for child in node.children:
                walk_article(child)

        walk_article(art)
        articles.append({"index": idx, "title": title, "text_blocks": text_blocks})

    def article_index_for(node: _Node) -> int | None:
        cur: _Node | None = node
        while cur is not None and cur.tag != "document":
            if id(cur) in article_index_map:
                return article_index_map[id(cur)]
            cur = cur.parent
        return None

    controls: list[dict[str, Any]] = []
    has_captcha = False

    for node in builder.all_nodes:
        if node.tag == "iframe":
            if _CAPTCHA_RE.search(node.attr("src")) or _CAPTCHA_RE.search(node.attr("title")):
                has_captcha = True
        elif not _is_hidden(node):
            cid = f"{node.attr('id')} {node.attr('class')}"
            if cid.strip() and _CAPTCHA_CLASS_ID_RE.search(cid):
                has_captcha = True

        if node.tag not in {"input", "textarea", "select", "button", "a"} and not node.has_attr(
            "role"
        ):
            continue
        role = _detect_role(node)
        if not role:
            continue
        itype = node.attr("type").strip().lower()
        is_hidden_input = node.tag == "input" and itype == "hidden"
        hidden = True if is_hidden_input else _is_hidden(node)
        form_id = node.attr("form")
        form_node = builder.elements_by_id.get(form_id) if node.has_attr("form") else _closest(node, "form")
        is_submit = form_node is not None and form_node.tag == "form" and (
            (node.tag == "input" and itype in {"submit", "image"})
            or (node.tag == "button" and itype not in {"button", "reset"})
        )
        form_action: str | None = None
        if is_submit:
            fa = node.attr("formaction").strip()
            parent_fa = form_node.attr("action").strip() if form_node is not None else ""
            form_action = fa or parent_fa or None

        raw_value: str | None = None
        if node.tag == "select":
            raw_value = _select_value(node)
        elif node.tag == "input":
            raw_value = node.attr("value")
        elif node.tag == "textarea":
            raw_value = _visible_text(node)

        is_checkable = role in _CHECKABLE_ROLES
        controls.append(
            {
                "tag_name": node.tag,
                "input_type": itype,
                "role": role,
                "name": node.attr("name"),
                "dom_id": node.attr("id"),
                "autocomplete": node.attr("autocomplete"),
                "label": "" if is_hidden_input else _label_for_node(node, builder),
                "aria_label": node.attr("aria-label"),
                "placeholder": node.attr("placeholder"),
                "value": raw_value,
                "disabled": _is_disabled(node),
                "readonly": node.has_attr("readonly"),
                "checked": (
                    node.has_attr("checked") if node.tag == "input" else node.attr("aria-checked")
                ) if is_checkable else None,
                "hidden": hidden,
                "is_hidden_input": is_hidden_input,
                "href": node.attr("href") if node.tag == "a" else None,
                "form_action": form_action,
                "article_index": article_index_for(node),
                "locator_selector": _xpath_for_node(node),
            }
        )

    return {
        "url": url,
        "controls": controls,
        "articles": articles,
        "has_captcha": has_captcha,
    }


def _extract_price_and_details(text_blocks: list[str], title: str) -> tuple[str, str | None, str]:
    resolved_title = redact_for_log(title, max_length=160)
    price_text: str | None = None
    details_parts: list[str] = []

    for raw_block in text_blocks:
        block = redact_for_log(raw_block, max_length=160)
        if not block:
            continue
        match = _PRICE_RE.search(block)
        if match and price_text is None:
            price_text = block if len(block) <= 40 else redact_for_log(match.group(0), max_length=40)
            continue
        if not resolved_title:
            resolved_title = block
            continue
        details_parts.append(block)

    details = redact_for_log(" · ".join(details_parts), max_length=240)
    return resolved_title, price_text, details


def _build_observation_bundle(
    raw_snapshot: Mapping[str, Any],
    *,
    tab_id: str,
    snapshot_id: str,
) -> ObservationBundle:
    if not isinstance(tab_id, str) or not tab_id.strip():
        raise ValueError("tab_id must be a non-empty string")
    if not isinstance(snapshot_id, str) or not snapshot_id.strip():
        raise ValueError("snapshot_id must be a non-empty string")

    raw_url = str(raw_snapshot.get("url") or "")
    sanitized_url = sanitize_observation_url(raw_url)
    elements: list[BrowserElement] = []
    targets: dict[str, ElementTargetMeta] = {}
    handoff_signals: set[HandoffSignal] = set()
    redacted_field_count = 0
    article_actions: dict[int, list[str]] = {}

    if raw_snapshot.get("has_captcha"):
        handoff_signals.add("captcha")

    next_el_num = 1
    for ctrl in raw_snapshot.get("controls", ()):
        tag_name = str(ctrl.get("tag_name") or "").lower()
        input_type = str(ctrl.get("input_type") or "").lower()
        raw_label = str(ctrl.get("label") or "")
        raw_href = ctrl.get("href")
        raw_form_action = ctrl.get("form_action")
        resolved_href = resolve_redirect_target(raw_url, raw_href) if isinstance(raw_href, str) and raw_href else None
        resolved_form_action = (
            resolve_redirect_target(raw_url, raw_form_action)
            if isinstance(raw_form_action, str) and raw_form_action
            else None
        )

        classification = classify_control(
            tag_name=tag_name,
            input_type=input_type,
            name=str(ctrl.get("name") or ""),
            dom_id=str(ctrl.get("dom_id") or ""),
            autocomplete=str(ctrl.get("autocomplete") or ""),
            label=raw_label,
            aria_label=str(ctrl.get("aria_label") or ""),
            placeholder=str(ctrl.get("placeholder") or ""),
            href=resolved_href or "",
            form_action=resolved_form_action or "",
        )
        is_hidden = bool(ctrl.get("hidden"))
        is_hidden_input = bool(ctrl.get("is_hidden_input"))

        if is_hidden_input:
            redacted_field_count += 1
            handoff_signals.update(classification.handoff_signals)
            continue

        if is_hidden:
            if classification.is_sensitive:
                redacted_field_count += 1
                handoff_signals.update(classification.handoff_signals)
            continue

        handoff_signals.update(classification.handoff_signals)
        if classification.is_sensitive:
            redacted_field_count += 1
            continue

        role = str(ctrl.get("role") or "")
        label = redact_for_log(raw_label, max_length=200)
        disabled = bool(ctrl.get("disabled"))
        raw_checked = ctrl.get("checked")
        checked = None
        if role in _CHECKABLE_ROLES:
            if raw_checked is True or raw_checked == "true":
                checked = True
            elif raw_checked is False or raw_checked == "false":
                checked = False
        value: str | None = (
            redact_for_log("" if ctrl.get("value") is None else str(ctrl.get("value")), max_length=240)
            if role in _VALUE_ROLES
            else None
        )
        article_index = ctrl.get("article_index")
        result_id = f"res-{article_index}" if isinstance(article_index, int) else None

        element_id = f"el-{next_el_num}"
        next_el_num += 1

        elements.append(
            BrowserElement(
                element_id=element_id,
                role=role,
                label=label,
                value=value,
                disabled=disabled,
                checked=checked,
                result_id=result_id,
            )
        )
        targets[element_id] = ElementTargetMeta(
            element_id=element_id,
            role=role,
            label=label,
            tag_name=tag_name,
            input_type=input_type,
            disabled=disabled,
            readonly=bool(ctrl.get("readonly")),
            is_sensitive=False,
            is_payment=classification.is_payment,
            href=raw_href if isinstance(raw_href, str) else None,
            form_action=raw_form_action if isinstance(raw_form_action, str) else None,
            result_id=result_id,
            locator_selector=str(ctrl.get("locator_selector") or ""),
        )
        if isinstance(article_index, int):
            article_actions.setdefault(article_index, []).append(element_id)

    results: list[BrowserResultCard] = []
    for art in raw_snapshot.get("articles", ()):
        idx = int(art["index"])
        title, price_text, details = _extract_price_and_details(
            list(art.get("text_blocks", ())),
            str(art.get("title") or ""),
        )
        results.append(
            BrowserResultCard(
                result_id=f"res-{idx}",
                title=title,
                price_text=price_text,
                details=details,
                action_element_ids=tuple(article_actions.get(idx, ())),
            )
        )

    observation = BrowserObservation(
        tab_id=tab_id,
        url=sanitized_url,
        snapshot_id=snapshot_id,
        elements=tuple(elements),
        results=tuple(results),
        handoff_signals=order_handoff_signals(handoff_signals),
        redacted_field_count=redacted_field_count,
    )
    return ObservationBundle(observation, targets, bool(raw_snapshot.get("provider_session_paused")))


def observe_page(page: "Page", *, tab_id: str, snapshot_id: str) -> ObservationBundle:
    """Observe a live Playwright Page and return sanitized observation + internal targets."""
    raw_snapshot = page.evaluate(_DOM_EXTRACTION_JS)
    return _build_observation_bundle(raw_snapshot, tab_id=tab_id, snapshot_id=snapshot_id)


def observe_html(
    html: str,
    *,
    url: str,
    tab_id: str,
    snapshot_id: str,
) -> ObservationBundle:
    """Observe offline HTML without Playwright using the same semantic rules."""
    raw_snapshot = _extract_raw_from_html(html, url=url)
    return _build_observation_bundle(raw_snapshot, tab_id=tab_id, snapshot_id=snapshot_id)


def resolve_target_locator(page: "Page", target: ElementTargetMeta) -> "Locator":
    if not target.locator_selector or not target.locator_selector.strip():
        raise ValueError("Target metadata does not include a locator selector")
    return page.locator(target.locator_selector)
