#!/usr/bin/env python3
"""Build the KayBayZ static site from data/digests/*.json.

Stdlib only. Run from anywhere:

    python3 scripts/build.py

HTML is written to _site/. GitHub Actions publishes that folder.
"""

from __future__ import annotations

import calendar
import html
import json
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urljoin, urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
DIGEST_DIR = ROOT / "data" / "digests"
EMAIL_DIR = ROOT / "archive" / "emails"
ASSET_DIR = ROOT / "assets"
OUT = ROOT / "_site"
PREVIEW_PATH = ROOT / "data" / "previews.json"
SITE = "https://btzona.github.io/KayBayz"
ISSUES = "https://github.com/btzona/KayBayz/issues"
PREVIEW_IMAGES: dict[str, str | None] = {}
LINK_STATS = {"youtube": 0, "og": 0, "x": 0, "plain": 0}

FRANCHISES = {
    "Undertale": {
        "slug": "undertale",
        "css": "undertale",
        "mark": "★",
        "mark_class": "mark-star",
        "nav": "★ Undertale",
        "nav_class": "nav-ut",
        "blurb": (
            "Heart-stamped notes on concerts, museum plans, vinyl, and merch. "
            "Everything stays on the doorstep — the routes themselves stay off the page."
        ),
    },
    "Deltarune": {
        "slug": "deltarune",
        "css": "deltarune",
        "mark": "♠",
        "mark_class": "mark-suit",
        "nav": "♠ Deltarune",
        "nav_class": "nav-dr",
        "blurb": (
            "Star-marked waiting-room updates: chapter progress that has actually been said out loud, "
            "music drops, and shop news. Chapter surprises stay in the chapter."
        ),
    },
    "Ace Attorney": {
        "slug": "ace-attorney",
        "css": "ace",
        "mark": "NEWS!",
        "mark_class": "mark-shout",
        "nav": "⚖️ Ace",
        "nav_class": "nav-aa",
        "blurb": (
            "Courtroom-desk news: anniversaries, cafés, stage shows, and release announcements. "
            "The badge says Objection! and the writeups still skip the verdicts."
        ),
    },
    "Persona": {
        "slug": "persona",
        "css": "persona",
        "mark": "◆",
        "mark_class": "mark-gem",
        "nav": "◆ Persona",
        "nav_class": "nav-pe",
        "blurb": (
            "Moonlit notes on concerts, collabs, and what has been confirmed. "
            "Social-link stories and late-game talk stay in the game."
        ),
    },
    "Genshin Impact": {
        "slug": "genshin-impact",
        "css": "genshin",
        "mark": "✨",
        "mark_class": "mark-sky",
        "nav": "✨ Genshin",
        "nav_class": "nav-gi",
        "blurb": (
            "Sky-and-stars notes on banners, events, and version news. "
            "Story quests stay in the game."
        ),
    },
}

FRANCHISE_ORDER = ["Undertale", "Deltarune", "Ace Attorney", "Persona", "Genshin Impact"]
# Seven element colors, drawn as CSS gems. Names are labels, not official icons.
ELEMENT_GEMS = [
    ("anemo", "Anemo"),
    ("geo", "Geo"),
    ("electro", "Electro"),
    ("dendro", "Dendro"),
    ("hydro", "Hydro"),
    ("pyro", "Pyro"),
    ("cryo", "Cryo"),
]
SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Days the export documented as quiet. Shown only while those files are absent.
HISTORICAL_GAPS = {
    "2026-10-04": "No letter. The routine was paused after the October 3 send was lost.",
    "2026-10-05": "No letter. The routine was paused after the October 3 send was lost.",
    "2026-10-06": "No letter. The routine was paused after the October 3 send was lost.",
    "2026-10-07": "No letter. The routine was paused after the October 3 send was lost.",
    "2026-10-08": "No letter. The routine was paused after the October 3 send was lost.",
    "2026-10-29": "No letter. That day's run was interrupted.",
}

INTRO_PREFIX = re.compile(
    r"^(?:(?:UNDERTALE|DELTARUNE|ACE ATTORNEY|PERSONA)\b\s*){2,}(?:FOOTER\s+)?",
    re.IGNORECASE,
)
SENTENCE_END = re.compile(r"[.!?](?=\s|$)")
LEAD_MARKS = re.compile(
    r"^\s*(?:▶\s*)?(?:YouTube(?:\s+preview)?\s*[—–\-]\s*)?",
    re.IGNORECASE,
)

WEEKDAYS = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"]
MONTHS = [
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


def esc(value) -> str:
    if value is None:
        return ""
    return html.escape(str(value), quote=True)


def href(depth: int, path: str) -> str:
    return ("../" * depth) + path.lstrip("/")


def meta_for(name: str) -> dict:
    if name in FRANCHISES:
        data = dict(FRANCHISES[name])
        data["name"] = name
        return data
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "other").lower()).strip("-") or "other"
    return {
        "name": name or "Other",
        "slug": slug,
        "css": "other",
        "mark": "✦",
        "mark_class": "mark-star",
        "nav": name or "Other",
        "nav_class": "",
        "blurb": "Stories filed under this heading.",
    }


def pretty_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%A')}, {MONTHS[d.month]} {d.day}, {d.year}"


def short_date(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%a')} {MONTHS[d.month][:3]} {d.day}"


def month_label(year: int, month: int) -> str:
    return f"{MONTHS[month]} {year}"


def collapse(text: str | None) -> str:
    return " ".join((text or "").split())


def strip_lead_marks(text: str) -> str:
    return LEAD_MARKS.sub("", text).strip()


def first_sentence(text: str) -> str:
    text = collapse(text)
    if not text:
        return "Update"
    for match in SENTENCE_END.finditer(text):
        before = text[: match.start()]
        token = re.search(r"([A-Za-z]+)$", before)
        if token and len(token.group(1)) <= 2 and match.group(0) == ".":
            continue
        sentence = strip_lead_marks(text[: match.end()])
        if len(sentence) >= 12:
            if len(sentence) <= 120:
                return sentence
            return clip_title(sentence)
    cleaned = strip_lead_marks(text)
    if not cleaned:
        return "Update"
    if len(cleaned) <= 90:
        return cleaned
    return clip_title(cleaned)


def clip_title(text: str) -> str:
    clipped = text[:90]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped + "…"


def display_headline(item: dict) -> str:
    headline = collapse(item.get("headline"))
    if headline:
        return headline
    return first_sentence(item.get("summary") or "")


def summary_body(headline: str, summary: str | None) -> str:
    summary = collapse(summary)
    if not summary:
        return ""
    stripped = strip_lead_marks(summary)
    heads = [headline]
    if headline.endswith("…"):
        heads.append(headline[:-1].rstrip())
    for candidate in (stripped, summary):
        for head in heads:
            if not head:
                continue
            if candidate == head:
                return ""
            if candidate.startswith(head):
                return candidate[len(head) :].strip(" \t-—:–")
    return summary


def clean_intro(intro) -> str:
    text = collapse(intro if isinstance(intro, str) else "")
    if not text:
        return ""
    return INTRO_PREFIX.sub("", text).strip()


def normalize_link(link: dict) -> dict:
    """A few export links stored the caption in url and the URL in label."""
    url = link.get("url")
    label = link.get("label")
    if safe_url(url) is None and safe_url(label):
        fixed = dict(link)
        fixed["url"] = label
        fixed["label"] = url if isinstance(url, str) else ""
        return fixed
    return link


def safe_url(url) -> str | None:
    text = collapse(url if isinstance(url, str) else "")
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return text
    return None


def link_kind(url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if host == "youtu.be" or host.endswith("youtube.com"):
        return "youtube"
    if host in ("x.com", "twitter.com", "mobile.twitter.com", "mobile.x.com"):
        return "x"
    return "web"


def host_label(url: str) -> str:
    host = urlparse(url).netloc.lower().removeprefix("www.")
    if host == "youtu.be" or host.endswith("youtube.com"):
        return "youtube.com"
    return host or "Link"


def youtube_id(url: str) -> str | None:
    parsed = urlparse(url)
    host = parsed.netloc.lower().removeprefix("www.")
    vid = ""
    if host == "youtu.be":
        vid = parsed.path.strip("/").split("/")[0]
    elif host.endswith("youtube.com") or host.endswith("youtube-nocookie.com"):
        query = parse_qs(parsed.query)
        if query.get("v"):
            vid = query["v"][0]
        else:
            parts = [part for part in parsed.path.split("/") if part]
            if len(parts) >= 2 and parts[0] in {"embed", "shorts", "live", "v"}:
                vid = parts[1]
    vid = re.split(r"[^0-9A-Za-z_-]", vid or "", maxsplit=1)[0]
    if re.fullmatch(r"[0-9A-Za-z_-]{6,}", vid or ""):
        return vid
    return None


def youtube_thumb(url: str) -> str | None:
    video = youtube_id(url)
    if not video:
        return None
    return f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"


META_IMAGE = re.compile(
    r"(?:property|name)\s*=\s*['\"](?:og:image(?::secure_url)?|twitter:image(?::src)?)['\"]",
    re.IGNORECASE,
)
META_CONTENT = re.compile(r"content\s*=\s*['\"]([^'\"]+)['\"]", re.IGNORECASE)


def og_image_from_html(page_url: str, raw: bytes) -> str | None:
    text = raw.decode("utf-8", errors="replace")
    head = text.split("</head>", 1)[0]
    for tag in re.findall(r"<meta\b[^>]*>", head, flags=re.IGNORECASE):
        if not META_IMAGE.search(tag):
            continue
        match = META_CONTENT.search(tag)
        if not match:
            continue
        image = urljoin(page_url, html.unescape(match.group(1)).strip())
        if safe_url(image):
            return image
    return None


def fetch_og_image(url: str) -> str | None:
    request = Request(
        url,
        headers={
            "User-Agent": (
                "Mozilla/5.0 (compatible; KayBayZArchive/1.0; +https://github.com/btzona/KayBayz)"
            ),
            "Accept": "text/html,application/xhtml+xml;q=0.9,*/*;q=0.8",
        },
    )
    try:
        with urlopen(request, timeout=8) as response:
            final = response.geturl()
            ctype = (response.headers.get("Content-Type") or "").lower()
            if ctype.startswith("image/") and safe_url(final):
                return final
            raw = response.read(180_000)
    except (URLError, TimeoutError, OSError, ValueError):
        return None
    return og_image_from_html(url, raw)


def load_preview_cache() -> dict[str, str | None]:
    if not PREVIEW_PATH.exists():
        return {}
    try:
        data = json.loads(PREVIEW_PATH.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    entries = data.get("entries") if isinstance(data, dict) else None
    if not isinstance(entries, dict):
        return {}
    cache = {}
    for key, value in entries.items():
        if not isinstance(key, str):
            continue
        if isinstance(value, dict):
            image = value.get("image")
            cache[key] = image if isinstance(image, str) and safe_url(image) else None
        elif isinstance(value, str) and safe_url(value):
            cache[key] = value
        elif value is None:
            cache[key] = None
    return cache


def save_preview_cache(cache: dict[str, str | None]) -> None:
    entries = {url: image for url, image in sorted(cache.items())}
    payload = {
        "note": "Hotlinked og:image / twitter:image URLs for digest links. Image files are not stored here.",
        "entries": entries,
    }
    PREVIEW_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def collect_web_urls(editions: list[dict]) -> list[str]:
    found = set()
    for edition in editions:
        for section in edition.get("sections") or []:
            if not isinstance(section, dict):
                continue
            for item in section.get("items") or []:
                if not isinstance(item, dict):
                    continue
                for link in item.get("links") or []:
                    if not isinstance(link, dict):
                        continue
                    url = safe_url(link.get("url"))
                    if not url or link_kind(url) != "web":
                        continue
                    found.add(url)
    return sorted(found)


def refresh_previews(editions: list[dict]) -> None:
    global PREVIEW_IMAGES
    cache = load_preview_cache()
    needed = [url for url in collect_web_urls(editions) if url not in cache]
    print(f"Preview cache: {len(cache)} stored, {len(needed)} to fetch")
    if needed:
        done = 0
        with ThreadPoolExecutor(max_workers=12) as pool:
            futures = {pool.submit(fetch_og_image, url): url for url in needed}
            for future in as_completed(futures):
                url = futures[future]
                try:
                    cache[url] = future.result()
                except Exception:
                    cache[url] = None
                done += 1
                if done % 40 == 0 or done == len(needed):
                    print(f"  fetched {done}/{len(needed)}")
        save_preview_cache(cache)
    PREVIEW_IMAGES = cache


def clean_label(label) -> str:
    text = collapse(label if isinstance(label, str) else "")
    text = re.sub(r"^\s*▶\s*", "", text)
    text = re.sub(r"^Read more:\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*→\s*$", "", text)
    return text.strip()


def visible_heading(heading: str, name: str) -> str:
    text = collapse(heading)
    if not text:
        return name
    without_emoji = re.sub(r"^[^\w&]+", "", text).strip()
    remainder = re.sub(rf"^{re.escape(name)}\b", "", without_emoji, count=1, flags=re.IGNORECASE)
    remainder = remainder.strip(" ·—-–:|")
    if not remainder:
        return name
    return text


def compact_mark(meta: dict) -> str:
    return {
        "Undertale": "★",
        "Deltarune": "♠",
        "Ace Attorney": "⚖",
        "Persona": "◆",
        "Genshin Impact": "✨",
    }.get(meta.get("name") or "", meta["mark"])


def is_catchup(edition: dict) -> bool:
    return edition.get("kind") == "catchup"


def edition_slug(edition: dict) -> str:
    slug = edition.get("_slug") or edition.get("date") or ""
    return str(slug)


def edition_rel(edition: dict) -> str:
    return f"editions/{edition_slug(edition)}/index.html"


def finalize_edition(data: dict, stem: str) -> list[str]:
    """Attach _slug and return validation errors for one digest file."""
    errors = []
    label = f"{stem}.json"
    kind = data.get("kind", None)
    if kind not in (None, "catchup"):
        errors.append(f"{label}: kind must be \"catchup\" when it is set")
    if "title" in data and data.get("title") is not None and not isinstance(data.get("title"), str):
        errors.append(f"{label}: title must be a string or null")
    slug_field = data.get("slug", None)
    if slug_field not in (None, "") and (
        not isinstance(slug_field, str) or SLUG_RE.fullmatch(slug_field) is None
    ):
        errors.append(f"{label}: slug must be lowercase words separated by dashes")
        slug_field = None
    dated_name = DATE_RE.fullmatch(stem) is not None
    if dated_name:
        if data.get("date") != stem:
            errors.append(f"{label}: date field must be {stem!r}")
        try:
            date.fromisoformat(stem)
        except ValueError:
            errors.append(f"{label}: invalid calendar date")
        chosen = slug_field or stem
    else:
        if kind != "catchup":
            errors.append(f"{label}: filename must be YYYY-MM-DD.json")
        elif not SLUG_RE.fullmatch(stem):
            errors.append(f"{label}: catch-up filename must be lowercase words and dashes")
        raw_date = data.get("date")
        if not isinstance(raw_date, str) or DATE_RE.fullmatch(raw_date) is None:
            errors.append(f"{label}: catch-up needs a date field (YYYY-MM-DD)")
        else:
            try:
                date.fromisoformat(raw_date)
            except ValueError:
                errors.append(f"{label}: invalid calendar date")
        if isinstance(slug_field, str) and slug_field != stem:
            errors.append(f"{label}: slug must match the filename")
        chosen = slug_field or (stem if not dated_name else data.get("date"))
        if kind == "catchup" and not slug_field and not dated_name:
            # A non-date filename is the permalink when slug is omitted,
            # so the catch-up does not collide with that day's letter.
            chosen = stem
        elif not slug_field:
            chosen = data.get("date") or stem
    data["_slug"] = chosen or stem
    return errors


def is_signoff(item: dict) -> bool:
    headline = collapse(item.get("headline"))
    links = item.get("links") or []
    return (not links) and headline.startswith("KayBayDaily")


def is_unsent(edition: dict) -> bool:
    return edition.get("source") == "local_artifact_unsent"


def footer_lines(edition: dict) -> list[str]:
    raw = edition.get("footer")
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list):
        return []
    return [collapse(line) for line in raw if collapse(line if isinstance(line, str) else "")]


def load_editions() -> list[dict]:
    files = sorted(DIGEST_DIR.glob("*.json"))
    if not files:
        sys.exit(f"No digests found in {DIGEST_DIR}")
    editions = []
    errors = []
    seen_slugs = set()
    seen_daily_dates = set()
    swapped_files = set()
    for path in files:
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError as exc:
            errors.append(f"{path.name}: {exc}")
            continue
        if not isinstance(data, dict):
            errors.append(f"{path.name}: top level must be an object")
            continue
        stem = path.stem
        errors.extend(finalize_edition(data, stem))
        slug = data.get("_slug") or stem
        if slug in seen_slugs:
            errors.append(f"{path.name}: permalink '{slug}' is already used")
        seen_slugs.add(slug)
        if data.get("kind") != "catchup":
            day = data.get("date")
            if day in seen_daily_dates:
                errors.append(f"{path.name}: duplicate date")
            seen_daily_dates.add(day)
        sections = data.get("sections")
        if not isinstance(sections, list) or not sections:
            errors.append(f"{path.name}: sections must be a non-empty list")
            sections = []
        for index, section in enumerate(sections):
            if not isinstance(section, dict):
                errors.append(f"{path.name}: section {index} must be an object")
                continue
            franchise = section.get("franchise")
            if not isinstance(franchise, str) or not franchise.strip():
                errors.append(f"{path.name}: section {index} needs a franchise")
            elif franchise not in FRANCHISES:
                errors.append(
                    f"{path.name}: unknown franchise {franchise!r} "
                    f"(expected {', '.join(FRANCHISE_ORDER)})"
                )
            items = section.get("items")
            if not isinstance(items, list):
                errors.append(f"{path.name}: section {index} items must be a list")
                continue
            for item_index, item in enumerate(items):
                if not isinstance(item, dict):
                    errors.append(f"{path.name}: item {index}.{item_index} must be an object")
                    continue
                if "summary" in item and item["summary"] is not None and not isinstance(item["summary"], str):
                    errors.append(f"{path.name}: item {index}.{item_index} summary must be a string or null")
                if "headline" in item and item["headline"] is not None and not isinstance(item["headline"], str):
                    errors.append(f"{path.name}: item {index}.{item_index} headline must be a string or null")
                links = item.get("links", [])
                if links is None:
                    links = []
                if not isinstance(links, list):
                    errors.append(f"{path.name}: item {index}.{item_index} links must be a list")
                    continue
                fixed_links = []
                for link_index, link in enumerate(links):
                    if not isinstance(link, dict):
                        errors.append(f"{path.name}: link {index}.{item_index}.{link_index} must be an object")
                        continue
                    fixed = normalize_link(link)
                    if fixed is not link and path.name not in swapped_files:
                        swapped_files.add(path.name)
                        print(f"note: {path.name} has label/url swapped on some links; using the http(s) value")
                    if fixed.get("url") not in (None, "") and safe_url(fixed.get("url")) is None:
                        errors.append(
                            f"{path.name}: link {index}.{item_index}.{link_index} url must be http(s)"
                        )
                    fixed_links.append(fixed)
                item["links"] = fixed_links
        data["_file"] = path.name
        editions.append(data)
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)
    editions.sort(key=lambda item: (item.get("date") or "", 1 if is_catchup(item) else 0, edition_slug(item)))
    return editions


FONT_HREF = (
    "https://fonts.googleapis.com/css2?family=Atkinson+Hyperlegible:ital,wght@0,400;0,700;1,400"
    "&amp;family=Pixelify+Sans:wght@500;700&amp;family=Press+Start+2P&amp;display=swap"
)


def page(*, title: str, description: str, depth: int, canonical: str, current: str, body: str, script: str = "") -> str:
    root = "../" * depth
    extra = f'\n<script src="{esc(script)}" defer></script>' if script else ""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(description)}">
<meta name="theme-color" content="#120814">
<link rel="canonical" href="{esc(canonical)}">
<link rel="icon" href="{esc(root)}favicon.svg" type="image/svg+xml">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(description)}">
<meta property="og:type" content="website">
<meta property="og:url" content="{esc(canonical)}">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{FONT_HREF}" rel="stylesheet">
<link rel="stylesheet" href="{esc(root)}css/site.css">
</head>
<body>
<div class="scan" aria-hidden="true"></div>
<a class="skip" href="#content">Skip to content</a>
{render_header(depth, current)}
<main id="content">
{body}
</main>
{render_footer(depth)}
<script src="{esc(root)}js/site.js" defer></script>{extra}
</body>
</html>
"""


def render_header(depth: int, current: str) -> str:
    home = href(depth, "index.html")
    archive = href(depth, "archive/index.html")

    def current_attr(key: str) -> str:
        return ' aria-current="page"' if current == key else ""

    links = [
        f'<a href="{esc(home)}"{current_attr("home")}>Home</a>',
        f'<a href="{esc(archive)}"{current_attr("archive")}>Archive</a>',
    ]
    for name in FRANCHISE_ORDER:
        meta = FRANCHISES[name]
        url = href(depth, f"franchises/{meta['slug']}/index.html")
        links.append(
            f'<a class="{esc(meta["nav_class"])}" href="{esc(url)}"{current_attr(meta["slug"])}>{esc(meta["nav"])}</a>'
        )
    return f"""<header class="site-header">
  <div class="wrap">
    <div class="header-row">
      <a class="brand-link" href="{esc(home)}">
        <span class="flock" aria-hidden="true"><span class="orb orb-a">🦤</span><span class="orb orb-b">🦜</span><span class="orb orb-c">🕊️</span></span>
        <span class="brand-text"><span class="brand-name">KayBayZ</span><span class="brand-sub">fan zine · spoiler-free</span></span>
      </a>
      <p class="spoiler-note">Spoiler-free zone — news, merch, events, and release dates only.</p>
    </div>
    <nav class="nav" aria-label="Primary">
      {''.join(links)}
    </nav>
  </div>
</header>"""


def render_footer(depth: int) -> str:
    return f"""<footer class="site-footer">
  <div class="wrap">
    <ul class="badges" aria-label="Fan badges">
      <li class="badge">KAY<br>BAYZ</li>
      <li class="badge badge-pink">NO<br>SPOILERS</li>
      <li class="badge">🦤🦜🕊️</li>
      <li class="badge badge-red">FAN<br>ZINE</li>
      <li class="badge badge-paper">5<br>GAMES</li>
    </ul>
    <p class="legal">Unofficial fan news. Not affiliated with Toby Fox, Capcom, or Atlus. All trademarks belong to their owners.</p>
    <p>Preview images belong to their owners and are shown linked to the original source.</p>
    <p>See something that should come down? <a href="{esc(ISSUES)}">Open an issue on the GitHub repo</a>.</p>
    <p>KayBayZ keeps every KayBayDaily letter. <a href="{esc(href(depth, 'archive/index.html'))}">Browse the archive</a>.</p>
  </div>
</footer>"""


def render_link(link: dict) -> str:
    url = safe_url(link.get("url"))
    if not url:
        return ""
    kind = link_kind(url)
    label = clean_label(link.get("label"))
    host = host_label(url)
    if kind == "youtube":
        title = label or "Watch on YouTube"
        action = "▶ Watch on YouTube"
        css = "link-youtube"
        image = youtube_thumb(url)
    elif kind == "x":
        title = label or "Open post"
        action = "𝕏 Open post"
        css = "link-x"
        image = None
    else:
        title = label if label and label.lower() != host.lower() else "Read the article"
        action = "↗ Read article"
        css = "link-web"
        image = PREVIEW_IMAGES.get(url)
        if image and not safe_url(image):
            image = None
    if kind == "youtube" and image:
        LINK_STATS["youtube"] += 1
    elif kind == "x":
        LINK_STATS["x"] += 1
    elif image:
        LINK_STATS["og"] += 1
    else:
        LINK_STATS["plain"] += 1
    shot = ""
    if image:
        shot = (
            f'<span class="shot"><img src="{esc(image)}" alt="{esc("Preview image from " + host)}" '
            f'loading="lazy" referrerpolicy="no-referrer" width="480" height="270">'
            f'<span class="shot-cap">Preview image from {esc(host)}</span></span>'
        )
    flag = '<span class="x-flag" aria-hidden="true">𝕏</span>' if kind == "x" and not image else ""
    preview = collapse(link.get("preview_text") if isinstance(link.get("preview_text"), str) else "")
    preview_html = f'<span class="preview">{esc(preview)}</span>' if preview else ""
    generic = {"Read the article", "Watch on YouTube", "Open post"}
    title_html = "" if title in generic else f'<span class="link-title">{esc(title)}</span>'
    return (
        f'<a class="linkcard {css}" href="{esc(url)}" target="_blank" rel="noopener noreferrer">'
        f"{shot}{flag}{title_html}{preview_html}"
        f'<span class="link-go">{esc(action)} <span class="domain">{esc(host)}</span></span></a>'
    )


def render_item(item: dict) -> str:
    if is_signoff(item):
        headline = collapse(item.get("headline"))
        summary = collapse(item.get("summary"))
        extra = f"<br>{esc(summary)}" if summary and summary != headline else ""
        return f'<p class="signoff">{esc(headline)}{extra}</p>'
    headline = display_headline(item)
    body = summary_body(headline, item.get("summary"))
    links = item.get("links") or []
    if not isinstance(links, list):
        links = []
    cards = "".join(render_link(link) for link in links if isinstance(link, dict))
    if headline == "Update" and not body and not cards:
        return ""
    summary_html = f'<p class="summary">{esc(body)}</p>' if body else ""
    links_html = f'<div class="links">{cards}</div>' if cards else ""
    return f'<article class="item"><h3>{esc(headline)}</h3>{summary_html}{links_html}</article>'


def render_sections(edition: dict) -> str:
    used = set()
    parts = []
    for section in edition.get("sections") or []:
        if not isinstance(section, dict):
            continue
        meta = meta_for(section.get("franchise") or "Other")
        slug = meta["slug"]
        anchor = slug
        n = 2
        while anchor in used:
            anchor = f"{slug}-{n}"
            n += 1
        used.add(anchor)
        heading = visible_heading(section.get("heading") or "", meta["name"])
        items = "".join(render_item(item) for item in section.get("items") or [] if isinstance(item, dict))
        if not items:
            continue
        kicker = f'<p class="kicker">{esc(meta["name"])}</p>'
        suits = ""
        mark = f'<span class="mark {esc(meta["mark_class"])}" aria-hidden="true">{esc(meta["mark"])}</span>'
        if meta["css"] == "deltarune":
            suits = '<p class="suits" aria-hidden="true"><span>♠</span><span>♥</span><span>♣</span><span>♦</span></p>'
        elif meta["css"] == "persona":
            day = edition.get("date") or ""
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
                parsed = date.fromisoformat(day)
                mark = (
                    f'<span class="mark mark-date" aria-hidden="true">'
                    f"<b>{esc(MONTHS[parsed.month][:3].upper())}</b><strong>{parsed.day:02d}</strong></span>"
                )
        elif meta["css"] == "ace":
            kicker = '<p class="kicker">⚖️ Ace Attorney</p>'
        elif meta["css"] == "genshin":
            gems = "".join(
                f'<span class="gem gem-{esc(key)}" title="{esc(label)}"></span>'
                for key, label in ELEMENT_GEMS
            )
            suits = f'<p class="gems" aria-label="Seven elements">{gems}</p>'
        parts.append(
            f'<section class="franchise franchise-{esc(meta["css"])}" id="{esc(anchor)}">'
            f"<header class=\"franchise-head\">{mark}"
            f"<div>{kicker}{suits}<h2>{esc(heading)}</h2></div></header>"
            f"{items}</section>"
        )
    return "".join(parts)


def in_this_nav(edition: dict) -> str:
    links = []
    seen = set()
    for section in edition.get("sections") or []:
        if not isinstance(section, dict):
            continue
        meta = meta_for(section.get("franchise") or "Other")
        if meta["slug"] in seen:
            continue
        seen.add(meta["slug"])
        links.append(f'<a href="#{esc(meta["slug"])}">{esc(meta["nav"])}</a>')
    if not links:
        return ""
    return f'<nav class="in-this" aria-label="In this letter">{"".join(links)}</nav>'


def render_letter(edition: dict, depth: int, *, permalink: str | None) -> str:
    intro = clean_intro(edition.get("intro"))
    intro_html = f'<p class="intro">{esc(intro)}</p>' if intro else ""
    banner = ""
    if is_unsent(edition):
        banner = (
            '<p class="callout">This letter was drafted on October 3 and the send was lost, '
            "so it may never have arrived. It is kept here so the day is not blank.</p>"
        )
    email_path = EMAIL_DIR / f"{edition['date']}.html"
    email_html = ""
    if email_path.exists():
        email_html = (
            f'<a class="email-link" href="{esc(href(depth, "archive/emails/" + edition["date"] + ".html"))}">'
            "Original email</a>"
        )
    feet = "".join(f"<p>{esc(line)}</p>" for line in footer_lines(edition))
    dateline = collapse(edition.get("dateline")) or pretty_date(edition["date"])
    custom_title = (
        collapse(edition.get("title"))
        if is_catchup(edition) and isinstance(edition.get("title"), str)
        else ""
    )
    if custom_title:
        h1 = f"<h1>{esc(custom_title)}</h1>"
        when = pretty_date(edition["date"])
        if dateline and dateline != when:
            dateline = f"{when} — {dateline}"
        else:
            dateline = when
    else:
        h1 = (
            f'<h1><time datetime="{esc(edition["date"])}">'
            f"{esc(pretty_date(edition['date']))}</time></h1>"
        )
    sticker = '<p class="catchup-sticker">Catch-up</p>' if is_catchup(edition) else ""
    letter_class = "letter letter-catchup" if is_catchup(edition) else "letter"
    share = ""
    if permalink:
        share = f'<a class="email-link" href="{esc(permalink)}">Permalink</a>'
    tools = ""
    if share or email_html:
        tools = f"<div>{share} {email_html}</div>"
    return f"""<article class="{letter_class}">
  <span class="tape" aria-hidden="true"></span>
  <span class="tape tape-right" aria-hidden="true"></span>
  <div class="letter-top">
    <div>
      <p class="eyebrow">KayBayDaily 🦤🦜🕊️</p>
      {sticker}
      {h1}
      <p class="dateline">{esc(dateline)}</p>
    </div>
    <p class="stamp">Spoiler<br>free</p>
  </div>
  {banner}
  {intro_html}
  {in_this_nav(edition)}
  {render_sections(edition)}
  <footer class="letter-foot">{feet}{tools}</footer>
</article>"""


def lead_lines(edition: dict) -> list[tuple[dict, str]]:
    lines = []
    for section in edition.get("sections") or []:
        if not isinstance(section, dict):
            continue
        meta = meta_for(section.get("franchise") or "Other")
        for item in section.get("items") or []:
            if not isinstance(item, dict) or is_signoff(item):
                continue
            headline = display_headline(item)
            if headline and headline != "Update":
                lines.append((meta, headline))
                break
    return lines


def render_recent(editions: list[dict], depth: int) -> str:
    cards = []
    for edition in editions:
        lines = "".join(
            f'<li><span class="pip" aria-hidden="true">{esc(compact_mark(meta))}</span>'
            f'<span class="lead">{esc(headline)}</span></li>'
            for meta, headline in lead_lines(edition)
        )
        cards.append(
            f'<a class="recent-card" href="{esc(href(depth, edition_rel(edition)))}">'
            f'<time datetime="{esc(edition["date"])}">{esc(short_date(edition["date"]))}</time>'
            f"<ul>{lines}</ul><span class=\"open-chip\">Open letter ↗</span></a>"
        )
    return f'<div class="recent-grid">{"".join(cards)}</div>'


def render_portals(counts: dict[str, int], depth: int) -> str:
    cards = []
    for name in FRANCHISE_ORDER:
        meta = FRANCHISES[name]
        count = counts.get(name, 0)
        noun = "story" if count == 1 else "stories"
        cards.append(
            f'<a class="portal portal-{esc(meta["css"])}" href="{esc(href(depth, "franchises/" + meta["slug"] + "/index.html"))}">'
            f'<span class="mark {esc(meta["mark_class"])}" aria-hidden="true">{esc(meta["mark"])}</span>'
            f"<span><strong>{esc(name)}</strong><small>{count} {noun}</small></span></a>"
        )
    return f'<div class="portal-grid">{"".join(cards)}</div>'


def story_search(edition: dict, section: dict, item: dict) -> str:
    bits = [edition.get("date", ""), section.get("franchise") or "", section.get("heading") or ""]
    bits.append(item.get("headline") or "")
    bits.append(item.get("summary") or "")
    for link in item.get("links") or []:
        if isinstance(link, dict):
            bits.append(link.get("label") or "")
            bits.append(link.get("preview_text") or "")
    return collapse(" ".join(bit for bit in bits if isinstance(bit, str)))


def excerpt(text: str, limit: int = 220) -> str:
    text = collapse(text)
    if len(text) <= limit:
        return text
    clipped = text[: limit - 1]
    if " " in clipped:
        clipped = clipped.rsplit(" ", 1)[0]
    return clipped + "…"


def render_story(edition: dict, section: dict, item: dict, depth: int) -> str:
    meta = meta_for(section.get("franchise") or "Other")
    headline = display_headline(item)
    body = summary_body(headline, item.get("summary")) or collapse(item.get("summary"))
    if body == headline:
        body = ""
    blurb = excerpt(body) if body else ""
    blurb_html = f"<p>{esc(blurb)}</p>" if blurb else ""
    url = href(depth, edition_rel(edition)) + f"#{meta['slug']}"
    return (
        f'<article class="story story-{esc(meta["css"])}" data-franchise="{esc(meta["name"])}" '
        f'data-search="{esc(story_search(edition, section, item))}">'
        f'<a class="story-link" href="{esc(url)}">'
        f'<div class="story-meta"><span aria-hidden="true">{esc(compact_mark(meta))}</span> '
        f'{esc(meta["name"])}</div>'
        f"<h3>{esc(headline)}</h3>{blurb_html}<span class=\"open-chip\">Open letter ↗</span></a></article>"
    )


def collect_stories(edition: dict) -> list[tuple[dict, dict]]:
    found = []
    for section in edition.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for item in section.get("items") or []:
            if isinstance(item, dict) and not is_signoff(item):
                found.append((section, item))
    return found


def render_catchups(editions: list[dict], depth: int) -> str:
    cards = []
    for edition in reversed([item for item in editions if is_catchup(item)]):
        title = collapse(edition.get("title")) if isinstance(edition.get("title"), str) else ""
        if not title:
            title = "Catch-up letter"
        cards.append(
            f'<a class="catchup-card" href="{esc(href(depth, edition_rel(edition)))}">'
            f'<span class="catchup-sticker">Catch-up</span>'
            f"<strong>{esc(title)}</strong>"
            f'<time datetime="{esc(edition["date"])}">{esc(pretty_date(edition["date"]))}</time>'
            f'<span class="open-chip">Open letter ↗</span></a>'
        )
    if not cards:
        return ""
    return f'<h2 class="section-title">Catch-up</h2><div class="catchup-list">{"".join(cards)}</div>'


def render_home(editions: list[dict], counts: dict[str, int]) -> str:
    dailies = [item for item in editions if not is_catchup(item)]
    latest = dailies[-1] if dailies else editions[-1]
    earlier = list(reversed([item for item in dailies if item is not latest]))[:6]
    first = date.fromisoformat(editions[0]["date"])
    last = date.fromisoformat(editions[-1]["date"])
    span = f"{MONTHS[first.month][:3]} {first.day} – {MONTHS[last.month][:3]} {last.day}, {last.year}"
    body = f"""<div class="wrap">
  <div class="zine-top">
    <p class="dialogue"><span class="star" aria-hidden="true">*</span> <span id="mood-line">KayBayZ is filled with news.</span><span class="caret" aria-hidden="true"></span></p>
    <p class="mood-tag">Today's mood: <span id="mood-name">letter day</span></p>
  </div>
  <p class="hello"><strong>{len(editions)} letters</strong> in the zine, {esc(span)}. The newest one is taped open. Spoilers stay outside.</p>
  {render_catchups(editions, 0)}
  {render_letter(latest, 0, permalink=href(0, edition_rel(latest)))}
  <h2 class="section-title">The games</h2>
  {render_portals(counts, 0)}
  <h2 class="section-title">Recent letters</h2>
  {render_recent(earlier, 0)}
  <a class="more-link" href="{esc(href(0, "archive/index.html"))}">Browse every letter</a>
</div>"""
    description = (
        f"KayBayZ keeps every KayBayDaily letter: spoiler-free fan news for Undertale, "
        f"Deltarune, Ace Attorney, Persona, and Genshin Impact. Latest letter: {pretty_date(latest['date'])}."
    )
    return page(
        title="KayBayZ · spoiler-free fan news",
        description=description,
        depth=0,
        canonical=SITE + "/",
        current="home",
        body=body,
    )


def render_edition_page(edition: dict, newer: dict | None, older: dict | None) -> str:
    depth = 2
    pager = ['<nav class="pager" aria-label="Adjacent letters">']
    if older:
        pager.append(
            f'<a href="{esc(href(depth, edition_rel(older)))}">'
            f"<span>Older</span>{esc(short_date(older['date']))}</a>"
        )
    else:
        pager.append("<span></span>")
    if newer:
        pager.append(
            f'<a class="next" href="{esc(href(depth, edition_rel(newer)))}">'
            f"<span>Newer</span>{esc(short_date(newer['date']))}</a>"
        )
    else:
        pager.append("<span></span>")
    pager.append("</nav>")
    body = f"""<div class="wrap">
  <p class="hello"><a href="{esc(href(depth, "index.html"))}">KayBayZ</a> · <a href="{esc(href(depth, "archive/index.html"))}">Archive</a></p>
  {render_letter(edition, depth, permalink=None)}
  {''.join(pager)}
</div>"""
    leads = [headline for _, headline in lead_lines(edition)[:2]]
    description = " · ".join(leads) if leads else pretty_date(edition["date"])
    if len(description) > 180:
        description = description[:177].rsplit(" ", 1)[0] + "…"
    page_title = pretty_date(edition["date"])
    if is_catchup(edition) and isinstance(edition.get("title"), str) and collapse(edition["title"]):
        page_title = collapse(edition["title"])
    return page(
        title=f"{page_title} · KayBayZ",
        description=description,
        depth=depth,
        canonical=f"{SITE}/editions/{edition_slug(edition)}/",
        current="",
        body=body,
    )


def calendar_month(year: int, month: int, by_date: dict[str, dict], latest: str, first: str, last: str) -> str:
    cal = calendar.Calendar(firstweekday=calendar.SUNDAY)
    cells = ['<div class="cal" role="grid" aria-label="' + esc(month_label(year, month)) + '">']
    cells.extend(f'<div class="cal-dow">{day}</div>' for day in WEEKDAYS)
    for week in cal.monthdayscalendar(year, month):
        for day_num in week:
            if day_num == 0:
                cells.append('<div class="cal-pad"></div>')
                continue
            iso = f"{year:04d}-{month:02d}-{day_num:02d}"
            edition = by_date.get(iso)
            if edition:
                classes = ["cal-day", "has-letter"]
                if is_unsent(edition):
                    classes.append("is-draft")
                if iso == latest:
                    classes.append("is-latest")
                label = "Draft letter, the send was lost" if is_unsent(edition) else "Open this letter"
                cells.append(
                    f'<a class="{" ".join(classes)}" data-date="{iso}" href="#day-{iso}" '
                    f'title="{esc(label)}">{day_num}</a>'
                )
            else:
                title = HISTORICAL_GAPS.get(iso)
                classes = ["cal-day"]
                if title:
                    classes.append("is-gap")
                elif iso < first:
                    title = "Before the first letter"
                elif iso > last:
                    title = "After the latest letter"
                else:
                    title = "No letter this day"
                    classes.append("is-gap")
                cells.append(f'<div class="{" ".join(classes)}" title="{esc(title)}">{day_num}</div>')
    cells.append("</div>")
    return "".join(cells)


def editions_by_date(editions: list[dict]) -> dict[str, list[dict]]:
    grouped: dict[str, list[dict]] = {}
    for edition in editions:
        grouped.setdefault(edition["date"], []).append(edition)
    return grouped


def render_archive(editions: list[dict]) -> str:
    grouped = editions_by_date(editions)
    by_date = {}
    for day, items in grouped.items():
        daily = [item for item in items if not is_catchup(item)]
        by_date[day] = daily[0] if daily else items[0]
    first = editions[0]["date"]
    last = editions[-1]["date"]
    start = date.fromisoformat(first)
    end = date.fromisoformat(last)
    months = []
    year, month = start.year, start.month
    while (year, month) <= (end.year, end.month):
        months.append((year, month))
        month += 1
        if month == 13:
            month = 1
            year += 1
    months.reverse()

    jumps = []
    blocks = []
    depth = 1
    total_stories = 0
    for year, month in months:
        iso_prefix = f"{year:04d}-{month:02d}"
        jumps.append(
            f'<a href="#month-{iso_prefix}">{esc(MONTHS[month][:3])}</a>'
        )
        day_keys = sorted(
            (day for day in grouped if day.startswith(iso_prefix + "-")),
            reverse=True,
        )
        groups = []
        for day in day_keys:
            edition_blocks = []
            for edition in grouped[day]:
                stories = collect_stories(edition)
                total_stories += len(stories)
                cards = "".join(render_story(edition, section, item, depth) for section, item in stories)
                draft = '<span class="draft-pill">Draft</span>' if is_unsent(edition) else ""
                catch = '<span class="catchup-sticker">Catch-up</span>' if is_catchup(edition) else ""
                email = ""
                if (EMAIL_DIR / f"{edition['date']}.html").exists():
                    email = (
                        f'<a class="email-link" href="{esc(href(depth, "emails/" + edition["date"] + ".html"))}">'
                        "Original email</a>"
                    )
                label = pretty_date(edition["date"])
                if is_catchup(edition) and isinstance(edition.get("title"), str) and collapse(edition["title"]):
                    label = collapse(edition["title"])
                edition_blocks.append(
                    f'<div class="day-edition">'
                    f'<div class="day-head"><h3><a href="{esc(href(depth, edition_rel(edition)))}">'
                    f"{esc(label)}</a></h3><div>{catch}{draft}{email}</div></div>"
                    f"{cards}</div>"
                )
            groups.append(
                f'<div class="day-group" id="day-{esc(day)}">{"".join(edition_blocks)}</div>'
            )
        gap_note = ""
        if (year, month) == (2026, 10) and any(day not in by_date for day in HISTORICAL_GAPS):
            gap_note = (
                "<p class=\"gap-note\">October 3 is a draft — the send was lost. "
                "October 4–8 the routine was paused, and October 29 was interrupted. "
                "Those days have a quiet square.</p>"
            )
        blocks.append(
            f'<section class="month" id="month-{iso_prefix}">'
            f"<h2>{esc(month_label(year, month))}</h2>"
            f"{calendar_month(year, month, by_date, last, first, last)}"
            f"{gap_note}"
            f"{''.join(groups)}"
            f'<p class="month-empty" hidden>Nothing in this month matches.</p>'
            f"</section>"
        )

    chips = ['<button type="button" data-franchise="all" data-slug="all" aria-pressed="true">All stories</button>']
    for name in FRANCHISE_ORDER:
        meta = FRANCHISES[name]
        chips.append(
            f'<button type="button" data-franchise="{esc(name)}" data-slug="{esc(meta["slug"])}">'
            f'{esc(meta["nav"])}</button>'
        )
    body = f"""<div class="wrap">
  <p class="hello"><strong>The whole nest.</strong> {len(editions)} letters, {total_stories} stories, one calendar. Search headlines and summaries, or filter to a single franchise.</p>
  <div class="filters">
    <label class="search"><span aria-hidden="true">🔍</span>
      <span class="sr-only">Search headlines and summaries</span>
      <input id="q" type="search" placeholder="Search headlines and summaries" autocomplete="off">
    </label>
    <div class="chips" role="group" aria-label="Franchise">{''.join(chips)}</div>
  </div>
  <p id="result-count" class="result-count" aria-live="polite">{total_stories} stories</p>
  <p id="empty" hidden>No stories match that search. Try another franchise, or a shorter word.</p>
  <nav class="month-jumps" aria-label="Months">{''.join(jumps)}</nav>
  <ul class="legend">
    <li><span class="swatch latest"></span> Newest letter</li>
    <li><span class="swatch"></span> A letter</li>
    <li><span class="swatch draft"></span> Draft that may not have been sent</li>
    <li><span class="swatch gap"></span> Quiet day</li>
  </ul>
  {''.join(blocks)}
</div>"""
    return page(
        title="Archive · KayBayZ",
        description="Browse every KayBayDaily letter by month, search headlines and summaries, or filter by Undertale, Deltarune, Ace Attorney, Persona, or Genshin Impact.",
        depth=1,
        canonical=SITE + "/archive/",
        current="archive",
        body=body,
        script=href(1, "js/archive.js"),
    )


def render_franchise(name: str, editions: list[dict]) -> str:
    meta = FRANCHISES[name]
    depth = 2
    grouped: dict[str, list[str]] = {}
    count = 0
    for edition in reversed(editions):
        cards = []
        for section, item in collect_stories(edition):
            if section.get("franchise") != name:
                continue
            cards.append(render_story(edition, section, item, depth))
            count += 1
        if not cards:
            continue
        key = edition["date"][:7]
        grouped.setdefault(key, []).append(
            f'<div class="day-group"><div class="day-head"><h3><a href="{esc(href(depth, edition_rel(edition)))}">'
            f'{esc(pretty_date(edition["date"]))}</a></h3></div>{"".join(cards)}</div>'
        )
    blocks = []
    for key in grouped:
        year, month = key.split("-")
        blocks.append(
            f'<section class="month-block"><h2>{esc(month_label(int(year), int(month)))}</h2>{"".join(grouped[key])}</section>'
        )
    noun = "story" if count == 1 else "stories"
    body = f"""<div class="wrap">
  <header class="franchise-hero hero-{esc(meta["css"])} franchise-{esc(meta["css"])}">
    <p class="kicker">{esc(meta["mark"])} {esc(name)}</p>
    <h1>{esc(name)}</h1>
    <p>{esc(meta["blurb"])}</p>
    <p class="dateline">{count} {noun} across the letters.</p>
  </header>
  <p><a class="more-link" href="{esc(href(depth, "archive/index.html"))}?franchise={esc(meta["slug"])}">Filter the calendar</a></p>
  {''.join(blocks)}
</div>"""
    return page(
        title=f"{name} · KayBayZ",
        description=meta["blurb"],
        depth=depth,
        canonical=f"{SITE}/franchises/{meta['slug']}/",
        current=meta["slug"],
        body=body,
    )


def render_404() -> str:
    # Absolute /KayBayz/ paths: GitHub Pages keeps the missing URL, so relative links would break.
    base = "/KayBayz/"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>That letter flew off · KayBayZ</title>
<meta name="theme-color" content="#120814">
<link rel="icon" href="{base}favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="{FONT_HREF}" rel="stylesheet">
<link rel="stylesheet" href="{base}css/site.css">
</head>
<body>
<div class="scan" aria-hidden="true"></div>
<header class="site-header">
  <div class="wrap">
    <div class="header-row">
      <a class="brand-link" href="{base}">
        <span class="flock" aria-hidden="true"><span class="orb">🦤</span><span class="orb orb-b">🦜</span><span class="orb orb-c">🕊️</span></span>
        <span class="brand-text"><span class="brand-name">KayBayZ</span><span class="brand-sub">fan zine · spoiler-free</span></span>
      </a>
      <p class="spoiler-note">Spoiler-free zone — news, merch, events, and release dates only.</p>
    </div>
  </div>
</header>
<main id="content"><div class="wrap">
  <p class="dialogue"><span class="star" aria-hidden="true">*</span> That page is not in the zine.</p>
  <p class="hello">The letter may have the wrong date, or the birds got distracted.</p>
  <p><a class="more-link" href="{base}">Back to the newest letter</a></p>
  <p><a href="{base}archive/">Browse the archive</a></p>
</div></main>
<footer class="site-footer"><div class="wrap">
  <p class="legal">Unofficial fan news. Not affiliated with Toby Fox, Capcom, or Atlus. All trademarks belong to their owners.</p>
  <p>Preview images belong to their owners and are shown linked to the original source.</p>
  <p><a href="{ISSUES}">Open an issue on the GitHub repo</a>.</p>
</div></footer>
</body>
</html>
"""


def story_count(editions: list[dict]) -> dict[str, int]:
    counts = {name: 0 for name in FRANCHISE_ORDER}
    for edition in editions:
        for section, _item in collect_stories(edition):
            name = section.get("franchise")
            if name in counts:
                counts[name] += 1
    return counts


def publish_emails(src_dir: Path, dest_dir: Path) -> None:
    """Publish the original HTML with a charset when the fragment has none.

    archive/emails/ stays byte-for-byte. Browsers otherwise guess Latin-1 and
    turn the UTF-8 punctuation in those fragments into mojibake.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    marker = b"charset"
    prefix = b'<meta charset="utf-8">\n'
    for src in sorted(src_dir.glob("*.html")):
        raw = src.read_bytes()
        head = raw[:1200].lower()
        if marker in head:
            (dest_dir / src.name).write_bytes(raw)
        else:
            (dest_dir / src.name).write_bytes(prefix + raw)


def write_sitemap(editions: list[dict]) -> None:
    urls = [SITE + "/", SITE + "/archive/"]
    for meta in FRANCHISES.values():
        urls.append(f"{SITE}/franchises/{meta['slug']}/")
    for edition in editions:
        urls.append(f"{SITE}/editions/{edition_slug(edition)}/")
    body = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls:
        body.append(f"<url><loc>{esc(url)}</loc></url>")
    body.append("</urlset>")
    (OUT / "sitemap.xml").write_text("\n".join(body) + "\n", encoding="utf-8")
    (OUT / "robots.txt").write_text(
        "User-agent: *\nAllow: /\n\nSitemap: " + SITE + "/sitemap.xml\n",
        encoding="utf-8",
    )


def self_test() -> None:
    assert first_sentence("It's concert day in Newark! The show is tonight.") == "It's concert day in Newark!"
    assert first_sentence("burgundy & cream · courtroom vibes") == "burgundy & cream · courtroom vibes"
    assert display_headline({"headline": None, "summary": "Hello there. More text follows."}) == "Hello there."
    assert display_headline({"headline": "Real title", "summary": "Body."}) == "Real title"
    assert summary_body("Hello there.", "Hello there. More text follows.") == "More text follows."
    assert safe_url("javascript:alert(1)") is None
    assert safe_url("https://x.com/a") == "https://x.com/a"
    assert link_kind("https://youtu.be/abc") == "youtube"
    assert link_kind("https://x.com/Undertale") == "x"
    assert youtube_id("https://youtu.be/IiK7fCz6mu4") == "IiK7fCz6mu4"
    assert youtube_id("https://www.youtube.com/watch?v=M269YjGSuNc") == "M269YjGSuNc"
    assert youtube_thumb("https://youtu.be/IiK7fCz6mu4") == "https://i.ytimg.com/vi/IiK7fCz6mu4/hqdefault.jpg"
    assert "Genshin Impact" in FRANCHISES
    plain = {"date": "2026-12-10", "sections": []}
    assert finalize_edition(plain, "2026-12-10") == []
    assert plain["_slug"] == "2026-12-10"
    catch = {"date": "2026-12-10", "kind": "catchup", "sections": []}
    assert finalize_edition(catch, "genshin-catchup") == []
    assert catch["_slug"] == "genshin-catchup"
    named = {"date": "2026-12-10", "kind": "catchup", "slug": "genshin-catchup", "sections": []}
    assert finalize_edition(named, "2026-12-10") == []
    assert named["_slug"] == "genshin-catchup"
    bad = {"date": "2026-12-10", "kind": "weekly", "sections": []}
    assert any("kind" in message for message in finalize_edition(bad, "2026-12-10"))
    cleaned = clean_intro(
        "ACE ATTORNEY PERSONA DELTARUNE UNDERTALE FOOTER Happy Saturday! The café is open."
    )
    assert cleaned.startswith("Happy Saturday!"), cleaned
    sample = json.loads((DIGEST_DIR / "2026-11-07.json").read_text(encoding="utf-8"))
    undertale = sample["sections"][0]["items"][0]
    headline = display_headline(undertale)
    assert "concert day" in headline.lower(), headline
    assert not headline.endswith("…"), headline


def verify(editions: list[dict]) -> None:
    errors = []
    home = (OUT / "index.html").read_text(encoding="utf-8")
    latest = editions[-1]["date"]
    if latest not in home:
        errors.append("home is missing the latest date")
    legal = "Unofficial fan news. Not affiliated with Toby Fox, Capcom, or Atlus. All trademarks belong to their owners."
    if legal not in home:
        errors.append("home is missing the legal footer")
    if "Spoiler-free zone" not in home:
        errors.append("home is missing the spoiler note")
    nov7 = (OUT / "editions" / "2026-11-07" / "index.html").read_text(encoding="utf-8")
    if "concert day" not in nov7.lower():
        errors.append("Nov 7 page did not derive a headline from the summary")
    oct3 = (OUT / "editions" / "2026-10-03" / "index.html").read_text(encoding="utf-8")
    if "send was lost" not in oct3:
        errors.append("Oct 3 page is missing the draft note")
    archive = (OUT / "archive" / "index.html").read_text(encoding="utf-8")
    for edition in editions:
        if edition["date"] not in archive:
            errors.append(f"archive missing {edition['date']}")
        page_path = OUT / "editions" / edition_slug(edition) / "index.html"
        if not page_path.exists():
            errors.append(f"missing edition page {edition['date']}")
        email_src = EMAIL_DIR / f"{edition['date']}.html"
        if email_src.exists() and not (OUT / "archive" / "emails" / f"{edition['date']}.html").exists():
            errors.append(f"missing published email {edition['date']}")
    for name, meta in FRANCHISES.items():
        path = OUT / "franchises" / meta["slug"] / "index.html"
        if not path.exists():
            errors.append(f"missing franchise page {name}")
    private_markers = ("bandorifan", "gmail_message_id", "bryantimmins")
    for path in OUT.rglob("*.html"):
        if "archive/emails" in path.as_posix():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        lowered = text.lower()
        for tag in re.findall(r"<img\b[^>]*>", text, flags=re.IGNORECASE):
            if 'loading="lazy"' not in tag or 'referrerpolicy="no-referrer"' not in tag or "alt=" not in tag:
                errors.append(f"img missing lazy/referrer/alt in {path}")
            if not re.search(r"""\ssrc=["']https?://""", tag):
                errors.append(f"preview image is not a remote http(s) URL in {path}")
        if "javascript:" in lowered:
            errors.append(f"javascript url in {path}")
        for marker in private_markers:
            if marker in lowered:
                errors.append(f"{path} contains {marker}")
        for tag in re.findall(r"<script\b[^>]*>", text, flags=re.IGNORECASE):
            if "site.js" in tag or "archive.js" in tag:
                continue
            errors.append(f"unexpected script in {path}: {tag}")
    if not (OUT / "css" / "site.css").exists() or not (OUT / "js" / "archive.js").exists():
        errors.append("assets were not copied")
    if not (OUT / "favicon.svg").exists() or not (OUT / ".nojekyll").exists():
        errors.append("favicon or .nojekyll missing")
    if errors:
        print("\n".join(errors), file=sys.stderr)
        sys.exit(1)


def build() -> None:
    self_test()
    editions = load_editions()
    refresh_previews(editions)
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    counts = story_count(editions)
    (OUT / "index.html").write_text(render_home(editions, counts), encoding="utf-8")
    for index, edition in enumerate(editions):
        older = editions[index - 1] if index else None
        newer = editions[index + 1] if index + 1 < len(editions) else None
        folder = OUT / "editions" / edition_slug(edition)
        folder.mkdir(parents=True)
        (folder / "index.html").write_text(render_edition_page(edition, newer, older), encoding="utf-8")
    archive_dir = OUT / "archive"
    archive_dir.mkdir()
    (archive_dir / "index.html").write_text(render_archive(editions), encoding="utf-8")
    if EMAIL_DIR.exists():
        publish_emails(EMAIL_DIR, archive_dir / "emails")
    for name in FRANCHISE_ORDER:
        meta = FRANCHISES[name]
        folder = OUT / "franchises" / meta["slug"]
        folder.mkdir(parents=True)
        (folder / "index.html").write_text(render_franchise(name, editions), encoding="utf-8")
    (OUT / "404.html").write_text(render_404(), encoding="utf-8")
    write_sitemap(editions)
    shutil.copytree(ASSET_DIR / "css", OUT / "css")
    shutil.copytree(ASSET_DIR / "js", OUT / "js")
    if not (OUT / "js" / "site.js").exists():
        sys.exit("site.js was not copied")
    shutil.copy(ASSET_DIR / "favicon.svg", OUT / "favicon.svg")
    (OUT / ".nojekyll").write_text("", encoding="utf-8")
    verify(editions)
    stories = sum(story_count(editions).values())
    images = LINK_STATS["youtube"] + LINK_STATS["og"]
    fallbacks = LINK_STATS["x"] + LINK_STATS["plain"]
    print(f"Built {len(editions)} editions, {stories} stories → {OUT}")
    print(
        "Link cards: "
        f"{images} with preview images "
        f"({LINK_STATS['youtube']} YouTube, {LINK_STATS['og']} og:image), "
        f"{fallbacks} without "
        f"({LINK_STATS['x']} X text cards, {LINK_STATS['plain']} other)"
    )


if __name__ == "__main__":
    build()
