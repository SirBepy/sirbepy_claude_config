"""Tiny stdlib HTML tree with the CSS selector subset the shop presets need (no parsel/lxml).

Supported: tag, #id, .class, [attr], [attr=v], [attr^=v], [attr*=v], [attr$=v], :not(simple),
descendant (space) and child (>) combinators. Not supported: sibling combinators, :nth-*, comma lists.
Mis-nested markup is repaired the lenient way (an end tag closes back to its opener), which is
enough for the product-card containers the presets anchor on.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param",
         "source", "track", "wbr"}


class Node:
    def __init__(self, tag: str, attrs: dict | None = None, parent: "Node | None" = None):
        self.tag = tag
        self.attrs = attrs or {}
        self.parent = parent
        self.children: list = []  # Node or str

    def attr(self, name: str, default=None):
        return self.attrs.get(name, default)

    def text(self) -> str:
        """All descendant text joined (like Scrapy's `::text` getall + join)."""
        parts = []
        for c in self.children:
            parts.append(c if isinstance(c, str) else c.text())
        return "".join(parts)

    def first_text(self) -> str | None:
        """First non-blank direct text node (like Scrapy's `::text` .get())."""
        for c in self.children:
            if isinstance(c, str) and c.strip():
                return c.strip()
        return None

    def walk(self):
        for c in self.children:
            if isinstance(c, Node):
                yield c
                yield from c.walk()

    def select(self, css: str) -> list["Node"]:
        chain = _parse_selector(css)
        return [n for n in self.walk() if _match_chain(n, chain, len(chain) - 1, self)]

    def select_one(self, css: str) -> "Node | None":
        found = self.select(css)
        return found[0] if found else None


class _Builder(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = Node("[document]")
        self.cur = self.root

    def handle_starttag(self, tag, attrs):
        node = Node(tag, {k: (v or "") for k, v in attrs}, self.cur)
        self.cur.children.append(node)
        if tag not in _VOID:
            self.cur = node

    def handle_startendtag(self, tag, attrs):
        self.cur.children.append(Node(tag, {k: (v or "") for k, v in attrs}, self.cur))

    def handle_endtag(self, tag):
        n = self.cur
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.cur = n.parent

    def handle_data(self, data):
        self.cur.children.append(data)


def parse_html(html: str) -> Node:
    b = _Builder()
    b.feed(html)
    b.close()
    return b.root


# ---- selector engine -------------------------------------------------------------------

_SIMPLE = re.compile(
    r"(?P<tag>^[a-zA-Z][\w-]*)|#(?P<id>[\w-]+)|\.(?P<cls>[\w-]+)"
    r"|\[(?P<attr>[\w-]+)(?:(?P<op>[\^*$]?=)[\"']?(?P<val>[^\]\"']*)[\"']?)?\]"
    r"|:not\((?P<neg>[^)]+)\)"
)


def _compound(text: str) -> dict:
    spec = {"tag": None, "id": None, "cls": [], "attrs": [], "not": []}
    pos = 0
    while pos < len(text):
        m = _SIMPLE.match(text, pos)
        if not m:
            raise ValueError(f"unsupported selector fragment {text[pos:]!r} in {text!r}")
        pos = m.end()
        if m["tag"]:
            spec["tag"] = m["tag"].lower()
        elif m["id"]:
            spec["id"] = m["id"]
        elif m["cls"]:
            spec["cls"].append(m["cls"])
        elif m["attr"]:
            spec["attrs"].append((m["attr"], m["op"], m["val"]))
        elif m["neg"]:
            spec["not"].append(_compound(m["neg"].strip()))
    return spec


def _parse_selector(css: str) -> list[tuple[str, dict]]:
    """[(combinator-to-previous, compound), ...]; the first combinator is ' '."""
    tokens = re.findall(r"""(?:[^\s>\[\(]|\[[^\]]*\]|\([^)]*\))+|>""", css)
    chain, comb = [], " "
    for tok in tokens:
        if tok == ">":
            comb = ">"
        else:
            chain.append((comb, _compound(tok)))
            comb = " "
    return chain


def _matches(node: Node, spec: dict) -> bool:
    if spec["tag"] and node.tag != spec["tag"]:
        return False
    if spec["id"] and node.attrs.get("id") != spec["id"]:
        return False
    classes = node.attrs.get("class", "").split()
    if any(c not in classes for c in spec["cls"]):
        return False
    for name, op, val in spec["attrs"]:
        have = node.attrs.get(name)
        if have is None:
            return False
        if op == "=" and have != val:
            return False
        if op == "^=" and not have.startswith(val):
            return False
        if op == "*=" and val not in have:
            return False
        if op == "$=" and not have.endswith(val):
            return False
    return not any(_matches(node, n) for n in spec["not"])


def _match_chain(node: Node, chain, i: int, scope: Node) -> bool:
    comb, spec = chain[i]
    if not _matches(node, spec):
        return False
    if i == 0:
        return True
    prev_comb = comb  # combinator between chain[i-1] and chain[i]
    parent = node.parent
    if prev_comb == ">":
        return parent is not None and parent is not scope.parent and _match_chain(parent, chain, i - 1, scope)
    while parent is not None and parent is not scope.parent:
        if _match_chain(parent, chain, i - 1, scope):
            return True
        parent = parent.parent
    return False
