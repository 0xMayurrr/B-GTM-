"""Unit tests for free DuckDuckGo discovery and URL unwrapping."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app.integrations import web_search as ddg  # noqa: E402


class WebSearchTests(unittest.TestCase):
    def test_unwrap_and_skip_domains(self):
        url = ddg._unwrap_ddg_url("//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample-agency.com%2Fabout")
        self.assertEqual(url, "https://example-agency.com/about")
        self.assertTrue(ddg._should_skip("facebook.com"))
        self.assertTrue(ddg._should_skip("www.instagram.com".removeprefix("www.")))
        self.assertTrue(ddg._should_skip("vanheusenindia.com", "Van Heusen"))
        self.assertTrue(ddg._should_skip("", "Raymond"))
        self.assertFalse(ddg._should_skip("example-agency.com", "Example Studio"))

    def test_search_businesses_mocked(self):
        html = """
        <html><body>
          <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Facme-bakehouse.ae%2F">Acme Bakehouse - Dubai Cakes</a>
          <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.instagram.com%2Facme">Instagram</a>
          <a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fsweetcrumb.ae%2F">Sweet Crumb | Bakery</a>
        </body></html>
        """
        fake_resp = MagicMock()
        fake_resp.status_code = 200
        fake_resp.text = html
        with patch("app.integrations.web_search.requests.post", return_value=fake_resp):
            rows, err = ddg.search_businesses(["homebakes Dubai"], country="UAE", city="Dubai", max_results=10)
        self.assertEqual(err, "")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["domain"], "acme-bakehouse.ae")
        self.assertEqual(rows[0]["company_name"], "Acme Bakehouse")
        self.assertEqual(rows[1]["domain"], "sweetcrumb.ae")


if __name__ == "__main__":
    unittest.main(verbosity=2)
