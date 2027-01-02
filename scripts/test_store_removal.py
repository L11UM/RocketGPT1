import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class StoreRemovalTests(unittest.TestCase):
    def test_store_page_and_public_links_are_removed(self):
        self.assertFalse((ROOT / "store.html").exists())
        pages = list(ROOT.glob("*.html"))
        pages += list((ROOT / "claims").glob("*.html"))
        pages += list((ROOT / "blog" / "articles").glob("*.html"))
        self.assertTrue(pages)
        for page in pages:
            with self.subTest(page=page.relative_to(ROOT)):
                self.assertNotIn("/store.html", page.read_text(encoding="utf-8"))
        self.assertNotIn("/store.html", (ROOT / "sitemap.xml").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
