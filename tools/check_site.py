#!/usr/bin/env python3
"""Site checks for the portfolio. Standard library only.

Run from anywhere:  python tools/check_site.py [site_dir]
Exit code 0 = all good, 1 = problems found (each printed on its own line).

Checks
  1. Every HTML file parses with no unclosed or mismatched tags.
  2. Every internal href/src resolves to a file, and every #anchor to an id.
  3. No phone number anywhere: in any served text file, or in the text of any PDF
     (text is decoded through each font's ToUnicode map, so glyph-coded PDFs work).
  4. Every indexable page has a title, meta description, canonical and og:image
     (pages marked noindex, such as 404.html, only need a title).
  5. Every JSON-LD block parses as JSON.

  python tools/check_site.py --dump-pdf file.pdf   prints the text the checker reads.
"""
import json
import os
import re
import sys
import zlib
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta",
        "source", "track", "wbr"}
TEXT_EXT = {".html", ".htm", ".css", ".js", ".txt", ".xml", ".json", ".svg", ".md",
            ".yml", ".yaml", ".py"}
SKIP_DIRS = {".git", "node_modules", "__pycache__"}

# US/Canada style numbers: (NNN) NNN-NNNN, NNN-NNN-NNNN, NNN.NNN.NNNN, +1 NNN NNN NNNN
PHONE = re.compile(
    r"(?<![\w.])(?:\+?1[\s.-]?)?(?:\(\d{3}\)\s?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?!\w)")


# ---------------------------------------------------------------- HTML

class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.errors = [], []
        self.ids, self.links = set(), []
        self.title, self.in_title = "", False
        self.meta, self.canonical = {}, None
        self.jsonld, self.in_jsonld = [], False

    def _attrs(self, tag, attrs):
        a = dict(attrs)
        for key in ("id", "name") if tag == "a" else ("id",):
            if a.get(key):
                self.ids.add(a[key])
        for key in ("href", "src"):
            if a.get(key) is not None:
                self.links.append((a[key], self.getpos()[0]))
        if tag == "meta":
            k = (a.get("name") or a.get("property") or "").lower()
            if k:
                self.meta[k] = a.get("content") or ""
        if tag == "link" and "canonical" in (a.get("rel") or "").lower().split():
            self.canonical = a.get("href")
        return a

    def handle_starttag(self, tag, attrs):
        a = self._attrs(tag, attrs)
        if tag == "title":
            self.in_title = True
        if tag == "script" and (a.get("type") or "").lower() == "application/ld+json":
            self.in_jsonld = True
            self.jsonld.append("")
        if tag not in VOID:
            self.stack.append((tag, self.getpos()[0]))

    def handle_startendtag(self, tag, attrs):
        self._attrs(tag, attrs)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if tag == "title":
            self.in_title = False
        if tag == "script":
            self.in_jsonld = False
        line = self.getpos()[0]
        if not self.stack:
            self.errors.append(f"line {line}: </{tag}> closes nothing")
        elif self.stack[-1][0] != tag:
            open_tag, open_line = self.stack[-1]
            self.errors.append(
                f"line {line}: </{tag}> but <{open_tag}> from line {open_line} is still open")
            if any(t == tag for t, _ in self.stack):  # recover so one slip = one message
                while self.stack and self.stack[-1][0] != tag:
                    self.stack.pop()
                self.stack.pop()
        else:
            self.stack.pop()

    def handle_data(self, data):
        if self.in_title:
            self.title += data
        if self.in_jsonld:
            self.jsonld[-1] += data

    def finish(self):
        self.close()
        for tag, line in self.stack:
            self.errors.append(f"line {line}: <{tag}> is never closed")


def parse_html(path):
    p = Page()
    with open(path, encoding="utf-8") as f:
        p.feed(f.read())
    p.finish()
    return p


def resolve(root, page_path, ref):
    """Return (file path, fragment) for an internal link, or None for external ones."""
    parts = urlsplit(ref)
    if parts.scheme or ref.startswith("//"):
        return None
    path, frag = unquote(parts.path), unquote(parts.fragment)
    if not path:
        target = page_path
    elif path.startswith("/"):
        target = os.path.join(root, path.lstrip("/"))
    else:
        target = os.path.join(os.path.dirname(page_path), path)
    target = os.path.normpath(target)
    if path.endswith("/") or os.path.isdir(target):
        target = os.path.join(target, "index.html")
    return target, frag


# ---------------------------------------------------------------- PDF text

OBJ = re.compile(rb"(\d+)\s+(\d+)\s+obj\b(.*?)\bendobj", re.S)
REF = re.compile(rb"(\d+)\s+\d+\s+R")


class Pdf:
    def __init__(self, data):
        self.objs = {int(m.group(1)): m.group(3) for m in OBJ.finditer(data)}
        if b"/ObjStm" in data:
            raise ValueError("uses object streams, which this checker cannot read")
        self.cmaps = {}

    def dict_of(self, num):
        body = self.objs.get(num, b"")
        i = body.find(b"stream")
        return body[:i] if i >= 0 else body

    def stream(self, num):
        body = self.objs.get(num, b"")
        m = re.search(rb"stream\r?\n", body)
        if not m:
            return b""
        raw = body[m.end():body.rfind(b"endstream")]
        head = body[:m.start()]
        if b"/FlateDecode" in head:
            try:
                return zlib.decompress(raw)
            except zlib.error:
                return zlib.decompressobj().decompress(raw)
        return raw

    @staticmethod
    def value(d, key):
        """Raw value of /key in dict text d: a <<dict>>, [array], ref or token."""
        m = re.search(rb"/" + key + rb"(?![A-Za-z0-9])\s*", d)
        if not m:
            return None
        i = m.end()
        if d.startswith(b"<<", i) or d.startswith(b"[", i):
            open_, close = (b"<<", b">>") if d.startswith(b"<<", i) else (b"[", b"]")
            depth, j = 0, i
            while j < len(d):
                if d.startswith(open_, j):
                    depth += 1
                    j += len(open_)
                elif d.startswith(close, j):
                    depth -= 1
                    j += len(close)
                    if depth == 0:
                        return d[i:j]
                else:
                    j += 1
            return d[i:]
        r = REF.match(d, i)
        if r:
            return r.group(0)
        return re.match(rb"[^/\s<>\[\]]*", d[i:]).group(0)

    def deref(self, v):
        """Follow a single 'N 0 R' to that object's dict text."""
        if v is None:
            return None
        m = REF.fullmatch(v.strip())
        return self.dict_of(int(m.group(1))) if m else v

    def named_refs(self, d):
        return {n: int(r) for n, r in re.findall(rb"/([^\s/<>\[\]()]+)\s*(\d+)\s+\d+\s+R", d or b"")}

    def cmap(self, font_num):
        if font_num in self.cmaps:
            return self.cmaps[font_num]
        table, width = {}, 1
        tu = self.value(self.dict_of(font_num), b"ToUnicode")
        m = REF.fullmatch(tu.strip()) if tu else None
        if m:
            text = self.stream(int(m.group(1)))
            for block in re.findall(rb"beginbfchar(.*?)endbfchar", text, re.S):
                for src, dst in re.findall(rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
                    table[int(src, 16)] = utf16(dst)
                    width = max(width, len(src) // 2)
            for block in re.findall(rb"beginbfrange(.*?)endbfrange", text, re.S):
                for lo, hi, dst in re.findall(
                        rb"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]+>|\[[^\]]*\])", block):
                    width = max(width, len(lo) // 2)
                    lo, hi = int(lo, 16), int(hi, 16)
                    if dst.startswith(b"["):
                        for k, d in enumerate(re.findall(rb"<([0-9A-Fa-f]+)>", dst)):
                            table[lo + k] = utf16(d)
                    else:
                        base = int(dst[1:-1], 16)
                        for c in range(lo, hi + 1):
                            table[c] = chr(base + c - lo) if base + c - lo < 0x110000 else ""
        self.cmaps[font_num] = (table, width)
        return self.cmaps[font_num]

    def text_of(self, content, resources, depth=0):
        fonts = self.named_refs(self.deref(self.value(resources or b"", b"Font")))
        xobjs = self.named_refs(self.deref(self.value(resources or b"", b"XObject")))
        out, cur, last_name, nums, in_tj = [], ({}, 1), None, [], False
        for tok in TOKENS.finditer(content):
            op, name, hexs, lit, num = (tok.group(g) for g in ("op", "name", "hex", "lit", "num"))
            whole = tok.group(0)
            if num is not None:
                nums = (nums + [float(num)])[-6:]
                continue
            if whole == b"[":
                in_tj, nums = True, []
            elif whole == b"]":
                in_tj = False
            elif name is not None:
                last_name = name
            elif hexs is not None or lit is not None:
                if in_tj and nums and nums[-1] < -200:
                    out.append(" ")  # a wide kern inside TJ is a visual space
                if hexs is not None:
                    h = re.sub(rb"[\s<>]", b"", hexs).decode()
                    out.append(decode(bytes.fromhex(h + ("0" if len(h) % 2 else "")), cur))
                else:
                    out.append(decode(unescape(lit[1:-1]), cur))
            elif op == b"Tf" and last_name in fonts:
                cur = self.cmap(fonts[last_name])
            elif op == b"Do" and depth < 5 and last_name in xobjs:
                n = xobjs[last_name]
                d = self.dict_of(n)
                if b"/Form" in d:
                    res = self.deref(self.value(d, b"Resources")) or resources
                    out.append(self.text_of(self.stream(n), res, depth + 1))
            elif op in (b"Td", b"TD"):
                # glyph-by-glyph layouts move along the line; only a vertical move is a new line
                if nums and abs(nums[-1]) > 0.01:
                    out.append("\n")
            elif op in (b"ET", b"Tm", b"T*", b"'", b'"'):
                out.append("\n")
            nums = []
        return "".join(out)

    def text(self):
        pages = [n for n in sorted(self.objs) if re.search(rb"/Type\s*/Page(?![s\w])", self.dict_of(n))]
        out = []
        for n in pages:
            d = self.dict_of(n)
            res, parent = self.value(d, b"Resources"), d
            while res is None:  # inherited from the page tree
                p = self.value(parent, b"Parent")
                if not p:
                    break
                parent = self.deref(p)
                res = self.value(parent, b"Resources")
            res = self.deref(res)
            contents = self.value(d, b"Contents") or b""
            streams = b"".join(self.stream(int(r)) + b"\n" for r in REF.findall(contents))
            out.append(self.text_of(streams, res))
        return "\n".join(out)


TOKENS = re.compile(
    rb"(?P<hex><[0-9A-Fa-f\s]*>)(?!>)|(?P<lit>\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\))"
    rb"|/(?P<name>[^\s/<>\[\]()]+)|(?P<num>[-+]?\d*\.?\d+)|(?P<op>[A-Za-z'\"*]+)|<<|>>|\[|\]", re.S)


def utf16(hexstr):
    h = hexstr.decode()
    b = bytes.fromhex(h.rjust(-(-len(h) // 4) * 4, "0"))
    try:
        return b.decode("utf-16-be")
    except UnicodeDecodeError:
        return ""


def unescape(s):
    s = re.sub(rb"\\\r?\n", b"", s)
    esc = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}

    def sub(m):
        g = m.group(1)
        if g in esc:
            return esc[g]
        if g[:1].isdigit():
            return bytes([int(g, 8) & 0xFF])
        return g
    return re.sub(rb"\\([0-7]{1,3}|.)", sub, s)


def decode(raw, cmap):
    table, width = cmap
    if not table:
        return raw.decode("latin-1")
    out = []
    for i in range(0, len(raw) - width + 1, width):
        code = int.from_bytes(raw[i:i + width], "big")
        out.append(table.get(code, ""))
    return "".join(out)


def pdf_text(path):
    with open(path, "rb") as f:
        data = f.read()
    return Pdf(data).text()


# ---------------------------------------------------------------- checks

def site_files(root):
    for dirpath, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            yield os.path.join(dirpath, name)


def check(root):
    root = os.path.abspath(root)
    problems = []
    rel = lambda p: os.path.relpath(p, root).replace(os.sep, "/")
    files = sorted(site_files(root))
    html = [f for f in files if f.lower().endswith((".html", ".htm"))]
    pages = {}

    for f in html:
        p = parse_html(f)
        pages[os.path.normpath(f)] = p
        for e in p.errors:
            problems.append(f"{rel(f)}: HTML {e}")
        noindex = "noindex" in p.meta.get("robots", "").lower()
        if not p.title.strip():
            problems.append(f"{rel(f)}: missing <title>")
        if not noindex:
            if not p.meta.get("description", "").strip():
                problems.append(f"{rel(f)}: missing meta description")
            if not p.canonical:
                problems.append(f"{rel(f)}: missing canonical link")
            if not p.meta.get("og:image", "").strip():
                problems.append(f"{rel(f)}: missing og:image")
        for i, block in enumerate(p.jsonld, 1):
            try:
                json.loads(block)
            except ValueError as e:
                problems.append(f"{rel(f)}: JSON-LD block {i} does not parse ({e})")

    for f in html:
        p = pages[os.path.normpath(f)]
        for ref, line in p.links:
            if ref.lower().startswith("tel:"):
                problems.append(f"{rel(f)}:{line}: phone link {ref!r}")
                continue
            r = resolve(root, f, ref)
            if r is None:
                continue
            target, frag = r
            if not os.path.isfile(target):
                problems.append(f"{rel(f)}:{line}: broken link {ref!r} (no file {rel(target)})")
                continue
            if frag and target.lower().endswith((".html", ".htm")):
                tp = pages.get(target) or parse_html(target)
                if frag not in tp.ids:
                    problems.append(f"{rel(f)}:{line}: broken anchor {ref!r} (no id {frag!r} in {rel(target)})")

    for f in files:
        ext = os.path.splitext(f)[1].lower()
        if ext in TEXT_EXT:
            with open(f, encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            source = "text"
        elif ext == ".pdf":
            try:
                text = pdf_text(f)
            except Exception as e:  # noqa: BLE001 - report, don't crash
                problems.append(f"{rel(f)}: could not read PDF text ({e}); check it by hand")
                continue
            if len(text.strip()) < 20:
                problems.append(f"{rel(f)}: no readable text found in PDF; check it by hand")
            source = "PDF text"
        else:
            continue
        for m in PHONE.finditer(text):
            if source == "PDF text":
                where = rel(f)
            else:
                where = f"{rel(f)}:{text.count(chr(10), 0, m.start()) + 1}"
            problems.append(f"{where}: phone number in {source}: {m.group(0)!r}")

    return problems


def main(argv):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if len(argv) >= 2 and argv[0] == "--dump-pdf":
        print(pdf_text(argv[1]))
        return 0
    root = argv[0] if argv else os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    problems = check(root)
    for p in problems:
        print(p)
    if problems:
        print(f"\n{len(problems)} problem(s) found.")
        return 1
    print("Site check passed: HTML, links, anchors, metadata, JSON-LD, no phone numbers.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
