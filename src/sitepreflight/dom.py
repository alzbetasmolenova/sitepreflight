"""A small, forgiving DOM built on :mod:`html.parser`.

It only needs to be good enough for static checks: elements, attributes,
text, parent/child relations and the source line of each start tag.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from html.parser import HTMLParser

VOID_ELEMENTS = frozenset(
    "area base br col embed hr img input link meta param source track wbr".split()
)

# Elements whose start tag implicitly closes an open element of the same kind
# (a simplified version of the HTML "optional end tag" rules).
AUTO_CLOSE = {
    "p": {"p"},
    "li": {"li"},
    "dt": {"dt", "dd"},
    "dd": {"dt", "dd"},
    "tr": {"tr", "td", "th"},
    "td": {"td", "th"},
    "th": {"td", "th"},
    "option": {"option"},
}


@dataclass(eq=False)
class Element:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    line: int = 0
    parent: Element | None = None
    children: list[Element | str] = field(default_factory=list)

    def get(self, name: str, default: str = "") -> str:
        """Attribute value, or ``default`` when the attribute is absent."""
        return self.attrs.get(name, default)

    def has(self, name: str) -> bool:
        return name in self.attrs

    def iter(self, *tags: str) -> Iterator[Element]:
        """Depth-first iteration over descendants (not including self).

        The contents of ``<template>`` are inert (not rendered, not loaded)
        and therefore skipped."""
        for child in self.children:
            if isinstance(child, Element):
                if not tags or child.tag in tags:
                    yield child
                if child.tag != "template":
                    yield from child.iter(*tags)

    def find(self, *tags: str) -> Element | None:
        return next(self.iter(*tags), None)

    def ancestors(self) -> Iterator[Element]:
        node = self.parent
        while node is not None:
            yield node
            node = node.parent

    def text(self, skip_hidden: bool = False) -> str:
        parts: list[str] = []
        self._collect_text(parts, skip_hidden)
        return " ".join(" ".join(parts).split())

    def _collect_text(self, parts: list[str], skip_hidden: bool) -> None:
        for child in self.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag in ("script", "style", "template") or (skip_hidden and is_hidden(child)):
                continue
            else:
                child._collect_text(parts, skip_hidden)

    def snippet(self, limit: int = 120) -> str:
        """The start tag as source-like text, for reports."""
        attrs = "".join(f' {k}="{v}"' if v != "" else f" {k}" for k, v in self.attrs.items())
        s = f"<{self.tag}{attrs}>"
        return s if len(s) <= limit else s[: limit - 1] + "…"


_HIDDEN_STYLE = re.compile(r"(?:^|;)\s*(?:display\s*:\s*none|visibility\s*:\s*hidden)\b", re.I)


def is_hidden(el: Element) -> bool:
    """Hidden from users: hidden/aria-hidden, an inline display:none or
    visibility:hidden style, or <noscript> content (tracking pixels)."""
    return (
        el.tag == "noscript"
        or el.get("aria-hidden", "").lower() == "true"
        or el.has("hidden")
        or (el.tag == "input" and el.get("type", "").lower() == "hidden")
        or bool(_HIDDEN_STYLE.search(el.get("style", "")))
    )


def hidden_in_tree(el: Element) -> bool:
    """True if the element or any of its ancestors is hidden."""
    return is_hidden(el) or any(is_hidden(a) for a in el.ancestors())


class _Builder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Element("#document")
        self.stack: list[Element] = [self.root]

    def _open(self, tag: str, attrs: list[tuple[str, str | None]]) -> Element:
        closes = AUTO_CLOSE.get(tag)
        if closes and self.stack[-1].tag in closes:
            self.stack.pop()
        el = Element(
            tag,
            {k.lower(): (v if v is not None else "") for k, v in attrs},
            line=self.getpos()[0],
            parent=self.stack[-1],
        )
        self.stack[-1].children.append(el)
        return el

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        el = self._open(tag, attrs)
        if tag not in VOID_ELEMENTS:
            self.stack.append(el)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._open(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        # Close up to the nearest matching open element; ignore stray end tags.
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self.stack[-1].children.append(data)


class Document:
    def __init__(self, root: Element) -> None:
        self.root = root
        self._ids: dict[str, list[Element]] | None = None
        self._anchors: set[str] | None = None

    @property
    def html(self) -> Element | None:
        return self.root.find("html")

    @property
    def ids(self) -> dict[str, list[Element]]:
        if self._ids is None:
            ids: dict[str, list[Element]] = {}
            for el in self.root.iter():
                if el.get("id"):
                    ids.setdefault(el.attrs["id"], []).append(el)
            self._ids = ids
        return self._ids

    def iter(self, *tags: str) -> Iterator[Element]:
        return self.root.iter(*tags)

    def find(self, *tags: str) -> Element | None:
        return self.root.find(*tags)

    def anchor_targets(self) -> set[str]:
        """Fragment identifiers that exist in the page (``id`` and ``<a name>``)."""
        if self._anchors is None:
            targets = set(self.ids)
            targets.update(el.attrs["name"] for el in self.iter("a") if el.get("name"))
            self._anchors = targets
        return self._anchors


def parse_html(text: str) -> Document:
    builder = _Builder()
    builder.feed(text)
    builder.close()
    return Document(builder.root)


def accessible_name(el: Element, doc: Document) -> str:
    """A simplified accessible-name computation (ARIA labelledby, label, content, title)."""
    labelledby = el.get("aria-labelledby")
    if labelledby:
        parts = [_text_name(doc.ids[i][0]) for i in labelledby.split() if i in doc.ids]
        name = " ".join(p for p in parts if p)
        if name:
            return name
    label = (el.get("aria-label") or "").strip()
    if label:
        return label
    if el.tag in ("input", "select", "textarea"):
        name = _form_label(el, doc)
        if name:
            return name
        if el.tag == "input":
            kind = el.get("type", "text").lower()
            if kind in ("submit", "reset", "button") and (el.get("value") or "").strip():
                return el.attrs["value"].strip()
            if kind == "submit":
                return "Submit"  # browsers provide a default label
            if kind == "reset":
                return "Reset"
            if kind == "image" and (el.get("alt") or "").strip():
                return el.attrs["alt"].strip()
    elif el.tag == "area":
        alt = (el.get("alt") or "").strip()
        if alt:
            return alt
    else:
        content = _content_name(el)
        if content:
            return content
    return (el.get("title") or "").strip()


def _form_label(el: Element, doc: Document) -> str:
    el_id = el.get("id")
    if el_id:
        for label in doc.iter("label"):
            if label.get("for") == el_id:
                text = _content_name(label)
                if text:
                    return text
    for anc in el.ancestors():
        if anc.tag == "label":
            text = _content_name(anc)
            if text:
                return text
            break
    return (el.get("placeholder") or "").strip()


def _text_name(el: Element) -> str:
    """Name contributed by an element referenced with aria-labelledby."""
    label = (el.get("aria-label") or "").strip()
    if label:
        return label
    if el.tag in ("img", "area"):
        return (el.get("alt") or "").strip()
    return _content_name(el)


def _content_name(el: Element) -> str:
    """Name computed from content: text, img alt and ARIA labels of children.
    Content of the referenced element itself counts even when it is hidden
    (aria-labelledby may point at hidden text); hidden children never do."""
    parts: list[str] = []

    def walk(node: Element) -> None:
        for child in node.children:
            if isinstance(child, str):
                parts.append(child)
            elif child.tag in ("script", "style", "template") or is_hidden(child):
                continue
            elif child.tag in ("img", "area") or (
                child.tag == "input" and child.get("type", "").lower() == "image"
            ):
                parts.append(child.get("alt") or "")
            elif child.tag == "svg":
                labelledby = (child.get("aria-labelledby") or "").split()
                if labelledby:
                    parts.extend(
                        child_ref.text() for i in labelledby for child_ref in _find_ids(child, i)
                    )
                    continue
                title = child.find("title")
                parts.append(child.get("aria-label") or (title.text() if title else ""))
            else:
                label = (child.get("aria-label") or "").strip()
                if label:
                    parts.append(label)
                else:
                    walk(child)

    walk(el)
    return " ".join(" ".join(parts).split())


def _find_ids(root: Element, wanted: str) -> list[Element]:
    """Elements with the given id inside ``root`` (for SVG aria-labelledby)."""
    found = []
    stack = [root]
    while stack:
        node = stack.pop()
        if node.get("id") == wanted:
            found.append(node)
        stack.extend(c for c in node.children if not isinstance(c, str))
    return found
