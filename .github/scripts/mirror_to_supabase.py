#!/usr/bin/env python3
"""
mirror_to_supabase.py — copy published editions from this repo into Supabase.

This script runs INSIDE GitHub Actions (see .github/workflows/mirror-supabase.yml).
It is the GitHub twin of the mirror Muse's morning jobs used on day one:
same tables, same delete-then-insert logic, same question-to-article
matching. The one difference is where the secret key comes from:

  * Here: the SUPABASE_SECRET_KEY environment variable, which the
    workflow fills from the repo's GitHub Actions secrets.
  * There is NO other credential in this file, and the key is never
    printed. GitHub masks secret values in workflow logs automatically.

Modes:
  python3 mirror_to_supabase.py            -> mirror the two LATEST editions
                                              (news-latest.json + quiz,
                                               haberler-latest.json + test)
  python3 mirror_to_supabase.py backfill   -> mirror EVERY day found in
                                              archive/jp and archive/tr
                                              (repair / first-fill tool)

How an edition is mirrored (identical for both modes):
  1. DELETE the rows for that (date, lang) — re-runs never duplicate,
     and the day's questions vanish with their articles (ON DELETE
     CASCADE in the schema).
  2. POST the 5 articles, asking PostgREST to return the new row ids.
  3. POST the 10 questions, each linked to its article. A question
     finds its article by the article URL stored in the quiz JSON,
     falling back to the fixed order (Q1-2 -> article 1, Q3-4 -> 2...).

The Supabase key goes ONLY in the `apikey` header. Sending it as
"Authorization: Bearer ..." makes PostgREST parse it as a JWT and
answer 401 — the secret key is not a JWT. (Learned 2026-12-02.)
"""

import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # repo root (.github/scripts -> up 2)
PROJECT_HOST = "yqcipcnontqwlzpkvjlc.supabase.co"
BASE = f"https://{PROJECT_HOST}/rest/v1"

KEY = os.environ.get("SUPABASE_SECRET_KEY", "").strip()

LATEST_FILES = {
    "jp": ("news-latest.json", "quiz-latest.json"),
    "tr": ("haberler-latest.json", "test-latest.json"),
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuse redirects: an authenticated request must never be forwarded."""

    def redirect_request(self, *args):
        raise RuntimeError("redirect refused, verify the endpoint")


def supabase_request(method, path, body=None, prefer=None):
    """One REST call to Supabase. Returns the parsed JSON body, or None
    when PostgREST answers with an empty body (a normal 201 for inserts
    without return=representation — success, not broken JSON)."""
    data = json.dumps(body).encode("utf-8") if body is not None else None
    request = urllib.request.Request(BASE + path, data=data, method=method)
    request.add_header("apikey", KEY)
    request.add_header("Content-Type", "application/json")
    if prefer:
        request.add_header("Prefer", prefer)
    opener = urllib.request.build_opener(NoRedirect())
    with opener.open(request, timeout=30) as response:
        raw = response.read()
        return json.loads(raw.decode("utf-8")) if raw else None


def mirror_edition(date, lang, articles, questions):
    """Replace one edition in the database. Returns (articles, questions)
    counts inserted."""
    supabase_request("DELETE", f"/articles?date=eq.{date}&lang=eq.{lang}")

    article_rows = [
        {
            "date": date,
            "lang": lang,
            "position": i + 1,
            "cat": a["cat"],
            "time": a["time"],
            "title": a["title"],
            "summary": a["summary"],
            "url": a["url"],
            "source": a["source"],
            "img": a.get("img"),
        }
        for i, a in enumerate(articles)
    ]
    inserted = supabase_request(
        "POST", "/articles", body=article_rows, prefer="return=representation"
    )
    id_by_url = {row["url"]: row["id"] for row in inserted}
    ordered_ids = [row["id"] for row in sorted(inserted, key=lambda r: r["position"])]

    question_rows = []
    for i, q in enumerate(questions):
        article_id = id_by_url.get(q.get("url")) or ordered_ids[i // 2]
        question_rows.append(
            {
                "article_id": article_id,
                "position": i + 1,
                "question": q["question"],
                "options": q["options"],
                "correct_index": q["answer"],
                "explanation": q["explanation"],
            }
        )
    if question_rows:
        supabase_request("POST", "/questions", body=question_rows)

    return len(article_rows), len(question_rows)


def mirror_latest():
    total_a = total_q = 0
    for lang, (news_file, quiz_file) in LATEST_FILES.items():
        news = json.loads((ROOT / news_file).read_text(encoding="utf-8"))
        quiz = json.loads((ROOT / quiz_file).read_text(encoding="utf-8"))
        if quiz.get("date") != news["date"]:
            raise SystemExit(
                f"{lang}: news date {news['date']} != quiz date {quiz.get('date')}"
            )
        n_a, n_q = mirror_edition(
            news["date"], lang, news["articles"], quiz.get("questions", [])
        )
        print(f"mirrored {news['date']} {lang}: {n_a} articles, {n_q} questions")
        total_a += n_a
        total_q += n_q
    print(f"mirror done: {total_a} articles, {total_q} questions")


def mirror_backfill():
    total_a = total_q = 0
    skipped = []
    for lang in LATEST_FILES:
        for path in sorted((ROOT / "archive" / lang).glob("*.json")):
            packed = json.loads(path.read_text(encoding="utf-8"))
            date, news, quiz = packed["date"], packed["news"], packed["quiz"]
            if quiz.get("date") != date:
                skipped.append(f"{lang} {date}")
                continue
            n_a, n_q = mirror_edition(
                date, lang, news["articles"], quiz.get("questions", [])
            )
            print(f"backfilled {date} {lang}: {n_a} articles, {n_q} questions")
            total_a += n_a
            total_q += n_q
    print(f"backfill done: {total_a} articles, {total_q} questions")
    if skipped:
        print("SKIPPED (date mismatch):", ", ".join(skipped))
        sys.exit(1)


def main():
    if not KEY:
        raise SystemExit(
            "SUPABASE_SECRET_KEY is not set — add it under the repo's "
            "Settings -> Secrets and variables -> Actions."
        )
    mode = sys.argv[1] if len(sys.argv) > 1 else "latest"
    if mode == "latest":
        mirror_latest()
    elif mode == "backfill":
        mirror_backfill()
    else:
        raise SystemExit(f"unknown mode: {mode} (use 'latest' or 'backfill')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
