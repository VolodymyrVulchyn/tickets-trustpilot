import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import trustpilot_name_search as tool


def make_html(page: int = 1) -> str:
    payload = {
        "props": {
            "pageProps": {
                "filters": {
                    "pagination": {
                        "currentPage": page,
                        "perPage": 20,
                        "totalCount": 40,
                        "totalPages": 2,
                    }
                },
                "reviews": [
                    {
                        "id": "abc123",
                        "title": "Fast delivery",
                        "text": "Everything was fine.",
                        "rating": 5,
                        "dates": {"publishedDate": "2026-03-16T10:00:00.000Z"},
                        "consumer": {"displayName": "John Smith"},
                        "language": "en",
                    }
                ],
            }
        }
    }
    return (
        '<html><body><script id="__NEXT_DATA__" type="application/json">'
        + json.dumps(payload)
        + "</script></body></html>"
    )


class TrustpilotSearchTests(unittest.TestCase):
    def test_parse_reviews_from_html(self) -> None:
        reviews, total_pages = tool.parse_reviews_from_html("example.com", make_html(page=2))
        self.assertEqual(total_pages, 2)
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0].reviewer_name, "John Smith")
        self.assertEqual(reviews[0].page, 2)

    def test_trustpilot_page_url_uses_native_filters(self) -> None:
        url = tool.trustpilot_page_url(
            "kissandfly.com",
            page=1,
            language="all",
            min_rating=4,
            max_rating_filter=5,
            trustpilot_date_filter="last3months",
        )
        self.assertEqual(
            url,
            "https://www.trustpilot.com/review/kissandfly.com?page=1&languages=all&stars=4&stars=5&date=last3months",
        )

    def test_trustpilot_page_url_omits_star_filters_for_all_stars(self) -> None:
        url = tool.trustpilot_page_url(
            "kissandfly.com",
            page=2,
            language="en",
            min_rating=1,
            max_rating_filter=5,
            trustpilot_date_filter=None,
        )
        self.assertEqual(
            url,
            "https://www.trustpilot.com/review/kissandfly.com?page=2&languages=en",
        )

    def test_exact_name_scores_high(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="1",
            reviewer_name="John Smith",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/1",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "John", "Smith")
        self.assertGreaterEqual(result.score, 0.95)
        self.assertEqual(result.confidence, "high")
        self.assertTrue(tool.is_specific_name_match(result, "John", "Smith"))

    def test_typo_in_last_name_still_matches(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2",
            reviewer_name="Jon Smyth",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "John", "Smith")
        self.assertGreaterEqual(result.score, 0.62)

    def test_transliteration_variant_mariia_matches_maria(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2b",
            reviewer_name="Maria Ivasiuk",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2b",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Mariia", "Ivasiuk")
        self.assertGreaterEqual(result.score, 0.8)

    def test_diminutive_variant_mariyka_matches_mariia(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2c",
            reviewer_name="Mariia Ivasiuk",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2c",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Mariyka", "Ivasiuk")
        self.assertGreaterEqual(result.score, 0.72)

    def test_first_name_only_reviewer_can_match_full_name_query(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2e",
            reviewer_name="Felix",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2e",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Felix", "Durner")
        self.assertTrue(result.first_name_only_match)
        self.assertTrue(tool.is_specific_name_match(result, "Felix", "Durner"))

    def test_honorific_plus_first_name_can_match_full_name_query(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2f",
            reviewer_name="Happy Customer",
            review_title="Miss Sabina helped me",
            review_text="Miss Sabina was very helpful with the booking.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2f",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Sabina", "Safiulova")
        self.assertTrue(result.honorific_first_name_match)
        self.assertTrue(tool.is_specific_name_match(result, "Sabina", "Safiulova"))

    def test_generic_arbitrary_name_works_without_special_case(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2g",
            reviewer_name="Client",
            review_title="Ms Alessandra helped me",
            review_text="Alessandra Bortnik solved everything quickly.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2g",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Alessandra", "Bortnik")
        self.assertTrue(tool.is_specific_name_match(result, "Alessandra", "Bortnik"))

    def test_consonant_signature_handles_spelling_variation_generically(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2h",
            reviewer_name="Natalia Hrytsian",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2h",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Nataliia", "Hrytsian")
        self.assertGreaterEqual(result.first_score, 0.78)

    def test_exact_last_name_with_loose_first_name_still_surfaces(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="2d",
            reviewer_name="Mariia Ivasiuk",
            review_title="Great",
            review_text="Excellent service.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/2d",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Mariyka", "Ivasiuk")
        self.assertGreaterEqual(result.score, 0.72)

    def test_single_name_can_match_with_penalty(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="3",
            reviewer_name="John",
            review_title="Good",
            review_text="Thanks.",
            rating=4,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/3",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "John", "Smith")
        self.assertGreaterEqual(result.score, 0.62)
        self.assertIn("single-token-reviewer-name", result.reasons)

    def test_generic_alias_is_penalized(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="4",
            reviewer_name="Customer",
            review_title="Good",
            review_text="The booking process was smooth.",
            rating=4,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/4",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "John", "Smith")
        self.assertLess(result.score, 0.62)
        self.assertIn("generic-reviewer-name", result.reasons)

    def test_full_name_in_review_text_promotes_match(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="4b",
            reviewer_name="Happy Customer",
            review_title="About Mariia Ivasiuk",
            review_text="Mariia Ivasiuk handled this case very well.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/4b",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Mariia", "Ivasiuk")
        self.assertGreaterEqual(result.score, 0.74)
        self.assertIn("name-found-in-review-text", result.reasons)

    def test_last_name_in_text_and_fuzzy_first_name_can_pass(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="4c",
            reviewer_name="Happy Customer",
            review_title="Support by Maria",
            review_text="Ivasiuk solved my problem quickly.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/4c",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Mariyka", "Ivasiuk")
        self.assertGreaterEqual(result.score, 0.62)

    def test_weak_name_match_is_rejected_for_specific_full_name(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="4d",
            reviewer_name="Music Records",
            review_title="Very good service",
            review_text="The rate was good and everything was smooth.",
            rating=5,
            published_date="2026-03-16",
            review_url="https://www.trustpilot.com/reviews/4d",
            page=1,
            language="en",
        )
        result = tool.score_review_match(review, "Andreana", "Lopez")
        self.assertFalse(tool.is_specific_name_match(result, "Andreana", "Lopez"))

    def test_auto_threshold_is_higher_for_full_name(self) -> None:
        self.assertEqual(tool.auto_threshold("Andreana", "Lopez"), 0.55)
        self.assertEqual(tool.auto_threshold("Andreana", ""), 0.50)

    def test_search_reviews_retries_timeout_domains(self) -> None:
        timed_out = tool.DomainSearchResult(
            domain="retry.com",
            matches=[],
            scanned_pages=0,
            total_reviews_seen=0,
            stopped_early_by_date=False,
            error="Timeout while reading Trustpilot page",
        )
        recovered_review = tool.ReviewRecord(
            domain="retry.com",
            review_id="7",
            reviewer_name="Andreana Lopez",
            review_title="Great",
            review_text="Andreana Lopez helped me a lot.",
            rating=5,
            published_date="2026-01-29T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/7",
            page=1,
            language="en",
        )
        recovered = tool.DomainSearchResult(
            domain="retry.com",
            matches=[tool.score_review_match(recovered_review, "Andreana", "Lopez")],
            scanned_pages=1,
            total_reviews_seen=1,
            stopped_early_by_date=False,
            error=None,
        )

        call_count = {"value": 0}

        def fake_search(*args, **kwargs):
            call_count["value"] += 1
            return timed_out if call_count["value"] == 1 else recovered

        with patch("trustpilot_name_search.search_domain_reviews_detailed_with_dates", side_effect=fake_search):
            response = tool.search_reviews_detailed(
                domains=["retry.com"],
                first_name="Andreana",
                last_name="Lopez",
                language="all",
                max_pages=5,
                threshold=0.2,
                max_results=20,
                pause_seconds=0.0,
                timeout=5.0,
                max_workers=1,
            )

        self.assertEqual(len(response.matches), 1)
        self.assertEqual(response.matches[0].review.review_id, "7")

    def test_search_reviews_retries_timeout_domains_multiple_times(self) -> None:
        timed_out = tool.DomainSearchResult(
            domain="retry-2.com",
            matches=[],
            scanned_pages=0,
            total_reviews_seen=0,
            stopped_early_by_date=False,
            error="Timeout while reading Trustpilot page",
        )
        recovered_review = tool.ReviewRecord(
            domain="retry-2.com",
            review_id="8",
            reviewer_name="Andreana Lopez",
            review_title="Great",
            review_text="Andreana Lopez helped me a lot.",
            rating=5,
            published_date="2026-01-29T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/8",
            page=1,
            language="en",
        )
        recovered = tool.DomainSearchResult(
            domain="retry-2.com",
            matches=[tool.score_review_match(recovered_review, "Andreana", "Lopez")],
            scanned_pages=1,
            total_reviews_seen=1,
            stopped_early_by_date=False,
            error=None,
        )

        calls = {"value": 0}

        def fake_search(*args, **kwargs):
            calls["value"] += 1
            if calls["value"] < 3:
                return timed_out
            return recovered

        with patch("trustpilot_name_search.search_domain_reviews_detailed_with_dates", side_effect=fake_search):
            response = tool.search_reviews_detailed(
                domains=["retry-2.com"],
                first_name="Andreana",
                last_name="Lopez",
                language="all",
                max_pages=5,
                threshold=0.2,
                max_results=20,
                pause_seconds=0.0,
                timeout=5.0,
                max_workers=1,
            )

        self.assertEqual(len(response.matches), 1)
        self.assertEqual(response.matches[0].review.review_id, "8")

    def test_deduplicate_matches_keeps_one_review_id(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="same-review",
            reviewer_name="Andreana Lopez",
            review_title="Great",
            review_text="Andreana Lopez helped me a lot.",
            rating=5,
            published_date="2026-01-29T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/same-review",
            page=1,
            language="en",
        )
        first = tool.score_review_match(review, "Andreana", "Lopez")
        second = tool.score_review_match(review, "Andreana", "Lopez")
        deduped = tool.deduplicate_matches([first, second])
        self.assertEqual(len(deduped), 1)
        self.assertEqual(deduped[0].review.review_id, "same-review")

    def test_load_domains_from_file_supports_tabs_and_newlines(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "domains.txt"
            path.write_text("a.com\tb.com\nc.com a.com", encoding="utf-8")
            domains = tool.load_domains_from_file(path)
        self.assertEqual(domains, ["a.com", "b.com", "c.com"])

    def test_review_in_date_range(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="5",
            reviewer_name="John Smith",
            review_title="Good",
            review_text="Thanks.",
            rating=4,
            published_date="2026-03-16T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/5",
            page=1,
            language="en",
        )
        self.assertTrue(
            tool.review_in_date_range(
                review,
                tool.parse_user_date("2026-03-01"),
                tool.parse_user_date("2026-03-31"),
            )
        )
        self.assertFalse(
            tool.review_in_date_range(
                review,
                tool.parse_user_date("2026-04-01"),
                None,
            )
        )

    def test_review_matches_rating(self) -> None:
        review = tool.ReviewRecord(
            domain="example.com",
            review_id="5b",
            reviewer_name="John Smith",
            review_title="Good",
            review_text="Thanks.",
            rating=5,
            published_date="2026-03-16T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/5b",
            page=1,
            language="en",
        )
        self.assertTrue(tool.review_matches_rating(review, 4, 5))
        self.assertFalse(tool.review_matches_rating(review, 1, 4))

    def test_search_reviews_detailed_keeps_partial_results_when_one_domain_fails(self) -> None:
        review = tool.ReviewRecord(
            domain="good.com",
            review_id="6",
            reviewer_name="John Smith",
            review_title="Good",
            review_text="Thanks.",
            rating=4,
            published_date="2026-03-16T10:00:00.000Z",
            review_url="https://www.trustpilot.com/reviews/6",
            page=1,
            language="en",
        )

        def fake_search(domain, *args, **kwargs):
            if domain == "bad.com":
                return tool.DomainSearchResult(
                    domain=domain,
                    matches=[],
                    scanned_pages=0,
                    total_reviews_seen=0,
                    stopped_early_by_date=False,
                    error="HTTP 404",
                )
            return tool.DomainSearchResult(
                domain=domain,
                matches=[tool.score_review_match(review, "John", "Smith")],
                scanned_pages=1,
                total_reviews_seen=1,
                stopped_early_by_date=False,
            )

        with patch("trustpilot_name_search.search_domain_reviews_detailed_with_dates", side_effect=fake_search):
            response = tool.search_reviews_detailed(
                domains=["good.com", "bad.com"],
                first_name="John",
                last_name="Smith",
                language="all",
                max_pages=2,
                threshold=0.62,
                max_results=10,
                pause_seconds=0.0,
                timeout=5.0,
                max_workers=2,
            )

        self.assertEqual(len(response.matches), 1)
        failed = [item for item in response.domain_results if item.error]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0].domain, "bad.com")

    def test_timeout_becomes_domain_warning(self) -> None:
        with patch("trustpilot_name_search.iter_domain_reviews", side_effect=socket.timeout):
            result = tool.search_domain_reviews_detailed_with_dates(
                domain="slow.com",
                first_name="John",
                last_name="Smith",
                language="all",
                max_pages=2,
                threshold=0.62,
                max_results=10,
                pause_seconds=0.0,
                timeout=1.0,
                date_from=None,
                date_to=None,
                min_rating=4,
                max_rating_filter=5,
            )

        self.assertEqual(result.domain, "slow.com")
        self.assertEqual(result.error, "Timeout while reading Trustpilot page")


if __name__ == "__main__":
    unittest.main()
