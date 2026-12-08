"""Tests for check_site.py.  Run: python -m unittest discover tools

Each test copies the real site to a temp folder, breaks one thing, and checks
that the checker fails with a message naming it.
"""
import os
import shutil
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import check_site  # noqa: E402

SITE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Built in pieces so this file never contains a phone number itself
FAKE = "(555) " + "010-0199"


def tiny_pdf(text_ops, fonts=""):
    """A minimal one-page PDF; text_ops is the content stream."""
    content = zlib.compress(text_ops.encode("latin-1"))
    objs = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        b"<</Type/Pages/Kids[3 0 R]/Count 1>>",
        ("<</Type/Page/Parent 2 0 R/Resources<</Font<<" + fonts + ">>>>/Contents 4 0 R>>").encode(),
        b"<</Length %d/Filter/FlateDecode>>stream\n" % len(content) + content + b"\nendstream",
    ]
    return objs


def write_pdf(path, objs):
    out = b"%PDF-1.4\n"
    for i, o in enumerate(objs, 1):
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    out += b"trailer<</Root 1 0 R>>\n%%EOF\n"
    with open(path, "wb") as f:
        f.write(out)


class CheckSiteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.site = os.path.join(self.tmp, "site")
        shutil.copytree(SITE, self.site, ignore=shutil.ignore_patterns(".git", "__pycache__"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def edit(self, rel, old, new):
        p = os.path.join(self.site, rel)
        with open(p, encoding="utf-8") as f:
            s = f.read()
        self.assertIn(old, s)
        with open(p, "w", encoding="utf-8") as f:
            f.write(s.replace(old, new, 1))

    def assertFlags(self, needle):
        problems = check_site.check(self.site)
        self.assertTrue(any(needle in p for p in problems), f"{needle!r} not in {problems}")

    def test_real_site_passes(self):
        self.assertEqual(check_site.check(self.site), [])

    def test_broken_link(self):
        self.edit("index.html", 'href="projects/jobsearch-assistant.html"',
                  'href="projects/missing.html"')
        self.assertFlags("broken link 'projects/missing.html'")

    def test_broken_anchor(self):
        self.edit("index.html", 'href="#work"', 'href="#nowhere"')
        self.assertFlags("broken anchor '#nowhere'")

    def test_phone_in_page_text(self):
        self.edit("index.html", "</footer>", f"<p>Call {FAKE}</p></footer>")
        self.assertFlags("phone number in text")

    def test_phone_link(self):
        self.edit("index.html", "</footer>", '<a href="tel:5550100199">x</a></footer>')
        self.assertFlags("phone link")

    def test_phone_in_pdf_literal_text(self):
        write_pdf(os.path.join(self.site, "extra.pdf"),
                  tiny_pdf(f"BT /F1 12 Tf 72 700 Td (Reach me at {FAKE} today) Tj ET"))
        self.assertFlags("extra.pdf: phone number in PDF text")

    def test_phone_in_pdf_glyph_coded_text(self):
        # Identity-H style: 2-byte glyph ids, decoded only through the ToUnicode map
        text = "Tel " + FAKE
        codes = {ch: 0x100 + i for i, ch in enumerate(sorted(set(text)))}
        cmap = "1 begincodespacerange <0000> <FFFF> endcodespacerange\n%d beginbfchar\n" % len(codes)
        cmap += "".join("<%04X> <%04X>\n" % (c, ord(ch)) for ch, c in codes.items()) + "endbfchar"
        hexstr = "".join("%04X" % codes[ch] for ch in text)
        # one glyph per TD move, as Word writes it
        ops = "BT /F1 12 Tf 1 0 0 -1 72 700 Tm " + " ".join(
            f"<{hexstr[i:i + 4]}>Tj 6.1 -0 TD" for i in range(0, len(hexstr), 4)) + " ET"
        objs = tiny_pdf(ops, fonts="/F1 5 0 R")
        objs.append(b"<</Type/Font/Subtype/Type0/BaseFont/X/Encoding/Identity-H/ToUnicode 6 0 R>>")
        objs.append(b"<</Length %d>>stream\n" % len(cmap) + cmap.encode() + b"\nendstream")
        write_pdf(os.path.join(self.site, "glyphs.pdf"), objs)
        self.assertFlags("glyphs.pdf: phone number in PDF text")

    def test_unclosed_tag(self):
        self.edit("index.html", "</footer>", "<div></footer>")
        self.assertFlags("</footer> but <div>")

    def test_missing_meta_description(self):
        self.edit("projects/jobsearch-assistant.html", 'name="description"', 'name="x-description"')
        self.assertFlags("projects/jobsearch-assistant.html: missing meta description")

    def test_bad_json_ld(self):
        self.edit("index.html", '"@context"', '"@context" oops')
        self.assertFlags("JSON-LD block 1 does not parse")

    def test_noindex_page_only_needs_a_title(self):
        problems = check_site.check(self.site)
        self.assertFalse([p for p in problems if p.startswith("404.html")])


if __name__ == "__main__":
    unittest.main()
