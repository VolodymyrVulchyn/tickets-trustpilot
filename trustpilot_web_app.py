#!/usr/bin/env python3
"""Local web UI for Trustpilot name search."""

from __future__ import annotations

import argparse
import json
import mimetypes
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Dict, List, Optional, Sequence
from urllib.parse import urlparse

from trustpilot_name_search import (
    MatchResult,
    auto_threshold,
    load_domains_from_file,
    parse_user_date,
    search_reviews_detailed,
)


def serialize_result(result: MatchResult) -> Dict[str, object]:
    review = result.review
    return {
        "score": result.score,
        "confidence": result.confidence,
        "reasons": result.reasons,
        "review": {
            "domain": review.domain,
            "review_id": review.review_id,
            "reviewer_name": review.reviewer_name,
            "review_title": review.review_title,
            "review_text": review.review_text,
            "rating": review.rating,
            "published_date": review.published_date,
            "review_url": review.review_url,
            "page": review.page,
            "language": review.language,
        },
    }


def load_default_domains(domains_file: Path) -> List[str]:
    return load_domains_from_file(domains_file)


def build_index_html(default_state: Dict[str, object]) -> str:
    domains_json = json.dumps(default_state["domains"], ensure_ascii=False)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Trustpilot Name Finder</title>
  <style>
    :root {{
      --bg: #f7f0ff;
      --bg-2: #eadbff;
      --ink: #241237;
      --muted: #6b5a83;
      --panel: rgba(255,255,255,0.8);
      --line: rgba(36,18,55,0.10);
      --accent: #6a12d9;
      --accent-2: #8a39ff;
      --shadow: 0 24px 80px rgba(70, 36, 120, 0.14);
      --radius: 26px;
      --radius-sm: 18px;
      --font-display: "Avenir Next", "Segoe UI", sans-serif;
      --font-body: "Avenir Next", "Segoe UI", sans-serif;
    }}

    * {{ box-sizing: border-box; }}

    body {{
      margin: 0;
      min-height: 100vh;
      color: var(--ink);
      font-family: var(--font-body);
      background:
        radial-gradient(circle at top left, rgba(138,57,255,0.18), transparent 30%),
        radial-gradient(circle at 85% 10%, rgba(106,18,217,0.16), transparent 26%),
        linear-gradient(135deg, var(--bg), #fcf9ff 44%, var(--bg-2));
    }}

    .shell {{
      max-width: 1260px;
      margin: 0 auto;
      padding: 32px 20px 56px;
    }}

    .hero {{
      display: grid;
      grid-template-columns: 1.25fr 0.95fr;
      gap: 24px;
      align-items: stretch;
    }}

    .hero-card,
    .search-card,
    .result-card,
    .empty-state {{
      backdrop-filter: blur(18px);
      background: var(--panel);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
    }}

    .hero-card {{
      border-radius: calc(var(--radius) + 8px);
      padding: 34px;
      position: relative;
      overflow: hidden;
    }}

    .hero-card::after {{
      content: "";
      position: absolute;
      inset: auto -40px -60px auto;
      width: 240px;
      height: 240px;
      border-radius: 999px;
      background: radial-gradient(circle, rgba(138,57,255,0.22), transparent 68%);
    }}

    .eyebrow {{
      display: inline-flex;
      gap: 10px;
      align-items: center;
      padding: 10px 14px;
      border-radius: 999px;
      background: rgba(106,18,217,0.08);
      color: var(--accent);
      font-size: 13px;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }}

    .brand-lockup {{
      margin-bottom: 26px;
    }}

    .brand-logo {{
      display: block;
      width: min(100%, 540px);
      height: auto;
    }}

    h1 {{
      margin: 18px 0 12px;
      font-family: var(--font-display);
      font-size: clamp(42px, 6vw, 76px);
      line-height: 0.95;
      font-weight: 700;
      letter-spacing: -0.04em;
    }}

    .lead {{
      max-width: 720px;
      color: var(--muted);
      font-size: 18px;
      line-height: 1.65;
    }}

    .stats {{
      display: flex;
      gap: 14px;
      flex-wrap: wrap;
      margin-top: 28px;
    }}

    .stat {{
      min-width: 150px;
      padding: 16px 18px;
      border-radius: 18px;
      border: 1px solid rgba(29,42,36,0.08);
      background: rgba(255,255,255,0.68);
    }}

    .stat strong {{
      display: block;
      font-size: 28px;
      font-family: var(--font-display);
      margin-bottom: 4px;
    }}

    .search-card {{
      border-radius: calc(var(--radius) + 8px);
      padding: 28px;
      display: flex;
      flex-direction: column;
      gap: 18px;
    }}

    .search-title {{
      font-family: var(--font-display);
      font-size: 30px;
      margin: 0;
    }}

    .search-grid {{
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 14px;
    }}

    .field {{
      display: flex;
      flex-direction: column;
      gap: 8px;
    }}

    .field.full {{
      grid-column: 1 / -1;
    }}

    label {{
      font-size: 13px;
      color: var(--muted);
      text-transform: uppercase;
      letter-spacing: 0.08em;
    }}

    input,
    select {{
      width: 100%;
      border: 1px solid rgba(29,42,36,0.12);
      border-radius: 16px;
      background: rgba(255,255,255,0.92);
      color: var(--ink);
      padding: 16px 18px;
      font-size: 16px;
      outline: none;
      transition: border-color .2s ease, transform .2s ease, box-shadow .2s ease;
    }}

    input:focus,
    select:focus {{
      border-color: rgba(18,106,67,0.55);
      transform: translateY(-1px);
      box-shadow: 0 0 0 5px rgba(18,106,67,0.1);
    }}

    .actions {{
      display: flex;
      gap: 12px;
      align-items: center;
      flex-wrap: wrap;
      margin-top: 6px;
    }}

    button {{
      border: 0;
      border-radius: 999px;
      background: linear-gradient(135deg, var(--accent), #1e8b5d);
      color: white;
      padding: 15px 24px;
      font-size: 15px;
      font-weight: 700;
      letter-spacing: 0.01em;
      cursor: pointer;
      box-shadow: 0 18px 34px rgba(18,106,67,0.22);
      transition: transform .18s ease, box-shadow .18s ease, opacity .18s ease;
    }}

    button:hover {{ transform: translateY(-1px); }}
    button:disabled {{
      opacity: 0.6;
      cursor: progress;
      transform: none;
      box-shadow: none;
    }}

    .ghost {{
      color: var(--muted);
      font-size: 14px;
    }}

    .toolbar {{
      display: flex;
      justify-content: space-between;
      gap: 16px;
      align-items: center;
      margin: 30px 0 16px;
      flex-wrap: wrap;
    }}

    .toolbar h2 {{
      margin: 0;
      font-size: 28px;
      font-family: var(--font-display);
    }}

    .status {{
      display: inline-flex;
      align-items: center;
      gap: 10px;
      padding: 10px 14px;
      border-radius: 999px;
      font-size: 14px;
      color: var(--muted);
      background: rgba(255,255,255,0.66);
      border: 1px solid var(--line);
    }}

    .status[data-busy="true"]::before {{
      content: "";
      width: 10px;
      height: 10px;
      border-radius: 999px;
      background: var(--accent-2);
      box-shadow: 0 0 0 0 rgba(201,109,67,0.55);
      animation: pulse 1.2s infinite;
    }}

    .results {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
      gap: 18px;
    }}

    .result-card {{
      border-radius: 24px;
      padding: 20px;
      display: flex;
      flex-direction: column;
      gap: 14px;
      min-height: 260px;
      transform: translateY(10px);
      opacity: 0;
      animation: rise .45s ease forwards;
    }}

    .result-top {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: flex-start;
    }}

    .badge {{
      display: inline-flex;
      align-items: center;
      padding: 8px 12px;
      border-radius: 999px;
      font-size: 12px;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
    }}

    .badge.high {{ background: rgba(18,106,67,0.1); color: var(--accent); }}
    .badge.medium {{ background: rgba(201,109,67,0.12); color: #97512f; }}
    .badge.low {{ background: rgba(36,51,45,0.08); color: #394842; }}

    .score {{
      font-family: var(--font-display);
      font-size: 36px;
      line-height: 1;
    }}

    .meta {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}

    .pill {{
      font-size: 12px;
      padding: 8px 10px;
      border-radius: 999px;
      background: rgba(29,42,36,0.06);
      color: var(--muted);
    }}

    .name {{
      font-size: 22px;
      font-weight: 700;
      margin: 0;
    }}

    .domain {{
      color: var(--muted);
      font-size: 14px;
    }}

    .title {{
      margin: 0;
      font-size: 18px;
    }}

    .excerpt {{
      margin: 0;
      color: var(--muted);
      line-height: 1.6;
      flex: 1;
    }}

    .links {{
      display: flex;
      justify-content: space-between;
      gap: 12px;
      align-items: center;
      flex-wrap: wrap;
    }}

    .links a {{
      color: var(--accent);
      font-weight: 700;
      text-decoration: none;
    }}

    .empty-state {{
      border-radius: 28px;
      padding: 34px;
      text-align: center;
      color: var(--muted);
    }}

    .empty-state strong {{
      display: block;
      color: var(--ink);
      font-size: 22px;
      margin-bottom: 8px;
      font-family: var(--font-display);
    }}

    .error {{
      border-color: rgba(164, 59, 38, 0.2);
      background: rgba(255, 244, 239, 0.88);
      color: #8a3b25;
    }}

    .summary-stack {{
      display: grid;
      gap: 14px;
      margin-bottom: 16px;
    }}

    .summary-card {{
      border-radius: 22px;
      padding: 18px 20px;
      background: rgba(255,255,255,0.72);
      border: 1px solid var(--line);
      box-shadow: var(--shadow);
    }}

    .summary-card strong {{
      display: block;
      margin-bottom: 6px;
      font-size: 18px;
      font-family: var(--font-display);
    }}

    .warning-list {{
      margin: 0;
      padding-left: 18px;
      color: var(--muted);
      line-height: 1.6;
    }}

    .topbar {{
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 18px;
      flex-wrap: wrap;
    }}

    .lang-switch {{
      width: auto;
      min-width: 160px;
      background: rgba(255,255,255,0.86);
      border-radius: 999px;
      padding: 12px 16px;
    }}

    .domain-panel {{
      border: 1px solid rgba(29,42,36,0.1);
      border-radius: 18px;
      background: rgba(255,255,255,0.84);
      padding: 14px;
      display: grid;
      gap: 12px;
    }}

    .domain-toolbar {{
      display: flex;
      gap: 10px;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
    }}

    .domain-actions {{
      display: flex;
      gap: 8px;
      flex-wrap: wrap;
    }}

    .chip-btn {{
      border: 1px solid rgba(18,106,67,0.16);
      background: rgba(18,106,67,0.08);
      color: var(--accent);
      border-radius: 999px;
      padding: 10px 14px;
      font-size: 13px;
      font-weight: 700;
      cursor: pointer;
      box-shadow: none;
    }}

    .chip-btn:hover {{
      transform: none;
      background: rgba(18,106,67,0.14);
    }}

    .domain-summary {{
      font-size: 14px;
      color: var(--muted);
      font-weight: 600;
    }}

    .domain-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 10px;
      max-height: 320px;
      overflow: auto;
      padding-right: 4px;
    }}

    .domain-option {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      border: 1px solid rgba(29,42,36,0.08);
      background: rgba(246,239,229,0.72);
      border-radius: 16px;
      padding: 12px 14px;
    }}

    .domain-check {{
      display: flex;
      align-items: center;
      gap: 10px;
      min-width: 0;
      flex: 1;
      font-size: 14px;
      font-weight: 600;
      color: var(--ink);
    }}

    .domain-check input {{
      width: 18px;
      height: 18px;
      margin: 0;
      padding: 0;
      transform: none;
      box-shadow: none;
    }}

    .domain-check span {{
      overflow-wrap: anywhere;
      white-space: normal;
    }}

    .only-btn {{
      border: 0;
      background: transparent;
      color: var(--accent);
      font-weight: 700;
      font-size: 12px;
      padding: 0;
      cursor: pointer;
    }}

    @keyframes pulse {{
      0% {{ box-shadow: 0 0 0 0 rgba(201,109,67,0.45); }}
      70% {{ box-shadow: 0 0 0 12px rgba(201,109,67,0); }}
      100% {{ box-shadow: 0 0 0 0 rgba(201,109,67,0); }}
    }}

    @keyframes rise {{
      from {{ opacity: 0; transform: translateY(10px); }}
      to {{ opacity: 1; transform: translateY(0); }}
    }}

    @media (max-width: 980px) {{
      .hero {{
        grid-template-columns: 1fr;
      }}
    }}

    @media (max-width: 640px) {{
      .shell {{
        padding: 18px 14px 42px;
      }}

      .hero-card,
      .search-card,
      .empty-state {{
        padding: 22px;
      }}

      .search-grid {{
        grid-template-columns: 1fr;
      }}

      h1 {{
        font-size: 44px;
      }}
    }}
  </style>
</head>
<body>
  <div class="shell">
    <div class="topbar">
      <div class="eyebrow" data-i18n="eyebrow">Trustpilot Investigator</div>
      <select id="uiLanguage" class="lang-switch">
        <option value="en">English UI</option>
        <option value="uk">Українська UI</option>
      </select>
    </div>
    <section class="hero">
      <article class="hero-card">
        <div class="brand-lockup">
          <img id="brandLogo" class="brand-logo" src="/assets/logos/logo-en.png" alt="tickets Travel Awaits" />
        </div>
        <h1 data-i18n="headline">Search names across every selected Trustpilot domain.</h1>
        <p class="lead" data-i18n="lead">
          Enter a first name and surname, run the scan, and review ranked matches with direct links to the original Trustpilot comments.
        </p>
        <div class="stats">
          <div class="stat">
            <strong id="domainCount">{default_state["domain_count"]}</strong>
            <span data-i18n="domains_count">monitored domains</span>
          </div>
          <div class="stat">
            <strong id="defaultPages">{default_state["max_pages"]}</strong>
            <span data-i18n="pages_per_domain">pages per domain</span>
          </div>
          <div class="stat">
            <strong id="defaultThreshold">{default_state["threshold"]}</strong>
            <span data-i18n="match_threshold">match threshold</span>
          </div>
        </div>
      </article>

      <aside class="search-card">
        <h2 class="search-title" data-i18n="search_title">Run a live search</h2>
        <form id="searchForm">
          <div class="search-grid">
            <div class="field">
              <label for="firstName" data-i18n="first_name">First name</label>
              <input id="firstName" name="firstName" placeholder="Name" required />
            </div>
            <div class="field">
              <label for="lastName" data-i18n="last_name">Last name</label>
              <input id="lastName" name="lastName" placeholder="Surname" />
            </div>
            <div class="field">
              <label for="maxPages" data-i18n="pages_per_domain">Pages per domain</label>
              <input id="maxPages" name="maxPages" type="number" min="1" max="200" value="{default_state["max_pages"]}" />
            </div>
            <div class="field">
              <label for="threshold" data-i18n="threshold">Threshold</label>
              <input id="threshold" name="threshold" type="text" inputmode="decimal" value="{default_state["threshold"]}" />
            </div>
            <div class="field">
              <label for="autoThreshold" data-i18n="auto_threshold">Threshold mode</label>
              <select id="autoThreshold" name="autoThreshold">
                <option value="auto">Auto</option>
                <option value="manual">Manual</option>
              </select>
            </div>
            <div class="field">
              <label for="datePreset" data-i18n="date_preset">Date preset</label>
              <select id="datePreset" name="datePreset">
                <option value="any">All time</option>
                <option value="last30days">Last 30 days</option>
                <option value="last3months">Last 3 months</option>
                <option value="current-month">Current month</option>
                <option value="previous-month">Previous month</option>
                <option value="custom">Custom range</option>
              </select>
            </div>
            <div class="field">
              <label for="maxResults" data-i18n="max_results">Max results</label>
              <input id="maxResults" name="maxResults" type="number" min="1" max="5000" value="{default_state["max_results"]}" />
            </div>
            <div class="field">
              <label for="dateFrom" data-i18n="date_from">Date from</label>
              <input id="dateFrom" name="dateFrom" type="date" />
            </div>
            <div class="field">
              <label for="dateTo" data-i18n="date_to">Date to</label>
              <input id="dateTo" name="dateTo" type="date" />
            </div>
            <div class="field">
              <label for="language" data-i18n="review_language">Language</label>
              <select id="language" name="language">
                <option value="all">All languages</option>
                <option value="en">English only</option>
              </select>
            </div>
            <div class="field">
              <label for="ratingFilter" data-i18n="star_rating">Star rating</label>
              <select id="ratingFilter" name="ratingFilter">
                <option value="4-5">4-5 stars only</option>
                <option value="5-5">5 stars only</option>
                <option value="1-5">All stars</option>
              </select>
            </div>
            <div class="field full">
              <label data-i18n="domains">Domains</label>
              <div class="domain-panel">
                <div class="domain-toolbar">
                  <div class="domain-summary" id="domainSummary">{default_state["domain_count"]} domains selected</div>
                  <div class="domain-actions">
                    <button type="button" class="chip-btn" id="selectAllDomains" data-i18n="select_all">Select all</button>
                    <button type="button" class="chip-btn" id="clearDomains" data-i18n="clear_all">Clear</button>
                  </div>
                </div>
                <div class="domain-grid" id="domainGrid"></div>
              </div>
            </div>
          </div>
          <div class="actions">
            <button id="submitButton" type="submit" data-i18n="start_search">Start search</button>
            <span class="ghost" data-i18n="threshold_help">Lower threshold means wider search and more possible matches.</span>
          </div>
        </form>
      </aside>
    </section>

    <section class="toolbar">
      <h2 data-i18n="results">Results</h2>
      <div class="status" id="statusPill" data-busy="false">Ready to search</div>
    </section>

    <section id="resultsRoot">
      <div class="empty-state">
        <strong data-i18n="nothing_searched">Nothing searched yet.</strong>
        <span data-i18n="start_hint">Start with a first name and optional surname, then the live results will appear here.</span>
      </div>
    </section>
  </div>

  <script>
    const APP_DOMAINS = {domains_json};
    const form = document.getElementById("searchForm");
    const statusPill = document.getElementById("statusPill");
    const submitButton = document.getElementById("submitButton");
    const resultsRoot = document.getElementById("resultsRoot");
    const datePreset = document.getElementById("datePreset");
    const dateFromInput = document.getElementById("dateFrom");
    const dateToInput = document.getElementById("dateTo");
    const uiLanguage = document.getElementById("uiLanguage");
    const brandLogo = document.getElementById("brandLogo");
    const domainGrid = document.getElementById("domainGrid");
    const domainSummary = document.getElementById("domainSummary");
    const autoThresholdSelect = document.getElementById("autoThreshold");
    const thresholdInput = document.getElementById("threshold");
    const selectedDomains = new Set(APP_DOMAINS);

    const I18N = {{
      en: {{
        eyebrow: "Trustpilot Investigator",
        headline: "Search names across every selected Trustpilot domain.",
        lead: "Enter a first name and surname, run the scan, and review ranked matches with direct links to the original Trustpilot comments.",
        domains_count: "monitored domains",
        pages_per_domain: "pages per domain",
        match_threshold: "match threshold",
        search_title: "Run a live search",
        first_name: "First name",
        last_name: "Last name",
        threshold: "Threshold",
        auto_threshold: "Threshold mode",
        date_preset: "Date preset",
        max_results: "Max results",
        date_from: "Date from",
        date_to: "Date to",
        review_language: "Review language",
        star_rating: "Star rating",
        domains: "Domains",
        select_all: "Select all",
        clear_all: "Clear",
        start_search: "Start search",
        threshold_help: "Lower threshold means wider search and more possible matches.",
        results: "Results",
        nothing_searched: "Nothing searched yet.",
        start_hint: "Start with a first name and optional surname, then the live results will appear here.",
        ready: "Ready to search",
        domains_selected: "domains selected",
        only_this: "Only this",
        all_time: "All time",
        last_30_days: "Last 30 days",
        last_3_months: "Last 3 months",
        current_month: "Current month",
        previous_month: "Previous month",
        custom_range: "Custom range",
        all_languages: "All languages",
        english_only: "English only",
        stars_45: "4-5 stars only",
        stars_5: "5 stars only",
        stars_all: "All stars",
        brand_logo: "/assets/logos/logo-en.png",
        brand_alt: "tickets Travel Awaits",
        auto_mode: "Auto",
        manual_mode: "Manual"
      }},
      uk: {{
        eyebrow: "Пошук Trustpilot",
        headline: "Шукайте імена по вибраних доменах Trustpilot.",
        lead: "Введіть ім'я та прізвище, запустіть пошук і перегляньте знайдені відгуки з прямими посиланнями.",
        domains_count: "доменів під моніторингом",
        pages_per_domain: "сторінок на домен",
        match_threshold: "поріг збігу",
        search_title: "Запустити пошук",
        first_name: "Ім'я",
        last_name: "Прізвище",
        threshold: "Поріг",
        auto_threshold: "Режим порогу",
        date_preset: "Період",
        max_results: "Макс. результатів",
        date_from: "Дата від",
        date_to: "Дата до",
        review_language: "Мова відгуків",
        star_rating: "Рейтинг",
        domains: "Домени",
        select_all: "Вибрати всі",
        clear_all: "Очистити",
        start_search: "Почати пошук",
        threshold_help: "Нижчий поріг дає ширший пошук і більше можливих збігів.",
        results: "Результати",
        nothing_searched: "Пошук ще не запускався.",
        start_hint: "Введіть ім'я та прізвище, і результати з'являться тут.",
        ready: "Готово до пошуку",
        domains_selected: "доменів вибрано",
        only_this: "Тільки цей",
        all_time: "Увесь час",
        last_30_days: "Останні 30 днів",
        last_3_months: "Останні 3 місяці",
        current_month: "Поточний місяць",
        previous_month: "Попередній місяць",
        custom_range: "Свій діапазон",
        all_languages: "Усі мови",
        english_only: "Лише англійська",
        stars_45: "Лише 4-5 зірок",
        stars_5: "Лише 5 зірок",
        stars_all: "Усі зірки",
        brand_logo: "/assets/logos/logo-uk.png",
        brand_alt: "tickets Подорож буде",
        auto_mode: "Авто",
        manual_mode: "Вручну"
      }}
    }};

    function escapeHtml(value) {{
      return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
    }}

    function trimText(value, limit = 220) {{
      const text = String(value ?? "").replace(/\\s+/g, " ").trim();
      if (text.length <= limit) return text;
      return text.slice(0, limit - 3) + "...";
    }}

    function parseLocaleNumber(value) {{
      return Number(String(value ?? "").trim().replace(",", "."));
    }}

    function parseRatingFilter(value) {{
      const [min, max] = String(value || "4-5").split("-").map(Number);
      return {{ min_rating: min, max_rating: max }};
    }}

    function t(key) {{
      const lang = uiLanguage.value in I18N ? uiLanguage.value : "en";
      return I18N[lang][key] || I18N.en[key] || key;
    }}

    function updateStaticText() {{
      document.querySelectorAll("[data-i18n]").forEach(node => {{
        node.textContent = t(node.dataset.i18n);
      }});
      statusPill.textContent = t("ready");
      const datePresetSelect = document.getElementById("datePreset");
      datePresetSelect.options[0].textContent = t("all_time");
      datePresetSelect.options[1].textContent = t("last_30_days");
      datePresetSelect.options[2].textContent = t("last_3_months");
      datePresetSelect.options[3].textContent = t("current_month");
      datePresetSelect.options[4].textContent = t("previous_month");
      datePresetSelect.options[5].textContent = t("custom_range");
      const reviewLanguageSelect = document.getElementById("language");
      reviewLanguageSelect.options[0].textContent = t("all_languages");
      reviewLanguageSelect.options[1].textContent = t("english_only");
      const ratingFilterSelect = document.getElementById("ratingFilter");
      ratingFilterSelect.options[0].textContent = t("stars_45");
      ratingFilterSelect.options[1].textContent = t("stars_5");
      ratingFilterSelect.options[2].textContent = t("stars_all");
      autoThresholdSelect.options[0].textContent = t("auto_mode");
      autoThresholdSelect.options[1].textContent = t("manual_mode");
      brandLogo.src = t("brand_logo");
      brandLogo.alt = t("brand_alt");
      renderDomains();
    }}

    function syncThresholdMode() {{
      const isAuto = autoThresholdSelect.value === "auto";
      thresholdInput.disabled = isAuto;
      thresholdInput.style.opacity = isAuto ? "0.55" : "1";
    }}

    function updateDomainSummary() {{
      domainSummary.textContent = `${{selectedDomains.size}} ${{t("domains_selected")}}`;
    }}

    function renderDomains() {{
      domainGrid.innerHTML = APP_DOMAINS.map(domain => `
        <div class="domain-option">
          <label class="domain-check">
            <input type="checkbox" value="${{escapeHtml(domain)}}" ${{selectedDomains.has(domain) ? "checked" : ""}} />
            <span>${{escapeHtml(domain)}}</span>
          </label>
          <button type="button" class="only-btn" data-domain="${{escapeHtml(domain)}}">${{escapeHtml(t("only_this"))}}</button>
        </div>
      `).join("");

      domainGrid.querySelectorAll('input[type="checkbox"]').forEach(input => {{
        input.addEventListener("change", event => {{
          const domain = event.target.value;
          if (event.target.checked) {{
            selectedDomains.add(domain);
          }} else {{
            selectedDomains.delete(domain);
          }}
          updateDomainSummary();
        }});
      }});

      domainGrid.querySelectorAll(".only-btn").forEach(button => {{
        button.addEventListener("click", () => {{
          selectedDomains.clear();
          selectedDomains.add(button.dataset.domain);
          renderDomains();
        }});
      }});

      updateDomainSummary();
    }}

    function formatDate(date) {{
      return date.toISOString().slice(0, 10);
    }}

    function applyDatePreset() {{
      const preset = datePreset.value;
      if (preset === "any") {{
        dateFromInput.value = "";
        dateToInput.value = "";
        return;
      }}

      const now = new Date();
      if (preset === "last30days") {{
        const start = new Date(now);
        start.setDate(now.getDate() - 30);
        dateFromInput.value = formatDate(start);
        dateToInput.value = formatDate(now);
        return;
      }}

      if (preset === "last3months") {{
        const start = new Date(now);
        start.setMonth(now.getMonth() - 3);
        dateFromInput.value = formatDate(start);
        dateToInput.value = formatDate(now);
        return;
      }}

      if (preset === "current-month") {{
        const start = new Date(now.getFullYear(), now.getMonth(), 1);
        const end = new Date(now.getFullYear(), now.getMonth() + 1, 0);
        dateFromInput.value = formatDate(start);
        dateToInput.value = formatDate(end);
        return;
      }}

      if (preset === "previous-month") {{
        const start = new Date(now.getFullYear(), now.getMonth() - 1, 1);
        const end = new Date(now.getFullYear(), now.getMonth(), 0);
        dateFromInput.value = formatDate(start);
        dateToInput.value = formatDate(end);
      }}
    }}

    function setBusy(isBusy, label) {{
      statusPill.dataset.busy = isBusy ? "true" : "false";
      statusPill.textContent = label;
      submitButton.disabled = isBusy;
    }}

    function renderEmpty(title, body, className = "") {{
      resultsRoot.innerHTML = `
        <div class="empty-state ${{className}}">
          <strong>${{escapeHtml(title)}}</strong>
          ${{escapeHtml(body)}}
        </div>
      `;
    }}

    function renderResults(payload) {{
      const {{ results, search, domain_results }} = payload;
      const failedDomains = (domain_results || []).filter(item => item.error);
      const summary = `
        <div class="summary-stack">
          <div class="summary-card">
            <strong>Scan summary</strong>
            Reviewed ${{payload.domain_count}} domains. Returned ${{results.length}} matches. Date filter:
            ${{escapeHtml(search.date_from || "any")}} to ${{escapeHtml(search.date_to || "any")}}.
            ${{failedDomains.length ? `${{failedDomains.length}} domains were unavailable during this scan.` : ""}}
          </div>
        </div>
      `;

      if (!results.length) {{
        resultsRoot.innerHTML = summary + `
          <div class="empty-state">
            <strong>No matches found.</strong>
            No candidate reviewers matched ${{escapeHtml(search.first_name)}} ${{escapeHtml(search.last_name || "")}} in the selected date range.
          </div>
        `;
        return;
      }}

      const cards = results.map((item, index) => {{
        const review = item.review;
        const reasons = item.reasons.map(reason => `<span class="pill">${{escapeHtml(reason)}}</span>`).join("");
        return `
          <article class="result-card" style="animation-delay:${{index * 40}}ms">
            <div class="result-top">
              <div>
                <div class="badge ${{escapeHtml(item.confidence)}}">${{escapeHtml(item.confidence)}} confidence</div>
                <h3 class="name">${{escapeHtml(review.reviewer_name || "Unknown reviewer")}}</h3>
                <div class="domain">${{escapeHtml(review.domain)}} · page ${{escapeHtml(review.page)}} · rating ${{escapeHtml(review.rating)}}</div>
              </div>
              <div class="score">${{escapeHtml(Number(item.score).toFixed(2))}}</div>
            </div>
            <div class="meta">
              <span class="pill">${{escapeHtml(review.language || "n/a")}}</span>
              <span class="pill">${{escapeHtml(review.published_date || "unknown date")}}</span>
              ${{reasons}}
            </div>
            <p class="title">${{escapeHtml(review.review_title || "Untitled review")}}</p>
            <p class="excerpt">${{escapeHtml(trimText(review.review_text))}}</p>
            <div class="links">
              <span class="ghost">Review ID: ${{escapeHtml(review.review_id)}}</span>
              <a href="${{escapeHtml(review.review_url)}}" target="_blank" rel="noreferrer">Open review</a>
            </div>
          </article>
        `;
      }}).join("");

      resultsRoot.innerHTML = summary + `<div class="results">${{cards}}</div>`;
    }}

    async function runSearch(event) {{
      event.preventDefault();
      const threshold = parseLocaleNumber(document.getElementById("threshold").value);
      const ratingFilter = parseRatingFilter(document.getElementById("ratingFilter").value);
      const payload = {{
        first_name: document.getElementById("firstName").value.trim(),
        last_name: document.getElementById("lastName").value.trim(),
        language: document.getElementById("language").value,
        max_pages: Number(document.getElementById("maxPages").value),
        threshold,
        max_results: Number(document.getElementById("maxResults").value),
        date_from: dateFromInput.value || null,
        date_to: dateToInput.value || null,
        min_rating: ratingFilter.min_rating,
        max_rating: ratingFilter.max_rating,
        domains: Array.from(selectedDomains),
        auto_threshold: autoThresholdSelect.value === "auto",
        trustpilot_date_filter: ["last30days", "last3months"].includes(datePreset.value) ? datePreset.value : null
      }};

      if (!payload.first_name) {{
        renderEmpty("First name is required.", "Please enter at least a first name.", "error");
        return;
      }}
      if (!payload.domains.length) {{
        renderEmpty("No domains selected.", "Choose at least one domain before starting the search.", "error");
        return;
      }}
      if (!payload.auto_threshold && (!Number.isFinite(payload.threshold) || payload.threshold < 0 || payload.threshold > 1)) {{
        renderEmpty("Threshold is invalid.", "Use a value between 0 and 1. You can type 0.5 or 0,5.", "error");
        return;
      }}
      if (payload.date_from && payload.date_to && payload.date_from > payload.date_to) {{
        renderEmpty("Date range is invalid.", "Date from cannot be later than date to.", "error");
        return;
      }}

      setBusy(true, "Scanning Trustpilot domains...");
      renderEmpty("Search in progress", "The scanner is checking domains in parallel and stops early when reviews are older than your selected range.");

      try {{
        const response = await fetch("/api/search", {{
          method: "POST",
          headers: {{ "Content-Type": "application/json" }},
          body: JSON.stringify(payload)
        }});

        const data = await response.json();
        if (!response.ok) {{
          throw new Error(data.error || "Search failed");
        }}

        setBusy(false, `Found ${{data.results.length}} matches across ${{data.domain_count}} domains`);
        renderResults(data);
      }} catch (error) {{
        setBusy(false, "Search failed");
        renderEmpty("Search error", error.message || "Unexpected error", "error");
      }}
    }}

    datePreset.addEventListener("change", applyDatePreset);
    uiLanguage.addEventListener("change", updateStaticText);
    autoThresholdSelect.addEventListener("change", syncThresholdMode);
    document.getElementById("selectAllDomains").addEventListener("click", () => {{
      APP_DOMAINS.forEach(domain => selectedDomains.add(domain));
      renderDomains();
    }});
    document.getElementById("clearDomains").addEventListener("click", () => {{
      selectedDomains.clear();
      renderDomains();
    }});
    dateFromInput.addEventListener("input", () => {{
      if (datePreset.value !== "custom") datePreset.value = "custom";
    }});
    dateToInput.addEventListener("input", () => {{
      if (datePreset.value !== "custom") datePreset.value = "custom";
    }});

    renderDomains();
    applyDatePreset();
    updateStaticText();
    syncThresholdMode();
    form.addEventListener("submit", runSearch);
  </script>
</body>
</html>
"""


class TrustpilotWebHandler(BaseHTTPRequestHandler):
    server_version = "TrustpilotNameFinder/1.0"

    def _json_response(self, payload: Dict[str, object], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _html_response(self, html: str, status: int = 200) -> None:
        body = html.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _file_response(self, path: Path) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._json_response({"error": "Not found"}, status=404)
            return

        content_type, _ = mimetypes.guess_type(str(path))
        self.send_response(200)
        self.send_header("Content-Type", (content_type or "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path.startswith("/assets/"):
            asset_path = (Path.cwd() / path.lstrip("/")).resolve()
            assets_root = (Path.cwd() / "assets").resolve()
            try:
                asset_path.relative_to(assets_root)
            except ValueError:
                self._json_response({"error": "Not found"}, status=404)
                return
            self._file_response(asset_path)
            return
        if path != "/":
            self._json_response({"error": "Not found"}, status=404)
            return

        config = self.server.app_config  # type: ignore[attr-defined]
        html = build_index_html(
            {
                "domain_count": len(config["domains"]),
                "max_pages": config["max_pages"],
                "threshold": config["threshold"],
                "max_results": config["max_results"],
                "domains": config["domains"],
                "domains_preview": ", ".join(config["domains"][:4]) + (
                    f" ... +{len(config['domains']) - 4} more" if len(config["domains"]) > 4 else ""
                ),
            }
        )
        self._html_response(html)

    def do_POST(self) -> None:
        try:
            path = urlparse(self.path).path
            if path != "/api/search":
                self._json_response({"error": "Not found"}, status=404)
                return

            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except json.JSONDecodeError:
                self._json_response({"error": "Invalid JSON body"}, status=400)
                return

            first_name = str(payload.get("first_name", "")).strip()
            last_name = str(payload.get("last_name", "")).strip()
            language = str(payload.get("language", "all")).strip() or "all"
            date_from_raw = payload.get("date_from")
            date_to_raw = payload.get("date_to")
            selected_domains_raw = payload.get("domains")

            try:
                max_pages = int(payload.get("max_pages", self.server.app_config["max_pages"]))  # type: ignore[attr-defined]
                max_results = int(payload.get("max_results", self.server.app_config["max_results"]))  # type: ignore[attr-defined]
                threshold = float(str(payload.get("threshold", self.server.app_config["threshold"])).replace(",", "."))  # type: ignore[attr-defined]
                min_rating = int(payload.get("min_rating", self.server.app_config["min_rating"]))  # type: ignore[attr-defined]
                max_rating = int(payload.get("max_rating", self.server.app_config["max_rating"]))  # type: ignore[attr-defined]
            except (TypeError, ValueError):
                self._json_response({"error": "Invalid numeric search options"}, status=400)
                return
            auto_threshold_enabled = bool(payload.get("auto_threshold", True))

            try:
                date_from = parse_user_date(str(date_from_raw)) if date_from_raw else None
                date_to = parse_user_date(str(date_to_raw)) if date_to_raw else None
            except ValueError:
                self._json_response({"error": "Date filters must use YYYY-MM-DD"}, status=400)
                return

            if not first_name:
                self._json_response({"error": "First name is required"}, status=400)
                return
            if max_pages < 1 or max_results < 1 or (not auto_threshold_enabled and not 0 <= threshold <= 1):
                self._json_response({"error": "Search options are out of range"}, status=400)
                return
            if min_rating < 1 or max_rating > 5 or min_rating > max_rating:
                self._json_response({"error": "Star rating filter is invalid"}, status=400)
                return
            if date_from and date_to and date_from > date_to:
                self._json_response({"error": "Date from cannot be later than date to"}, status=400)
                return

            config = self.server.app_config  # type: ignore[attr-defined]
            if selected_domains_raw is None:
                selected_domains = list(config["domains"])
            elif isinstance(selected_domains_raw, list):
                allowed = set(config["domains"])
                selected_domains = [domain for domain in selected_domains_raw if isinstance(domain, str) and domain in allowed]
            else:
                self._json_response({"error": "Domains must be an array"}, status=400)
                return
            trustpilot_date_filter_raw = payload.get("trustpilot_date_filter")
            trustpilot_date_filter = None
            if trustpilot_date_filter_raw is not None:
                trustpilot_date_filter = str(trustpilot_date_filter_raw).strip() or None
            if trustpilot_date_filter not in {None, "last30days", "last3months"}:
                self._json_response({"error": "Unsupported native Trustpilot date filter"}, status=400)
                return
            if not selected_domains:
                self._json_response({"error": "Choose at least one domain"}, status=400)
                return

            response = search_reviews_detailed(
                domains=selected_domains,
                first_name=first_name,
                last_name=last_name,
                language=language,
                max_pages=max_pages,
                threshold=threshold,
                max_results=max_results,
                pause_seconds=config["pause_seconds"],
                timeout=config["timeout"],
                date_from=date_from,
                date_to=date_to,
                max_workers=config["max_workers"],
                min_rating=min_rating,
                max_rating_filter=max_rating,
                auto_threshold_enabled=auto_threshold_enabled,
                trustpilot_date_filter=trustpilot_date_filter,
            )
            effective_threshold = auto_threshold(first_name, last_name) if auto_threshold_enabled else threshold

            self._json_response(
                {
                    "results": [serialize_result(result) for result in response.matches],
                    "domain_count": len(selected_domains),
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
                    "search": {
                        "first_name": first_name,
                        "last_name": last_name,
                        "language": language,
                        "max_pages": max_pages,
                        "threshold": threshold,
                        "effective_threshold": effective_threshold,
                        "auto_threshold": auto_threshold_enabled,
                        "max_results": max_results,
                        "min_rating": min_rating,
                        "max_rating": max_rating,
                        "domains": selected_domains,
                        "date_from": date_from.isoformat() if date_from else None,
                        "date_to": date_to.isoformat() if date_to else None,
                        "trustpilot_date_filter": trustpilot_date_filter,
                    },
                }
            )
        except Exception as error:
            self._json_response({"error": f"Server error: {error}"}, status=500)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a local web UI for Trustpilot review search.")
    parser.add_argument("--domains-file", default="trustpilot_domains.txt", help="Path to the domains file")
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind the local web server")
    parser.add_argument("--port", type=int, default=8000, help="Port to bind the local web server")
    parser.add_argument("--max-pages", type=int, default=4, help="Default pages per domain")
    parser.add_argument("--threshold", type=float, default=0.35, help="Default match threshold")
    parser.add_argument("--max-results", type=int, default=500, help="Default max results in the UI")
    parser.add_argument("--max-workers", type=int, default=4, help="How many domains to scan in parallel")
    parser.add_argument("--pause-seconds", type=float, default=0.2, help="Delay between Trustpilot requests")
    parser.add_argument("--timeout", type=float, default=45.0, help="Network timeout per request")
    parser.add_argument("--no-browser", action="store_true", help="Do not open the browser automatically")
    return parser.parse_args(argv)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    domains = load_default_domains(Path(args.domains_file))
    if not domains:
        raise SystemExit("No domains found in the configured domains file.")

    server = ThreadingHTTPServer((args.host, args.port), TrustpilotWebHandler)
    server.app_config = {  # type: ignore[attr-defined]
        "domains": domains,
        "max_pages": args.max_pages,
        "threshold": args.threshold,
        "max_results": args.max_results,
        "max_workers": args.max_workers,
        "min_rating": 4,
        "max_rating": 5,
        "pause_seconds": args.pause_seconds,
        "timeout": args.timeout,
    }

    url = f"http://{args.host}:{args.port}/"
    print(f"Trustpilot web UI running at {url}")
    print("Press Ctrl+C to stop the server.")

    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
