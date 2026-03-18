import json
import unittest

import trustpilot_web_app as web_app
from trustpilot_name_search import MatchResult, ReviewRecord


class TrustpilotWebAppTests(unittest.TestCase):
    def test_serialize_result(self) -> None:
        result = MatchResult(
            review=ReviewRecord(
                domain="example.com",
                review_id="abc",
                reviewer_name="John Smith",
                review_title="Nice",
                review_text="Great support",
                rating=5,
                published_date="2026-03-16T10:00:00.000Z",
                review_url="https://www.trustpilot.com/reviews/abc",
                page=1,
                language="en",
            ),
            score=0.91,
            confidence="high",
            reasons=["first-name:exact", "last-name:exact"],
        )
        payload = web_app.serialize_result(result)
        self.assertEqual(payload["review"]["domain"], "example.com")
        self.assertEqual(payload["confidence"], "high")

    def test_build_index_html_contains_default_values(self) -> None:
        html = web_app.build_index_html(
            {
                "domain_count": 23,
                "max_pages": 10,
                "threshold": 0.5,
                "max_results": 100,
                "domains": ["travelfrom.es", "kissandfly.it"],
                "domains_preview": "travelfrom.es, kissandfly.it",
            }
        )
        self.assertIn("Trustpilot Name Finder", html)
        self.assertIn("Start search", html)
        self.assertIn("Date preset", html)
        self.assertIn("autoThreshold", html)
        self.assertIn("dateFrom", html)
        self.assertIn("Lower threshold means wider search", html)
        self.assertIn("4-5 stars only", html)
        self.assertIn("last3months", html)
        self.assertIn("last30days", html)
        self.assertIn("APP_DOMAINS", html)
        self.assertIn("English UI", html)
        self.assertIn("selectAllDomains", html)
        self.assertIn("travelfrom.es", html)
        self.assertIn("/assets/logos/logo-en.png", html)
        self.assertIn("/assets/logos/logo-uk.png", html)


if __name__ == "__main__":
    unittest.main()
