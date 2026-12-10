# KayBayZ 🦤🦜🕊️

KayBayZ is the nest for **KayBayDaily**, a daily spoiler-free fan-news digest covering Undertale, Deltarune, Ace Attorney, and Persona.

Each edition is one JSON file. A small Python script turns those files into a static website, and GitHub Actions publishes the site to GitHub Pages. Adding a day means committing one JSON file.

**Live site:** https://btzona.github.io/KayBayz/

## Add an edition

1. Create `data/digests/YYYY-MM-DD.json` in the schema below. The filename and the `date` field use the same day.
2. Optionally add the original email at `archive/emails/YYYY-MM-DD.html`. The edition page links to that file as a fallback view.
3. Commit both files and push to `main`.
4. The [Pages workflow](.github/workflows/pages.yml) runs `python3 scripts/build.py` and deploys the site. The HTML is generated; it is not edited by hand.

Preview on your own machine:

```bash
python3 scripts/build.py
python3 -m http.server -d _site
```

Open http://127.0.0.1:8000/ . The `_site/` folder is gitignored.

## Edition schema

Path: `data/digests/YYYY-MM-DD.json`

```json
{
  "date": "2026-12-09",
  "subject": "KayBayDaily 🦤🦜🕊️ — Wed Dec 9, 2026",
  "title": "KayBayDaily 🦤🦜🕊️",
  "dateline": "Wednesday, Dec 9, 2026 — your cozy spoiler-free fan digest",
  "intro": "Optional opening paragraph. Use null when the letter has none.",
  "source": "gmail_sent",
  "sections": [
    {
      "franchise": "Undertale",
      "heading": "♥ Undertale",
      "items": [
        {
          "headline": "Fan-made 3DS port (unofficial)",
          "summary": "A short spoiler-free summary. Plain text.",
          "links": [
            {
              "label": "Read more: 80.lv →",
              "url": "https://80.lv/articles/example",
              "original_url": "https://www.google.com/url?q=https://80.lv/articles/example",
              "preview_text": "Optional caption quoted from the linked post.",
              "has_preview_image": false,
              "image": null
            }
          ]
        }
      ]
    }
  ],
  "footer": [
    "Strictly spoiler-free: announcements, merch, events and release news only."
  ]
}
```

Required:

| Field | Notes |
| --- | --- |
| `date` | `YYYY-MM-DD`. Must match the filename for a daily letter. |
| `sections` | Non-empty array. One object per franchise block, in the order they should appear. |
| `sections[].franchise` | `Undertale`, `Deltarune`, `Ace Attorney`, `Persona`, or `Genshin Impact`. |
| `sections[].items` | Array of stories. May be empty. |
| `items[].headline` | String or `null`. A null headline uses the first sentence of `summary`. |
| `items[].summary` | String. May be empty when the headline stands alone. |
| `items[].links` | Array. May be empty. |
| `links[].url` | `http` or `https` URL. This is the link the site uses. |

Optional, and preserved when you include them:

| Field | Notes |
| --- | --- |
| `subject`, `title`, `dateline`, `intro` | Shown on the letter. `intro` may be `null`. On a catch-up, `title` becomes the page heading. |
| `kind` | Set to `"catchup"` for a backfill edition. Leave it off for a normal daily letter. |
| `slug` | Permalink segment under `/editions/`. Lowercase words and dashes. If omitted, a daily file uses its date. A catch-up file that is not named `YYYY-MM-DD.json` uses its filename, so it does not replace that day's letter. |
| `footer` | Array of closing lines, or one string. |
| `links[].label` | Card title. A leading `▶` or `Read more:` is tidied. |
| `links[].original_url` | Kept for the archive. The site links to `url`, so Gmail `google.com/url?q=` wrappers stay out of the pages. |
| `links[].preview_text` | Quoted caption under an X or YouTube card. |
| `links[].has_preview_image` | When true, the card says the original post includes a picture. |
| `links[].image` | Stored only. The site leaves remote preview images unloaded so pages stay free of official art and screenshots. |
| `source` | `gmail_sent` for a delivered letter. `local_artifact_unsent` shows a draft banner (used for October 3). |
| `sample` | Boolean. |
| `sent_at_utc`, `sent_at_pacific`, `to`, `gmail_message_id`, `gmail_thread_id`, `parse_notes` | Archive metadata. The generator keeps them in the JSON and leaves them off the public pages. |

`data/index.json` is the original export manifest from December 9, 2026. The generator reads `data/digests/*.json` directly, so a new edition does not require an index edit.

## What's already here

The import covers September 24 through December 9, 2026: 71 editions.

- October 3 is a local draft. The send was lost, so it may never have arrived. The calendar marks it with a dashed gold square.
- October 4–8 have no edition. The routine was paused after that lost send.
- October 29 has no edition. That day's run was interrupted.
- A handful of items have `"headline": null` (September 29, October 1–3, November 6–7, December 8). The page uses the first sentence of the summary.
- Preview captions sometimes sit on `preview_text` and sometimes remain at the end of `summary`. Both show up.
- November 25 stored some captions in `url` and the real address in `label`. The file is unchanged. The generator uses whichever field is an `http(s)` URL.
- `archive/emails/` holds the original HTML for every edition, including the October 3 draft. Those files are the export, unchanged. The published copies under the site add `<meta charset="utf-8">` when a fragment has no charset, so punctuation and emoji stay readable. `archive/EXPORT-NOTES.txt` is the export's own note about parse quirks.

## Look

The pages are a dark pixel fan-zine: Press Start 2P and Pixelify Sans for the loud bits, Atkinson Hyperlegible for reading, chunky CSS borders, washi-tape scraps, and a dialogue-box line. Each franchise has its own mini-theme made of CSS and Unicode (yellow stars, card suits, a NEWS! shout, a red date block). No game logos, sprites, or ripped fonts.

## Preview images

Link cards hotlink a preview. They are not downloaded into this repo.

- YouTube links use `https://i.ytimg.com/vi/<id>/hqdefault.jpg`.
- Other pages use the destination's `og:image` or `twitter:image`, found at build time and remembered in `data/previews.json` so the next build does not fetch them again.
- X posts stay text cards with the digest's `preview_text` and an X button. X blocks casual image scraping, and the cards do not load X's embed scripts.

A broken image falls back to a colored block. The caption says which site the picture came from. Commit `data/previews.json` after adding an edition so the cache travels with the JSON.

## Pages

The workflow `.github/workflows/pages.yml` builds `_site/` on every push to `main` and deploys it with `actions/deploy-pages`.

If the first run cannot create the Pages site, turn it on once:

**Settings → Pages → Build and deployment → Source → GitHub Actions**

Then re-run **Deploy GitHub Pages** from the Actions tab. The site address is https://btzona.github.io/KayBayz/ .

## Design notes

The pages are original: the 🦤🦜🕊️ flock, CSS shapes, and a color for each franchise (heart, star, a plain-text Objection! badge, moon). Fraunces and Nunito come from Google Fonts under the SIL Open Font License. The site uses no game logos, sprites, screenshots, character art, ripped fonts, music, or fan art.

Footer on every page: "Unofficial fan news. Not affiliated with Toby Fox, Capcom, or Atlus. All trademarks belong to their owners."
