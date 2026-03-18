#!/usr/bin/env python3
"""Search Trustpilot reviews by approximate reviewer name."""

from __future__ import annotations

import argparse
import csv
import json
import re
import socket
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import date, datetime
from difflib import SequenceMatcher
from html import unescape
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen


DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/123.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
}

DEFAULT_FETCH_RETRIES = 3
DEFAULT_RETRY_DELAY = 0.8
TRUSTPILOT_DATE_FILTERS = {"last30days", "last3months"}


GENERIC_ALIASES = {
    "anonymous",
    "customer",
    "consumer",
    "reviewer",
    "user",
    "client",
    "guest",
}

HONORIFIC_TOKENS = {
    "mr",
    "mrs",
    "ms",
    "miss",
    "dr",
    "sir",
    "madam",
    "madame",
}

VOWELS = set("aeiou")


@dataclass
class ReviewRecord:
    domain: str
    review_id: str
    reviewer_name: str
    review_title: str
    review_text: str
    rating: int
    published_date: str
    review_url: str
    page: int
    language: str


@dataclass
class MatchResult:
    review: ReviewRecord
    score: float
    confidence: str
    reasons: List[str]
    first_score: float = 0.0
    last_score: float = 0.0
    text_first_score: float = 0.0
    text_last_score: float = 0.0
    full_name_in_text: bool = False
    first_name_only_match: bool = False
    honorific_first_name_match: bool = False


@dataclass
class DomainSearchResult:
    domain: str
    matches: List[MatchResult]
    scanned_pages: int
    total_reviews_seen: int
    stopped_early_by_date: bool
    error: Optional[str] = None


@dataclass
class SearchResponse:
    matches: List[MatchResult]
    domain_results: List[DomainSearchResult]


def parse_review_datetime(value: str) -> Optional[datetime]:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def parse_user_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def review_is_before_date(review: ReviewRecord, lower_bound: Optional[date]) -> bool:
    if lower_bound is None:
        return False
    published = parse_review_datetime(review.published_date)
    return bool(published and published.date() < lower_bound)


def review_is_after_date(review: ReviewRecord, upper_bound: Optional[date]) -> bool:
    if upper_bound is None:
        return False
    published = parse_review_datetime(review.published_date)
    return bool(published and published.date() > upper_bound)


def review_in_date_range(review: ReviewRecord, date_from: Optional[date], date_to: Optional[date]) -> bool:
    if review_is_before_date(review, date_from):
        return False
    if review_is_after_date(review, date_to):
        return False
    return True


def review_matches_rating(review: ReviewRecord, min_rating: int, max_rating: int) -> bool:
    return min_rating <= review.rating <= max_rating


def normalize_text(value: str) -> str:
    value = unicodedata.normalize("NFKD", value or "")
    value = "".join(char for char in value if not unicodedata.combining(char))
    value = value.lower()
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def tokenize_name(value: str) -> List[str]:
    normalized = normalize_text(value)
    if not normalized:
        return []
    return normalized.split()


def tokenize_person_text(value: str) -> List[str]:
    return [token for token in tokenize_name(value) if token not in HONORIFIC_TOKENS]


def similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    return SequenceMatcher(None, left, right).ratio()


def consonant_signature(value: str) -> str:
    normalized = normalize_text(value)
    signature = "".join(char for char in normalized if char.isalnum() and char not in VOWELS and char != " ")
    return signature


def generate_name_forms(value: str) -> List[str]:
    normalized = normalize_text(value)
    if not normalized:
        return []

    forms = {normalized}
    variants = {
        normalized,
        normalized.replace("y", "i"),
        normalized.replace("ii", "i"),
        normalized.replace("iy", "i"),
        normalized.replace("yi", "i"),
    }

    for variant in list(variants):
        variants.add(re.sub(r"([aeiou])\1+", r"\1", variant))

    common_suffixes = ("yka", "ika", "ka", "ochka", "enka", "usha", "sha", "ia", "a")
    for variant in list(variants):
        forms.add(variant)
        if len(variant) >= 4:
            forms.add(variant[:-1])
        if len(variant) >= 5 and variant[-1] in VOWELS:
            forms.add(variant[:-1])
        signature = consonant_signature(variant)
        if len(signature) >= 3:
            forms.add(signature)
        for suffix in common_suffixes:
            if variant.endswith(suffix) and len(variant) - len(suffix) >= 3:
                forms.add(variant[: -len(suffix)])

    return sorted(form for form in forms if form)


def component_score(target: str, candidate_tokens: Sequence[str]) -> Tuple[float, str]:
    if not target:
        return 0.0, "missing-target"

    best_score = 0.0
    best_reason = "no-match"
    for target_form in generate_name_forms(target):
        for token in candidate_tokens:
            for token_form in generate_name_forms(token):
                if token_form == target_form:
                    score, reason = 1.0, "exact"
                elif len(token_form) == 1 and token_form == target_form[:1]:
                    score, reason = 0.74, "initial"
                elif len(target_form) == 1 and target_form == token_form[:1]:
                    score, reason = 0.70, "initial"
                elif token_form.startswith(target_form) or target_form.startswith(token_form):
                    score, reason = 0.90, "prefix"
                else:
                    ratio = similarity(target_form, token_form)
                    if ratio >= 0.92:
                        score, reason = 0.88, "very-close"
                    elif ratio >= 0.82:
                        score, reason = 0.78, "close"
                    elif ratio >= 0.72:
                        score, reason = 0.66, "fuzzy"
                    else:
                        score, reason = ratio * 0.6, "weak"

                if score > best_score:
                    best_score, best_reason = score, reason

    return best_score, best_reason


def classify_confidence(score: float) -> str:
    if score >= 0.9:
        return "high"
    if score >= 0.76:
        return "medium"
    return "low"


def deduplicate_matches(matches: Sequence[MatchResult]) -> List[MatchResult]:
    unique: Dict[str, MatchResult] = {}
    for match in matches:
        key = match.review.review_id or match.review.review_url
        existing = unique.get(key)
        if existing is None or match.score > existing.score:
            unique[key] = match
    return list(unique.values())


def has_honorific_first_name(tokens: Sequence[str], first_name: str) -> bool:
    first_forms = set(generate_name_forms(first_name))
    if not first_forms:
        return False

    normalized_tokens = [normalize_text(token) for token in tokens]
    for index, token in enumerate(normalized_tokens[:-1]):
        if token in HONORIFIC_TOKENS and normalized_tokens[index + 1] in first_forms:
            return True
    return False


def auto_threshold(first_name: str, last_name: str) -> float:
    normalized_first = normalize_text(first_name)
    normalized_last = normalize_text(last_name)
    if normalized_first and normalized_last:
        return 0.55
    if normalized_first:
        return 0.50
    return 0.35


def is_specific_name_match(result: MatchResult, first_name: str, last_name: str) -> bool:
    normalized_first = normalize_text(first_name)
    normalized_last = normalize_text(last_name)

    if normalized_first and normalized_last:
        if result.full_name_in_text and result.text_last_score >= 0.82:
            return True
        if result.last_score >= 0.9 and result.first_score >= 0.72:
            return True
        if result.last_score >= 0.9 and result.text_first_score >= 0.88:
            return True
        if result.text_last_score >= 0.82 and result.text_first_score >= 0.82:
            return True
        if result.first_name_only_match and result.first_score >= 0.95:
            return True
        if result.honorific_first_name_match and result.text_first_score >= 0.95:
            return True
        return False

    if normalized_first:
        return (
            result.first_score >= 0.78
            or result.text_first_score >= 0.9
            or result.first_name_only_match
            or result.honorific_first_name_match
        )

    return True


def build_reasons(
    first_reason: str,
    last_reason: str,
    name_tokens: Sequence[str],
    review: ReviewRecord,
    text_boost: float,
    text_first_reason: Optional[str] = None,
    text_last_reason: Optional[str] = None,
) -> List[str]:
    reasons = []
    if first_reason != "missing-target":
        reasons.append("first-name:" + first_reason)
    if last_reason != "missing-target":
        reasons.append("last-name:" + last_reason)
    if text_first_reason:
        reasons.append("text-first-name:" + text_first_reason)
    if text_last_reason:
        reasons.append("text-last-name:" + text_last_reason)
    if any(token in GENERIC_ALIASES for token in name_tokens):
        reasons.append("generic-reviewer-name")
    if text_boost > 0:
        reasons.append("name-found-in-review-text")
    if len(name_tokens) == 1:
        reasons.append("single-token-reviewer-name")
    if not review.reviewer_name.strip():
        reasons.append("empty-reviewer-name")
    return reasons


def score_review_match(review: ReviewRecord, first_name: str, last_name: str) -> MatchResult:
    candidate_tokens = tokenize_name(review.reviewer_name)
    candidate_full = normalize_text(review.reviewer_name)
    target_first = normalize_text(first_name)
    target_last = normalize_text(last_name)
    target_full = " ".join(token for token in (target_first, target_last) if token)
    text_space = normalize_text(" ".join((review.review_title, review.review_text)))
    raw_text_tokens = tokenize_name(text_space)
    text_tokens = [token for token in raw_text_tokens if token not in HONORIFIC_TOKENS]

    reviewer_first_score, first_reason = component_score(target_first, candidate_tokens)
    reviewer_last_score, last_reason = component_score(target_last, candidate_tokens) if target_last else (0.0, "missing-target")
    text_first_score, text_first_reason = component_score(target_first, text_tokens)
    text_last_score, text_last_reason = component_score(target_last, text_tokens) if target_last else (0.0, "missing-target")
    first_name_only_match = bool(target_first and len(candidate_tokens) == 1 and reviewer_first_score >= 0.95) if candidate_tokens else False
    honorific_first_name_match = has_honorific_first_name(raw_text_tokens, target_first)
    first_score = max(reviewer_first_score, text_first_score * 0.92)
    last_score = max(reviewer_last_score, text_last_score * 0.96)
    full_score = 0.0
    if target_full:
        for target_form in generate_name_forms(target_full):
            for candidate_form in generate_name_forms(candidate_full):
                full_score = max(full_score, similarity(target_form, candidate_form))
            if target_form and target_form in text_space:
                full_score = max(full_score, 0.94)

    text_boost = 0.0
    full_name_in_text = False
    for target_form in generate_name_forms(target_full):
        if target_form and target_form in text_space:
            full_name_in_text = True
            break

    first_name_in_text = any(target_form in text_space for target_form in generate_name_forms(target_first))
    last_name_in_text = any(target_form in text_space for target_form in generate_name_forms(target_last))

    if full_name_in_text:
        text_boost = 0.22
    elif first_name_in_text and last_name_in_text:
        text_boost = 0.16
    elif first_name_in_text:
        text_boost = 0.05
    elif last_name_in_text:
        text_boost = 0.03
    if honorific_first_name_match:
        text_boost = max(text_boost, 0.10)

    if target_last:
        score = max(
            (first_score * 0.56) + (last_score * 0.34) + (full_score * 0.10),
            full_score * 0.92,
        )
        if last_score >= 0.96 and first_score >= 0.45:
            score = max(score, 0.78)
        elif last_score >= 0.96 and (reviewer_first_score >= 0.28 or text_first_score >= 0.42):
            score = max(score, 0.68)
        elif last_score >= 0.82 and first_score >= 0.38:
            score = max(score, 0.64)
        elif first_name_only_match:
            score = max(score, 0.63)
        elif honorific_first_name_match and text_first_score >= 0.95:
            score = max(score, 0.66)
        if last_score < 0.25:
            score *= 0.88
        if not any(token == target_last for token in candidate_tokens):
            score *= 0.95
        if len(candidate_tokens) == 1 and first_score >= 0.9:
            score = max(score, 0.64)
    else:
        score = max(first_score, full_score)

    if target_first and first_score < 0.25:
        score *= 0.75

    if any(token in GENERIC_ALIASES for token in candidate_tokens):
        score *= 0.7

    if full_name_in_text:
        score = max(score, 0.82)
    elif first_name_in_text and last_name_in_text:
        score = max(score, 0.72)
    elif last_name_in_text and first_score >= 0.4:
        score = max(score, 0.62)

    score = min(score + text_boost, 1.0)
    reasons = build_reasons(
        first_reason,
        last_reason,
        candidate_tokens,
        review,
        text_boost,
        None if text_first_score < 0.45 else text_first_reason,
        None if text_last_score < 0.45 else text_last_reason,
    )
    return MatchResult(
        review=review,
        score=round(score, 4),
        confidence=classify_confidence(score),
        reasons=reasons,
        first_score=round(first_score, 4),
        last_score=round(last_score, 4),
        text_first_score=round(text_first_score, 4),
        text_last_score=round(text_last_score, 4),
        full_name_in_text=full_name_in_text,
        first_name_only_match=first_name_only_match,
        honorific_first_name_match=honorific_first_name_match,
    )


def extract_next_data(html: str) -> Dict[str, object]:
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if not match:
        raise ValueError("Could not find __NEXT_DATA__ in Trustpilot page")
    return json.loads(unescape(match.group(1)))


def fetch_url(url: str, timeout: float) -> str:
    current_url = url
    delay = DEFAULT_RETRY_DELAY
    for attempt in range(DEFAULT_FETCH_RETRIES):
        redirect_url = current_url
        for _ in range(10):
            request = Request(redirect_url, headers=DEFAULT_HEADERS)
            try:
                with urlopen(request, timeout=timeout) as response:
                    charset = response.headers.get_content_charset() or "utf-8"
                    return response.read().decode(charset, errors="replace")
            except HTTPError as error:
                if error.code not in {301, 302, 303, 307, 308}:
                    raise
                redirect_to = error.headers.get("Location")
                if not redirect_to:
                    raise
                redirect_url = urljoin(redirect_url, redirect_to)
            except (socket.timeout, TimeoutError, URLError) as error:
                is_last_attempt = attempt == DEFAULT_FETCH_RETRIES - 1
                if isinstance(error, URLError) and "timed out" not in str(error.reason).lower():
                    raise
                if is_last_attempt:
                    raise
                time.sleep(delay)
                delay *= 1.8
                break
        else:
            raise ValueError("Too many redirects while loading Trustpilot page")
    raise ValueError("Too many redirects while loading Trustpilot page")


def build_review_url(domain: str, review_id: str) -> str:
    return f"https://www.trustpilot.com/reviews/{review_id}"


def build_star_filters(min_rating: int, max_rating: int) -> List[str]:
    if min_rating <= 1 and max_rating >= 5:
        return []
    return [str(star) for star in range(max(min_rating, 1), min(max_rating, 5) + 1)]


def trustpilot_page_url(
    domain: str,
    page: int,
    language: str,
    min_rating: int = 1,
    max_rating_filter: int = 5,
    trustpilot_date_filter: Optional[str] = None,
) -> str:
    params: List[Tuple[str, str | int]] = [("page", page), ("languages", language)]
    for star in build_star_filters(min_rating, max_rating_filter):
        params.append(("stars", star))
    if trustpilot_date_filter in TRUSTPILOT_DATE_FILTERS:
        params.append(("date", trustpilot_date_filter))
    return f"https://www.trustpilot.com/review/{domain}?{urlencode(params, doseq=True)}"


def parse_reviews_from_html(domain: str, html: str) -> Tuple[List[ReviewRecord], int]:
    data = extract_next_data(html)
    page_props = data["props"]["pageProps"]
    pagination = page_props["filters"]["pagination"]
    reviews = []
    for item in page_props["reviews"]:
        consumer = item.get("consumer") or {}
        reviews.append(
            ReviewRecord(
                domain=domain,
                review_id=item["id"],
                reviewer_name=consumer.get("displayName") or "",
                review_title=item.get("title") or "",
                review_text=item.get("text") or "",
                rating=item.get("rating") or 0,
                published_date=(item.get("dates") or {}).get("publishedDate") or "",
                review_url=build_review_url(domain, item["id"]),
                page=pagination.get("currentPage") or 1,
                language=item.get("language") or "",
            )
        )
    return reviews, int(pagination.get("totalPages") or 1)


def iter_domain_reviews(
    domain: str,
    language: str,
    max_pages: int,
    pause_seconds: float,
    timeout: float,
    min_rating: int = 1,
    max_rating_filter: int = 5,
    trustpilot_date_filter: Optional[str] = None,
) -> Iterable[Tuple[int, List[ReviewRecord]]]:
    total_pages = None
    page = 1

    while page <= max_pages and (total_pages is None or page <= total_pages):
        html = fetch_url(
            trustpilot_page_url(
                domain,
                page,
                language,
                min_rating=min_rating,
                max_rating_filter=max_rating_filter,
                trustpilot_date_filter=trustpilot_date_filter,
            ),
            timeout=timeout,
        )
        reviews, total_pages = parse_reviews_from_html(domain, html)
        yield page, reviews
        page += 1
        if page <= max_pages and total_pages and page <= total_pages and pause_seconds > 0:
            time.sleep(pause_seconds)


def search_domain_reviews_detailed(
    domain: str,
    first_name: str,
    last_name: str,
    language: str,
    max_pages: int,
    threshold: float,
    max_results: int,
    pause_seconds: float,
    timeout: float,
    min_rating: int = 1,
    max_rating_filter: int = 5,
    trustpilot_date_filter: Optional[str] = None,
) -> DomainSearchResult:
    return search_domain_reviews_detailed_with_dates(
        domain=domain,
        first_name=first_name,
        last_name=last_name,
        language=language,
        max_pages=max_pages,
        threshold=threshold,
        max_results=max_results,
        pause_seconds=pause_seconds,
        timeout=timeout,
        date_from=None,
        date_to=None,
        min_rating=min_rating,
        max_rating_filter=max_rating_filter,
        trustpilot_date_filter=trustpilot_date_filter,
    )


def search_reviews_detailed(
    domains: Sequence[str],
    first_name: str,
    last_name: str,
    language: str,
    max_pages: int,
    threshold: float,
    max_results: int,
    pause_seconds: float,
    timeout: float,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    max_workers: int = 6,
    min_rating: int = 1,
    max_rating_filter: int = 5,
    auto_threshold_enabled: bool = False,
    trustpilot_date_filter: Optional[str] = None,
) -> SearchResponse:
    effective_threshold = auto_threshold(first_name, last_name) if auto_threshold_enabled else threshold
    domain_results: List[DomainSearchResult] = []
    worker_count = max(1, min(max_workers, len(domains) or 1))

    with ThreadPoolExecutor(max_workers=worker_count) as executor:
        futures = [
            executor.submit(
                search_domain_reviews_detailed_with_dates,
                domain,
                first_name,
                last_name,
                language,
                max_pages,
                effective_threshold,
                max_results,
                pause_seconds,
                timeout,
                date_from,
                date_to,
                min_rating,
                max_rating_filter,
                trustpilot_date_filter,
            )
            for domain in domains
        ]
        for future in as_completed(futures):
            domain_results.append(future.result())

    retryable_results = [
        item for item in domain_results
        if item.error and ("Timeout" in item.error or "Network error" in item.error)
    ]
    retry_attempts = (
        (max(pause_seconds, 0.4), timeout * 1.5),
        (max(pause_seconds, 0.7), timeout * 2.0),
    )
    for retry_pause, retry_timeout in retry_attempts:
        retryable_results = [
            item for item in domain_results
            if item.error and ("Timeout" in item.error or "Network error" in item.error)
        ]
        if not retryable_results:
            break

        replacement_results: List[DomainSearchResult] = []
        for item in retryable_results:
            retry_result = search_domain_reviews_detailed_with_dates(
                item.domain,
                first_name,
                last_name,
                language,
                max_pages,
                effective_threshold,
                max_results,
                retry_pause,
                retry_timeout,
                date_from,
                date_to,
                min_rating,
                max_rating_filter,
                trustpilot_date_filter,
            )
            replacement_results.append(retry_result)

        replacement_map = {item.domain: item for item in replacement_results if not item.error}
        if replacement_map:
            domain_results = [
                replacement_map.get(item.domain, item)
                for item in domain_results
            ]

    matches: List[MatchResult] = []
    for outcome in domain_results:
        matches.extend(outcome.matches)

    matches = deduplicate_matches(matches)
    matches.sort(
        key=lambda item: (
            -item.score,
            item.review.domain,
            item.review.reviewer_name.lower(),
            item.review.published_date,
        )
    )
    return SearchResponse(matches=matches[:max_results], domain_results=sorted(domain_results, key=lambda item: item.domain))


def search_domain_reviews_detailed_with_dates(
    domain: str,
    first_name: str,
    last_name: str,
    language: str,
    max_pages: int,
    threshold: float,
    max_results: int,
    pause_seconds: float,
    timeout: float,
    date_from: Optional[date],
    date_to: Optional[date],
    min_rating: int,
    max_rating_filter: int,
    trustpilot_date_filter: Optional[str] = None,
) -> DomainSearchResult:
    matches: List[MatchResult] = []
    scanned_pages = 0
    total_reviews_seen = 0
    stopped_early_by_date = False

    try:
        for page, page_reviews in iter_domain_reviews(
            domain,
            language,
            max_pages,
            pause_seconds,
            timeout,
            min_rating=min_rating,
            max_rating_filter=max_rating_filter,
            trustpilot_date_filter=trustpilot_date_filter,
        ):
            scanned_pages = page
            total_reviews_seen += len(page_reviews)
            page_is_older_than_range = bool(page_reviews) and all(
                review_is_before_date(review, date_from) for review in page_reviews
            )
            for review in page_reviews:
                if not review_matches_rating(review, min_rating, max_rating_filter):
                    continue
                if not review_in_date_range(review, date_from, date_to):
                    continue
                result = score_review_match(review, first_name, last_name)
                if not is_specific_name_match(result, first_name, last_name):
                    continue
                if result.score >= threshold:
                    matches.append(result)
            if page_is_older_than_range:
                stopped_early_by_date = True
                break
    except HTTPError as error:
        return DomainSearchResult(
            domain=domain,
            matches=[],
            scanned_pages=scanned_pages,
            total_reviews_seen=total_reviews_seen,
            stopped_early_by_date=stopped_early_by_date,
            error=f"HTTP {error.code}",
        )
    except URLError as error:
        return DomainSearchResult(
            domain=domain,
            matches=[],
            scanned_pages=scanned_pages,
            total_reviews_seen=total_reviews_seen,
            stopped_early_by_date=stopped_early_by_date,
            error=f"Network error: {error.reason}",
        )
    except socket.timeout:
        return DomainSearchResult(
            domain=domain,
            matches=[],
            scanned_pages=scanned_pages,
            total_reviews_seen=total_reviews_seen,
            stopped_early_by_date=stopped_early_by_date,
            error="Timeout while reading Trustpilot page",
        )
    except TimeoutError:
        return DomainSearchResult(
            domain=domain,
            matches=[],
            scanned_pages=scanned_pages,
            total_reviews_seen=total_reviews_seen,
            stopped_early_by_date=stopped_early_by_date,
            error="Timeout while reading Trustpilot page",
        )
    except ValueError as error:
        return DomainSearchResult(
            domain=domain,
            matches=[],
            scanned_pages=scanned_pages,
            total_reviews_seen=total_reviews_seen,
            stopped_early_by_date=stopped_early_by_date,
            error=f"Parse error: {error}",
        )

    matches.sort(
        key=lambda item: (
            -item.score,
            item.review.domain,
            item.review.reviewer_name.lower(),
            item.review.published_date,
        )
    )
    return DomainSearchResult(
        domain=domain,
        matches=matches[:max_results],
        scanned_pages=scanned_pages,
        total_reviews_seen=total_reviews_seen,
        stopped_early_by_date=stopped_early_by_date,
    )


def search_reviews(
    domains: Sequence[str],
    first_name: str,
    last_name: str,
    language: str,
    max_pages: int,
    threshold: float,
    max_results: int,
    pause_seconds: float,
    timeout: float,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    max_workers: int = 6,
    min_rating: int = 1,
    max_rating_filter: int = 5,
    auto_threshold_enabled: bool = False,
    trustpilot_date_filter: Optional[str] = None,
) -> List[MatchResult]:
    return search_reviews_detailed(
        domains=domains,
        first_name=first_name,
        last_name=last_name,
        language=language,
        max_pages=max_pages,
        threshold=threshold,
        max_results=max_results,
        pause_seconds=pause_seconds,
        timeout=timeout,
        date_from=date_from,
        date_to=date_to,
        max_workers=max_workers,
        min_rating=min_rating,
        max_rating_filter=max_rating_filter,
        auto_threshold_enabled=auto_threshold_enabled,
        trustpilot_date_filter=trustpilot_date_filter,
    ).matches


def load_domains_from_file(path: Path) -> List[str]:
    raw = path.read_text(encoding="utf-8")
    domains = [token.strip() for token in re.split(r"[\s,]+", raw) if token.strip()]
    seen = set()
    unique_domains = []
    for domain in domains:
        if domain not in seen:
            seen.add(domain)
            unique_domains.append(domain)
    return unique_domains


def print_text_results(results: Sequence[MatchResult]) -> None:
    if not results:
        print("No matches found.")
        return

    for index, result in enumerate(results, start=1):
        review = result.review
        preview = " ".join(review.review_text.split())
        if len(preview) > 160:
            preview = preview[:157] + "..."
        reasons = ", ".join(result.reasons)
        print(
            f"{index}. score={result.score:.2f} confidence={result.confidence} "
            f"name={review.reviewer_name!r} domain={review.domain} rating={review.rating} "
            f"page={review.page} published={review.published_date}"
        )
        print(f"   title: {review.review_title}")
        print(f"   text : {preview}")
        print(f"   why  : {reasons}")
        print(f"   link : {review.review_url}")


def write_csv_results(path: Path, results: Sequence[MatchResult]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "score",
                "confidence",
                "domain",
                "reviewer_name",
                "rating",
                "published_date",
                "page",
                "language",
                "review_title",
                "review_text",
                "review_url",
                "reasons",
            ],
        )
        writer.writeheader()
        for result in results:
            writer.writerow(
                {
                    "score": f"{result.score:.4f}",
                    "confidence": result.confidence,
                    "domain": result.review.domain,
                    "reviewer_name": result.review.reviewer_name,
                    "rating": result.review.rating,
                    "published_date": result.review.published_date,
                    "page": result.review.page,
                    "language": result.review.language,
                    "review_title": result.review.review_title,
                    "review_text": result.review.review_text,
                    "review_url": result.review.review_url,
                    "reasons": ",".join(result.reasons),
                }
            )


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Search Trustpilot review pages for likely matches by reviewer first/last name. "
            "The tool ranks approximate matches because reviewers may use typos, aliases, "
            "or incomplete names."
        )
    )
    parser.add_argument("--domain", action="append", help="Trustpilot business domain, e.g. example.com")
    parser.add_argument("--domains-file", help="Path to a file with domains separated by whitespace, commas, or new lines")
    parser.add_argument("--first-name", required=True, help="Target first name in English")
    parser.add_argument("--last-name", default="", help="Target last name in English")
    parser.add_argument("--language", default="all", help="Trustpilot language filter, e.g. all or en")
    parser.add_argument("--max-pages", type=int, default=5, help="How many review pages to scan per domain")
    parser.add_argument("--threshold", type=float, default=0.62, help="Minimum score from 0.0 to 1.0")
    parser.add_argument("--max-results", type=int, default=50, help="Maximum number of matches to return")
    parser.add_argument("--date-from", help="Only include reviews published on or after YYYY-MM-DD")
    parser.add_argument("--date-to", help="Only include reviews published on or before YYYY-MM-DD")
    parser.add_argument(
        "--trustpilot-date-filter",
        choices=sorted(TRUSTPILOT_DATE_FILTERS),
        help="Optional native Trustpilot date filter such as last30days or last3months",
    )
    parser.add_argument("--max-workers", type=int, default=4, help="How many domains to scan in parallel")
    parser.add_argument("--min-rating", type=int, default=4, help="Minimum Trustpilot star rating to include")
    parser.add_argument("--max-rating-filter", type=int, default=5, help="Maximum Trustpilot star rating to include")
    parser.add_argument("--pause-seconds", type=float, default=0.5, help="Delay between Trustpilot page requests")
    parser.add_argument("--timeout", type=float, default=45.0, help="Network timeout per request in seconds")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of text")
    parser.add_argument("--csv", dest="csv_path", help="Optional path to export CSV results")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    domains = list(args.domain or [])

    if args.domains_file:
        try:
            domains.extend(load_domains_from_file(Path(args.domains_file)))
        except OSError as error:
            print(f"Could not read domains file: {error}", file=sys.stderr)
            return 1

    domains = list(dict.fromkeys(domain for domain in domains if domain))

    if args.max_pages < 1:
        print("--max-pages must be at least 1", file=sys.stderr)
        return 2
    if not domains:
        print("Pass at least one --domain or provide --domains-file", file=sys.stderr)
        return 2
    if not 0 <= args.threshold <= 1:
        print("--threshold must be between 0 and 1", file=sys.stderr)
        return 2
    if args.max_results < 1:
        print("--max-results must be at least 1", file=sys.stderr)
        return 2
    if args.max_workers < 1:
        print("--max-workers must be at least 1", file=sys.stderr)
        return 2
    if args.min_rating < 1 or args.max_rating_filter > 5 or args.min_rating > args.max_rating_filter:
        print("Rating filter must stay within 1..5 and min cannot exceed max", file=sys.stderr)
        return 2

    try:
        date_from = parse_user_date(args.date_from) if args.date_from else None
        date_to = parse_user_date(args.date_to) if args.date_to else None
    except ValueError:
        print("Date filters must use YYYY-MM-DD format", file=sys.stderr)
        return 2
    if date_from and date_to and date_from > date_to:
        print("--date-from cannot be later than --date-to", file=sys.stderr)
        return 2

    response = search_reviews_detailed(
        domains=domains,
        first_name=args.first_name,
        last_name=args.last_name,
        language=args.language,
        max_pages=args.max_pages,
        threshold=args.threshold,
        max_results=args.max_results,
        pause_seconds=args.pause_seconds,
        timeout=args.timeout,
        date_from=date_from,
        date_to=date_to,
        max_workers=args.max_workers,
        min_rating=args.min_rating,
        max_rating_filter=args.max_rating_filter,
        trustpilot_date_filter=args.trustpilot_date_filter,
    )
    results = response.matches

    if args.csv_path:
        write_csv_results(Path(args.csv_path), results)

    if args.json:
        print(
            json.dumps(
                {
                    "results": [
                        {
                            "score": result.score,
                            "confidence": result.confidence,
                            "reasons": result.reasons,
                            "review": {
                                "domain": result.review.domain,
                                "review_id": result.review.review_id,
                                "reviewer_name": result.review.reviewer_name,
                                "review_title": result.review.review_title,
                                "review_text": result.review.review_text,
                                "rating": result.review.rating,
                                "published_date": result.review.published_date,
                                "review_url": result.review.review_url,
                                "page": result.review.page,
                                "language": result.review.language,
                            },
                        }
                        for result in results
                    ],
                    "domain_results": [
                        {
                            "domain": item.domain,
                            "scanned_pages": item.scanned_pages,
                            "total_reviews_seen": item.total_reviews_seen,
                            "stopped_early_by_date": item.stopped_early_by_date,
                            "error": item.error,
                            "match_count": len(item.matches),
                        }
                        for item in response.domain_results
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print_text_results(results)
        failed_domains = [item for item in response.domain_results if item.error]
        if failed_domains:
            print("\nWarnings:")
            for item in failed_domains:
                print(f" - {item.domain}: {item.error}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
