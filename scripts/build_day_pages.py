#!/usr/bin/env python3
"""
build_day_pages.py — NewsQuest の「1日1ページ」静的HTMLジェネレータ（SEO用）

What this does
--------------
The live site (news.html / haberler.html) loads its content with JavaScript
from JSON files. Search engines barely see that content, so the site gets
no organic search traffic. This script turns every archived edition into a
plain, static HTML page that Google can read and rank:

    daily/jp/2026-12-05.html   one page per day per language,
                               news + its quiz on the same page
    daily/jp/index.html        list of all days (rebuilt every run)
    daily/tr/index.html        same for Turkish
    sitemap.xml                every page on the site, for Google

Design rules (keep it clean)
----------------------------
* The archive JSON (archive/<lang>/<date>.json) is the single source of
  truth. These HTML files are OUTPUT — never edit them by hand. To change
  the design, change the template in this script and re-run: every page
  regenerates identically.
* Output is deterministic (no timestamps inside the pages), so re-running
  the script on unchanged data produces byte-identical files. The GitHub
  workflow relies on that: it commits only when something really changed.
* Languages are kept fully separate: a Japanese page contains only
  Japanese UI text, a Turkish page only Turkish.

How it runs
-----------
* On GitHub: .github/workflows/build-day-pages.yml runs this script after
  every push that changes archive/**, then commits any changes back.
* By hand:  python3 scripts/build_day_pages.py [repo_root]
  (repo_root defaults to the current directory; the archive/ folder and
  the output folders are resolved inside it.)
"""

import html
import json
import sys
from pathlib import Path

SITE = "https://newsquest.jp"
GA_ID = "G-JNGTF5K7F8"  # same GA4 property as the rest of the site

# ---------------------------------------------------------------------------
# Per-language UI text. Everything a reader sees comes from here, so a page
# never mixes languages.
# ---------------------------------------------------------------------------
TEXT = {
    "jp": {
        "lang_attr": "ja",
        "site_name": "NewsQuest",
        "page_title": "{date_jp}のニュースとクイズ",
        "date_fmt": "{y}年{m}月{d}日",
        "intro": "この日のニュース5本と、ニュースから作ったクイズ10問をまとめました。",
        "news_heading": "📰 この日のニュース",
        "quiz_heading": "🎮 この日のクイズ（10問）",
        "read_original": "元の記事を読む",
        "show_answer": "答えを見る",
        "answer_label": "答え",
        "play_quiz": "▶ インタラクティブ版クイズで遊ぶ",
        "today": "今日の最新版はこちら",
        "prev_day": "← 前の日",
        "next_day": "次の日 →",
        "all_days": "すべての日の一覧",
        "index_title": "過去のニュースとクイズ一覧",
        "index_intro": "日付を選ぶと、その日のニュース5本とクイズ10問が読めます。",
        "meta_desc": "{date_jp}のニュースTOP5とクイズ10問。トップ: {top}",
        "question_n": "問{n}",
    },
    "tr": {
        "lang_attr": "tr",
        "site_name": "NewsQuest",
        "page_title": "{date_jp} Haberleri ve Testi",
        "date_fmt": "{d}.{m}.{y}",
        "intro": "Bu günün 5 haberi ve haberlerden hazırlanmış 10 soruluk test bir arada.",
        "news_heading": "📰 Günün Haberleri",
        "quiz_heading": "🎮 Günün Testi (10 Soru)",
        "read_original": "Haberin kaynağı",
        "show_answer": "Cevabı gör",
        "answer_label": "Cevap",
        "play_quiz": "▶ Testi interaktif çöz",
        "today": "Bugünün güncel baskısı burada",
        "prev_day": "← Önceki gün",
        "next_day": "Sonraki gün →",
        "all_days": "Tüm günlerin listesi",
        "index_title": "Geçmiş Haberler ve Testler",
        "index_intro": "Bir tarih seçin; o günün 5 haberini ve 10 soruluk testini okuyun.",
        "meta_desc": "{date_jp} gününün 5 haberi ve 10 soruluk testi. Manşet: {top}",
        "question_n": "Soru {n}",
    },
}

# Shared stylesheet, modelled on news.css (cream background, orange accent,
# rounded cards) but inlined so each generated page stands alone.
CSS = """
* { margin:0; padding:0; box-sizing:border-box; }
body { font-family:"M PLUS Rounded 1c","Hiragino Maru Gothic ProN",sans-serif; background:#FFF9F2; color:#2B2B33; line-height:1.8; }
.wrap { max-width:720px; margin:0 auto; padding:28px 18px 48px; }
header { text-align:center; margin-bottom:26px; }
header h1 { font-size:27px; font-weight:800; line-height:1.4; }
header p { color:#8A8496; font-size:14px; margin-top:6px; }
.card { background:#fff; border-radius:20px; padding:22px; margin-bottom:16px; box-shadow:0 6px 20px rgba(80,60,20,.06); }
.meta { font-size:12.5px; color:#B0562F; font-weight:700; margin-bottom:6px; }
.card h2 { font-size:20px; line-height:1.5; margin-bottom:8px; }
.card p { font-size:15.5px; color:#4A4653; }
.card a { color:#E4572E; font-weight:700; text-decoration:none; }
.card a:hover { text-decoration:underline; }
.thumb { width:100%; aspect-ratio:16/9; object-fit:cover; border-radius:12px; display:block; margin-bottom:12px; }
h2.section { font-size:21px; margin:30px 0 14px; }
.quiz .q { font-weight:700; font-size:16px; margin-bottom:8px; }
.quiz ol { margin:0 0 10px 22px; font-size:15px; color:#4A4653; }
details { background:#FFF3E8; border-radius:12px; padding:10px 14px; margin-top:8px; }
details summary { cursor:pointer; font-weight:700; color:#B0562F; font-size:14.5px; }
details p { margin-top:8px; font-size:14.5px; }
.cta { display:block; text-align:center; background:#E4572E; color:#fff; font-weight:800; border-radius:14px; padding:14px; margin:22px 0; text-decoration:none; font-size:16.5px; }
nav.days { display:flex; justify-content:space-between; gap:10px; margin-top:26px; font-size:14.5px; }
nav.days a { color:#E4572E; font-weight:700; text-decoration:none; }
ul.days { list-style:none; }
ul.days li { background:#fff; border-radius:14px; padding:14px 18px; margin-bottom:10px; box-shadow:0 4px 14px rgba(80,60,20,.05); }
ul.days a { color:#2B2B33; text-decoration:none; font-weight:700; }
ul.days span { display:block; color:#8A8496; font-size:13.5px; font-weight:400; }
footer { text-align:center; color:#B9B3C2; font-size:12.5px; margin-top:28px; }
""".strip()


def esc(text):
    """Escape text for safe insertion into HTML."""
    return html.escape(str(text), quote=True)


def fmt_date(lang, date_str):
    """'2026-12-05' -> the language's display format."""
    y, m, d = date_str.split("-")
    return TEXT[lang]["date_fmt"].format(y=y, m=int(m), d=int(d))


def ga_tag():
    return (
        '<script async src="https://www.googletagmanager.com/gtag/js?id='
        + GA_ID + '"></script>\n'
        "<script>window.dataLayer=window.dataLayer||[];function gtag(){dataLayer.push(arguments);}"
        "gtag('js',new Date());gtag('config','" + GA_ID + "');</script>"
    )


def page_shell(lang, title, description, canonical, body):
    """Wrap body HTML in a complete, self-contained page."""
    t = TEXT[lang]
    # The footer's "today's edition" link must land on the reader's own
    # language edition, not the site root (which redirects to Japanese).
    live_url = f"{SITE}/{'news.html' if lang == 'jp' else 'haberler.html'}"
    return f"""<!DOCTYPE html>
<html lang="{t['lang_attr']}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{esc(title)} | NewsQuest</title>
<meta name="description" content="{esc(description)}">
<link rel="canonical" href="{canonical}">
<meta property="og:type" content="article">
<meta property="og:site_name" content="NewsQuest">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:url" content="{canonical}">
<link rel="icon" href="/favicon.ico">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
{ga_tag()}
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
{body}
<footer>NewsQuest — {esc(t['today'])}: <a href="{live_url}">{live_url}</a></footer>
</div>
</body>
</html>
"""


def build_day_page(lang, date_str, day, prev_date, next_date):
    """Build one day's page: 5 articles + 10 quiz questions."""
    t = TEXT[lang]
    articles = day["news"]["articles"]
    questions = day["quiz"].get("questions", [])
    date_disp = fmt_date(lang, date_str)
    top_title = articles[0]["title"] if articles else ""
    title = t["page_title"].format(date_jp=date_disp)
    description = t["meta_desc"].format(date_jp=date_disp, top=top_title)
    canonical = f"{SITE}/daily/{lang}/{date_str}.html"
    quiz_page = "quiz.html" if lang == "jp" else "test.html"
    live_page = "news.html" if lang == "jp" else "haberler.html"

    parts = []
    parts.append(
        f"<header><h1>{esc(title)}</h1><p>{esc(t['intro'])}</p></header>"
    )

    # --- the day's news -------------------------------------------------
    parts.append(f"<h2 class='section'>{esc(t['news_heading'])}</h2>")
    for a in articles:
        img = ""
        if a.get("img"):
            img = f'<img class="thumb" src="{esc(a["img"])}" alt="" loading="lazy">'
        meta = " ・ ".join(x for x in [a.get("cat", ""), a.get("time", ""), a.get("source", "")] if x)
        parts.append(
            f'<article class="card">{img}'
            f'<div class="meta">{esc(meta)}</div>'
            f"<h2>{esc(a['title'])}</h2>"
            f"<p>{esc(a['summary'])}</p>"
            f'<a href="{esc(a["url"])}" target="_blank" rel="noopener">{esc(t["read_original"])}（{esc(a.get("source", ""))}）</a>'
            f"</article>"
        )

    parts.append(
        f'<a class="cta" href="{SITE}/{quiz_page}?date={date_str}">{esc(t["play_quiz"])}</a>'
    )

    # --- the day's quiz ---------------------------------------------------
    # Questions are printed as text (that is what search engines read);
    # each answer hides inside a <details> tap-to-open block so the page
    # does not spoil them at a glance.
    if questions:
        parts.append(f"<h2 class='section'>{esc(t['quiz_heading'])}</h2>")
        for i, q in enumerate(questions, 1):
            opts = "".join(f"<li>{esc(o)}</li>" for o in q["options"])
            answer_text = q["options"][q["answer"]]
            parts.append(
                f'<div class="card quiz">'
                f'<div class="q">{esc(t["question_n"].format(n=i))}：{esc(q["question"])}</div>'
                f"<ol>{opts}</ol>"
                f"<details><summary>{esc(t['show_answer'])}</summary>"
                f"<p><strong>{esc(t['answer_label'])}：{esc(answer_text)}</strong><br>{esc(q.get('explanation', ''))}</p>"
                f"</details></div>"
            )

    # --- previous / next day navigation ----------------------------------
    nav = []
    if prev_date:
        nav.append(f'<a href="{prev_date}.html">{esc(t["prev_day"])}</a>')
    else:
        nav.append("<span></span>")
    nav.append(f'<a href="index.html">{esc(t["all_days"])}</a>')
    if next_date:
        nav.append(f'<a href="{next_date}.html">{esc(t["next_day"])}</a>')
    else:
        nav.append("<span></span>")
    parts.append(f"<nav class='days'>{''.join(nav)}</nav>")
    parts.append(
        f'<a class="cta" href="{SITE}/{live_page}">{esc(t["today"])}</a>'
    )

    return page_shell(lang, title, description, canonical, "\n".join(parts))


def build_index_page(lang, dates, days_by_date):
    """The list of all days for one language, newest first."""
    t = TEXT[lang]
    title = t["index_title"]
    canonical = f"{SITE}/daily/{lang}/"
    items = []
    for date_str in sorted(dates, reverse=True):
        articles = days_by_date[date_str]["news"]["articles"]
        top = articles[0]["title"] if articles else ""
        items.append(
            f'<li><a href="{date_str}.html">{esc(fmt_date(lang, date_str))}'
            f"<span>{esc(top)}</span></a></li>"
        )
    body = (
        f"<header><h1>{esc(title)}</h1><p>{esc(t['index_intro'])}</p></header>"
        f"<ul class='days'>{''.join(items)}</ul>"
    )
    return page_shell(lang, title, t["index_intro"], canonical, body)


def build_sitemap(all_urls):
    """sitemap.xml — the file Google reads to discover every page."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in all_urls:
        lines.append(f"<url><loc>{url}</loc></url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def main():
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".")
    archive_dir = root / "archive"
    index = json.loads((archive_dir / "index.json").read_text(encoding="utf-8"))

    sitemap_urls = [
        f"{SITE}/",
        f"{SITE}/news.html",
        f"{SITE}/haberler.html",
        f"{SITE}/quiz.html",
        f"{SITE}/test.html",
        f"{SITE}/archive.html",
        f"{SITE}/arsiv.html",
        f"{SITE}/podcast.html",
    ]
    built = 0
    for lang in ("jp", "tr"):
        dates = sorted(index.get(lang, []))
        days_by_date = {}
        for date_str in dates:
            day_file = archive_dir / lang / f"{date_str}.json"
            days_by_date[date_str] = json.loads(day_file.read_text(encoding="utf-8"))

        out_dir = root / "daily" / lang
        out_dir.mkdir(parents=True, exist_ok=True)
        for i, date_str in enumerate(dates):
            prev_date = dates[i - 1] if i > 0 else None
            next_date = dates[i + 1] if i + 1 < len(dates) else None
            page = build_day_page(lang, date_str, days_by_date[date_str], prev_date, next_date)
            (out_dir / f"{date_str}.html").write_text(page, encoding="utf-8")
            sitemap_urls.append(f"{SITE}/daily/{lang}/{date_str}.html")
            built += 1

        index_page = build_index_page(lang, dates, days_by_date)
        (out_dir / "index.html").write_text(index_page, encoding="utf-8")
        sitemap_urls.append(f"{SITE}/daily/{lang}/")

    (root / "sitemap.xml").write_text(build_sitemap(sitemap_urls), encoding="utf-8")
    print(f"built {built} day pages + 2 index pages + sitemap.xml ({len(sitemap_urls)} URLs)")


if __name__ == "__main__":
    main()
