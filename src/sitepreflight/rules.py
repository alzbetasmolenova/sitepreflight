"""Checks that run on a single parsed page.

Every rule is a function ``(page) -> Iterable[Issue]`` registered with
:func:`rule`. Link, redirect and site-wide checks live in :mod:`crawler`
because they need information about more than one page.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from urllib.parse import urlsplit

from .dom import Document, Element, accessible_name, hidden_in_tree
from .models import Issue, Severity


@dataclass(frozen=True)
class RuleInfo:
    id: str
    severity: Severity
    category: str
    summary: str
    reference: str = ""


@dataclass
class Page:
    url: str
    doc: Document
    local: bool = False  # served from a local build folder


RULES: dict[str, RuleInfo] = {}
_PAGE_CHECKS: list[Callable[[Page], Iterable[Issue]]] = []


def register(info: RuleInfo) -> RuleInfo:
    RULES[info.id] = info
    return info


def _issue(info: RuleInfo, page_url: str, message: str, el: Element | None = None) -> Issue:
    return Issue(
        rule=info.id,
        severity=info.severity,
        url=page_url,
        message=message,
        line=el.line if el is not None and el.line else None,
        context=el.snippet() if el is not None else None,
    )


def page_check(fn: Callable[[Page], Iterable[Issue]]) -> Callable[[Page], Iterable[Issue]]:
    _PAGE_CHECKS.append(fn)
    return fn


def run_page_checks(page: Page) -> list[Issue]:
    issues: list[Issue] = []
    for check in _PAGE_CHECKS:
        issues.extend(check(page))
    return issues


# --------------------------------------------------------------------------
# Rules checked across pages (implemented in crawler.py), registered here so
# that `sitepreflight rules` lists every rule in one place.

WCAG = "https://www.w3.org/WAI/WCAG22/Understanding/"

BROKEN_LINK = register(
    RuleInfo(
        "broken-link",
        Severity.ERROR,
        "links",
        "Link to a page on the same site that fails or returns an error status.",
    )
)
BROKEN_EXTERNAL_LINK = register(
    RuleInfo(
        "broken-external-link",
        Severity.WARNING,
        "links",
        "Link to another site that fails (only with --external).",
    )
)
BROKEN_ANCHOR = register(
    RuleInfo(
        "broken-anchor",
        Severity.WARNING,
        "links",
        "Link to #fragment that does not exist on the target page.",
    )
)
BROKEN_RESOURCE = register(
    RuleInfo(
        "broken-resource",
        Severity.ERROR,
        "links",
        "Image, script, stylesheet or other resource that fails to load.",
    )
)
REDIRECTED_LINK = register(
    RuleInfo(
        "redirected-link",
        Severity.NOTICE,
        "links",
        "Internal link that goes through a redirect; link to the final URL instead.",
    )
)
HTTP_ERROR = register(
    RuleInfo(
        "http-error",
        Severity.ERROR,
        "technical",
        "The start page or a sitemap URL returns an error status.",
    )
)
TITLE_DUPLICATE = register(
    RuleInfo("title-duplicate", Severity.WARNING, "seo", "Several pages share the same <title>.")
)
DESCRIPTION_DUPLICATE = register(
    RuleInfo(
        "meta-description-duplicate",
        Severity.NOTICE,
        "seo",
        "Several pages share the same meta description.",
    )
)
ROBOTS_MISSING = register(
    RuleInfo("robots-txt-missing", Severity.NOTICE, "seo", "The site has no /robots.txt.")
)
SITEMAP_MISSING = register(
    RuleInfo(
        "sitemap-missing",
        Severity.NOTICE,
        "seo",
        "No sitemap found at /sitemap.xml or in robots.txt.",
    )
)

# --------------------------------------------------------------------------
# Page rules

TITLE_MISSING = register(
    RuleInfo(
        "title-missing",
        Severity.ERROR,
        "seo",
        "Page has no <title> or it is empty.",
        WCAG + "page-titled",
    )
)
TITLE_LENGTH = register(
    RuleInfo(
        "title-length",
        Severity.NOTICE,
        "seo",
        "Title is shorter than 10 or longer than 60 characters; search results may cut it.",
    )
)
DESCRIPTION_MISSING = register(
    RuleInfo("meta-description-missing", Severity.WARNING, "seo", "Page has no meta description.")
)
DESCRIPTION_LENGTH = register(
    RuleInfo(
        "meta-description-length",
        Severity.NOTICE,
        "seo",
        "Meta description is shorter than 50 or longer than 160 characters.",
    )
)
H1_MISSING = register(RuleInfo("h1-missing", Severity.WARNING, "seo", "Page has no <h1> heading."))
H1_MULTIPLE = register(
    RuleInfo("h1-multiple", Severity.NOTICE, "seo", "Page has more than one <h1> heading.")
)
VIEWPORT_MISSING = register(
    RuleInfo(
        "viewport-missing",
        Severity.WARNING,
        "technical",
        'No <meta name="viewport">; the page will not scale on mobile devices.',
    )
)
VIEWPORT_NO_ZOOM = register(
    RuleInfo(
        "viewport-zoom-disabled",
        Severity.ERROR,
        "accessibility",
        "Viewport disables zooming (user-scalable=no or maximum-scale < 2).",
        WCAG + "resize-text",
    )
)
NOINDEX = register(
    RuleInfo(
        "noindex",
        Severity.NOTICE,
        "seo",
        "Page asks search engines not to index it (meta robots noindex).",
    )
)
CANONICAL_INVALID = register(
    RuleInfo(
        "canonical-invalid",
        Severity.WARNING,
        "seo",
        "rel=canonical is empty, relative, multiple or points to another site.",
    )
)
MIXED_CONTENT = register(
    RuleInfo(
        "mixed-content", Severity.ERROR, "technical", "HTTPS page loads a resource over plain HTTP."
    )
)
LANG_MISSING = register(
    RuleInfo(
        "html-lang-missing",
        Severity.ERROR,
        "accessibility",
        "<html> has no lang attribute.",
        WCAG + "language-of-page",
    )
)
LANG_INVALID = register(
    RuleInfo(
        "html-lang-invalid",
        Severity.ERROR,
        "accessibility",
        'The lang attribute is not a valid language tag (e.g. "en_US" instead of "en-US").',
        WCAG + "language-of-page",
    )
)
IMG_ALT_MISSING = register(
    RuleInfo(
        "img-alt-missing",
        Severity.ERROR,
        "accessibility",
        'Image has no alt attribute (use alt="" for decorative images).',
        WCAG + "non-text-content",
    )
)
FORM_LABEL_MISSING = register(
    RuleInfo(
        "form-label-missing",
        Severity.ERROR,
        "accessibility",
        "Form field has no label.",
        WCAG + "labels-or-instructions",
    )
)
LINK_NAME_MISSING = register(
    RuleInfo(
        "link-name-missing",
        Severity.ERROR,
        "accessibility",
        "Link has no text or accessible name.",
        WCAG + "link-purpose-in-context",
    )
)
BUTTON_NAME_MISSING = register(
    RuleInfo(
        "button-name-missing",
        Severity.ERROR,
        "accessibility",
        "Button has no text or accessible name.",
        WCAG + "name-role-value",
    )
)
IFRAME_TITLE_MISSING = register(
    RuleInfo(
        "iframe-title-missing",
        Severity.WARNING,
        "accessibility",
        "<iframe> has no title.",
        WCAG + "name-role-value",
    )
)
HEADING_ORDER = register(
    RuleInfo(
        "heading-order",
        Severity.WARNING,
        "accessibility",
        "Heading level skipped (e.g. <h2> followed by <h4>).",
        WCAG + "info-and-relationships",
    )
)
DUPLICATE_ID = register(
    RuleInfo(
        "duplicate-id",
        Severity.WARNING,
        "accessibility",
        "The same id is used by several elements; labels and fragment links become ambiguous.",
    )
)
TABINDEX_POSITIVE = register(
    RuleInfo(
        "tabindex-positive",
        Severity.WARNING,
        "accessibility",
        "Positive tabindex changes the natural keyboard order.",
        WCAG + "focus-order",
    )
)


# Simplified BCP 47: a 2-3 letter primary language (or a private-use "x-" tag)
# followed by optional subtags of 1-8 letters/digits.
_LANG_TAG = re.compile(r"^(?:[A-Za-z]{2,3}|[xXiI](?=-))(?:-[A-Za-z0-9]{1,8})*$")


def _meta(doc: Document, name: str) -> list[Element]:
    return [m for m in doc.iter("meta") if (m.get("name") or "").lower() == name]


@page_check
def check_head(page: Page) -> Iterable[Issue]:
    doc, url = page.doc, page.url

    titles = [t for t in doc.iter("title") if not any(a.tag == "svg" for a in t.ancestors())]
    title = titles[0].text() if titles else ""
    if not title:
        yield _issue(TITLE_MISSING, url, "Missing or empty <title>.", titles[0] if titles else None)
    elif not 10 <= len(title) <= 60:
        yield _issue(
            TITLE_LENGTH, url, f"Title is {len(title)} characters long: {title!r}.", titles[0]
        )

    descriptions = _meta(doc, "description")
    desc = (descriptions[0].get("content") or "").strip() if descriptions else ""
    if not desc:
        yield _issue(
            DESCRIPTION_MISSING,
            url,
            "Missing or empty meta description.",
            descriptions[0] if descriptions else None,
        )
    elif not 50 <= len(desc) <= 160:
        yield _issue(
            DESCRIPTION_LENGTH,
            url,
            f"Meta description is {len(desc)} characters long.",
            descriptions[0],
        )

    viewports = _meta(doc, "viewport")
    if not viewports:
        yield _issue(VIEWPORT_MISSING, url, 'Missing <meta name="viewport">.')
    else:
        for viewport in viewports:  # browsers apply every viewport tag in order
            content = viewport.get("content").lower().replace(" ", "")
            settings = dict(p.partition("=")[::2] for p in content.split(",") if p)
            try:
                max_scale = float(settings.get("maximum-scale", "10"))
            except ValueError:
                max_scale = 10.0
            if settings.get("user-scalable") in ("no", "0") or max_scale < 2:
                yield _issue(
                    VIEWPORT_NO_ZOOM, url, "The viewport prevents users from zooming.", viewport
                )
                break

    for robots in _meta(doc, "robots") + _meta(doc, "googlebot"):
        directives = re.split(r"[\s,]+", (robots.get("content") or "").lower())
        if "noindex" in directives or "none" in directives:
            yield _issue(NOINDEX, url, "Page is marked noindex.", robots)
            break

    canonicals = [
        link for link in doc.iter("link") if "canonical" in (link.get("rel") or "").lower().split()
    ]
    if len(canonicals) > 1:
        yield _issue(
            CANONICAL_INVALID, url, f"{len(canonicals)} canonical links found.", canonicals[1]
        )
    elif canonicals:
        href = (canonicals[0].get("href") or "").strip()
        parts = urlsplit(href)
        if not href or not parts.scheme or not parts.netloc:
            yield _issue(CANONICAL_INVALID, url, "Canonical URL should be absolute.", canonicals[0])
        elif not page.local and parts.netloc.lower() != urlsplit(url).netloc.lower():
            yield _issue(
                CANONICAL_INVALID,
                url,
                f"Canonical URL points to another host: {href}.",
                canonicals[0],
            )

    html = doc.html
    lang = (html.get("lang") or "").strip() if html is not None else ""
    if not lang:
        yield _issue(LANG_MISSING, url, "The <html> element has no lang attribute.", html)
    elif not _LANG_TAG.match(lang):
        yield _issue(LANG_INVALID, url, f"lang={lang!r} is not a valid BCP 47 language tag.", html)


@page_check
def check_headings(page: Page) -> Iterable[Issue]:
    headings = [
        h for h in page.doc.iter("h1", "h2", "h3", "h4", "h5", "h6") if not hidden_in_tree(h)
    ]
    h1s = [h for h in headings if h.tag == "h1"]
    if not h1s:
        yield _issue(H1_MISSING, page.url, "No <h1> heading on the page.")
    elif len(h1s) > 1:
        yield _issue(H1_MULTIPLE, page.url, f"{len(h1s)} <h1> headings on the page.", h1s[1])

    previous, previous_name = 0, ""
    for h, level in _outline(page.doc):
        name = f"<{h.tag}>" if h.get("role") != "heading" else f'role="heading" level {level}'
        if previous and level > previous + 1:
            yield _issue(
                HEADING_ORDER,
                page.url,
                f"{name} follows {previous_name}; level {previous + 1} is skipped.",
                h,
            )
        previous, previous_name = level, name


def _outline(doc: Document) -> Iterable[tuple[Element, int]]:
    """Visible headings in document order with their levels: <h1>-<h6>, and
    role="heading" (aria-level, default 2)."""
    for el in doc.iter():
        if el.get("role") == "heading":
            level_attr = el.get("aria-level") or "2"
            level = int(level_attr) if level_attr.isdigit() and int(level_attr) > 0 else 2
        elif el.tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(el.tag[1])
        else:
            continue
        if not hidden_in_tree(el):
            yield el, level


@page_check
def check_content(page: Page) -> Iterable[Issue]:
    doc, url = page.doc, page.url

    for img in doc.iter("img"):
        if (
            img.has("alt")
            or hidden_in_tree(img)
            or (img.get("role") or "") in ("presentation", "none")
            or accessible_name(img, doc)  # aria-label, aria-labelledby, title
        ):
            continue
        yield _issue(IMG_ALT_MISSING, url, "Image has no alt attribute.", img)

    for el in doc.iter("input", "select", "textarea"):
        kind = (el.get("type") or "text").lower()
        if hidden_in_tree(el) or kind == "hidden":
            continue
        if kind == "image" and not accessible_name(el, doc):
            yield _issue(FORM_LABEL_MISSING, url, "Image button has no alt text.", el)
            continue
        if kind == "button" and not accessible_name(el, doc):
            yield _issue(BUTTON_NAME_MISSING, url, "Input button has no value or label.", el)
            continue
        if not accessible_name(el, doc):
            yield _issue(FORM_LABEL_MISSING, url, f"<{el.tag}> has no associated label.", el)

    for a in doc.iter("a", "area"):
        if not a.has("href") or hidden_in_tree(a):
            continue
        if not accessible_name(a, doc):
            yield _issue(LINK_NAME_MISSING, url, "Link has no text or accessible name.", a)

    for b in doc.iter("button"):
        if hidden_in_tree(b):
            continue
        if not accessible_name(b, doc):
            yield _issue(BUTTON_NAME_MISSING, url, "Button has no text or accessible name.", b)

    for frame in doc.iter("iframe"):
        if hidden_in_tree(frame):
            continue
        labelledby = frame.get("aria-labelledby")
        if not (frame.get("title") or frame.get("aria-label") or "").strip() and not (
            labelledby and accessible_name(frame, doc)
        ):
            yield _issue(IFRAME_TITLE_MISSING, url, "<iframe> has no title.", frame)

    for ident, elements in doc.ids.items():
        if len(elements) > 1:
            yield _issue(
                DUPLICATE_ID, url, f"id={ident!r} is used {len(elements)} times.", elements[1]
            )

    for el in doc.iter():
        value = el.attrs.get("tabindex")
        if value is not None:
            try:
                if int(value) > 0:
                    yield _issue(TABINDEX_POSITIVE, url, f"tabindex={value}.", el)
            except ValueError:
                pass


# Attributes that load sub-resources, used for mixed-content and broken
# resource checks.
RESOURCE_ATTRS: dict[str, tuple[str, ...]] = {
    "img": ("src",),
    "script": ("src",),
    "iframe": ("src",),
    "audio": ("src",),
    "video": ("src", "poster"),
    "source": ("src",),
    "track": ("src",),
    "embed": ("src",),
    "object": ("data",),
    "input": ("src",),
}
STYLESHEET_RELS = {"stylesheet", "icon", "apple-touch-icon", "manifest", "preload"}


def parse_srcset(value: str) -> list[str]:
    """URLs of a srcset attribute, following the HTML parsing rules: a URL
    runs to the next whitespace (it may contain commas, as in data: URIs or
    image CDN paths), and trailing commas belong to the separator."""
    urls = []
    i, n = 0, len(value)
    while i < n:
        while i < n and (value[i].isspace() or value[i] == ","):
            i += 1
        start = i
        while i < n and not value[i].isspace():
            i += 1
        url = value[start:i].rstrip(",")
        trailing_comma = value[start:i].endswith(",")
        if url:
            urls.append(url)
        if not trailing_comma:  # skip the descriptor ("2x", "800w")
            depth = 0
            while i < n and (value[i] != "," or depth):
                depth += value[i] == "("
                depth -= value[i] == ")"
                i += 1
    return urls


def resource_urls(doc: Document) -> Iterable[tuple[Element, str]]:
    """Yield ``(element, raw_url)`` for sub-resources a browser would load."""
    for el in doc.iter(*RESOURCE_ATTRS):
        if el.tag == "input" and (el.get("type") or "").lower() != "image":
            continue
        for attr in RESOURCE_ATTRS[el.tag]:
            value = (el.get(attr) or "").strip()
            if value:
                yield el, value
        srcset = el.get("srcset")
        if srcset:
            for candidate in parse_srcset(srcset):
                yield el, candidate
    for link in doc.iter("link"):
        rels = set((link.get("rel") or "").lower().split())
        if rels & STYLESHEET_RELS and (link.get("href") or "").strip():
            yield link, link.attrs["href"].strip()


@page_check
def check_mixed_content(page: Page) -> Iterable[Issue]:
    if urlsplit(page.url).scheme != "https":
        return
    for el, value in resource_urls(page.doc):
        if value.lower().startswith("http:"):
            yield _issue(MIXED_CONTENT, page.url, f"Insecure resource {value}.", el)
