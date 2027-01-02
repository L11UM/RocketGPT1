import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SiteFontTests(unittest.TestCase):
    def test_public_pages_and_generated_articles_use_current_shared_stylesheet(self):
        stylesheet = "site.css?v=20270103"
        pages = list(ROOT.glob("*.html"))
        pages += list((ROOT / "blog" / "articles").glob("*.html"))
        pages += list((ROOT / "claims").glob("*.html"))

        self.assertTrue(pages)
        for page in pages:
            with self.subTest(page=page.relative_to(ROOT)):
                self.assertIn(stylesheet, page.read_text(encoding="utf-8"))
        template = (ROOT / "scripts" / "publish_daily_blog.py").read_text(encoding="utf-8")
        self.assertIn(stylesheet, template)

    def test_shared_fonts_are_bundled_and_available_offline(self):
        css = (ROOT / "site.css").read_text(encoding="utf-8")
        worker = (ROOT / "rocket-mini-sw.js").read_text(encoding="utf-8")
        for font in ("jost-latin-wght-normal.woff2", "jetbrains-mono-latin-wght-normal.woff2"):
            with self.subTest(font=font):
                self.assertIn(font, css)
                self.assertIn(font, worker)
                self.assertEqual((ROOT / "assets" / "fonts" / font).read_bytes()[:4], b"wOF2")
        self.assertIn("site.css?v=20270103", worker)
        self.assertRegex(css, r"--font:\s*\"Jost\"")
        self.assertRegex(css, r"--mono:\s*\"JetBrains Mono\"")
        self.assertRegex(css, re.compile(r"pre,\s*code,\s*kbd,\s*samp\s*\{[^}]*font-family:\s*var\(--mono\)", re.S))


if __name__ == "__main__":
    unittest.main()
