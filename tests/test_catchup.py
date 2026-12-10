#!/usr/bin/env python3
"""Catch-up permalinks and the Genshin theme. The fixture is not a published edition."""

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("kaybay_build", ROOT / "scripts" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def load_fixture():
    data = json.loads((ROOT / "tests" / "fixtures" / "genshin-catchup.json").read_text(encoding="utf-8"))
    errors = build.finalize_edition(data, "genshin-catchup")
    assert errors == [], errors
    assert data["_slug"] == "genshin-catchup"
    assert build.is_catchup(data)
    return data


def test_slug_rules():
    dated = {"date": "2026-12-10", "kind": "catchup", "sections": []}
    assert build.finalize_edition(dated, "2026-12-10") == []
    assert dated["_slug"] == "2026-12-10"

    named = {"date": "2026-12-10", "kind": "catchup", "slug": "genshin-catchup", "sections": []}
    assert build.finalize_edition(named, "2026-12-10") == []
    assert named["_slug"] == "genshin-catchup"

    mismatch = {"date": "2026-12-10", "kind": "catchup", "slug": "other-slug", "sections": []}
    assert any("slug must match" in message for message in build.finalize_edition(mismatch, "genshin-catchup"))

    weekly = {"date": "2026-12-10", "kind": "weekly", "sections": []}
    assert any("kind" in message for message in build.finalize_edition(weekly, "2026-12-10"))

    daily_name = {"date": "2026-12-11", "sections": []}
    assert any("YYYY-MM-DD" in message for message in build.finalize_edition(daily_name, "not-a-date"))


def test_render():
    edition = load_fixture()
    letter = build.render_letter(edition, 0, permalink=None)
    assert "Catch-up" in letter
    assert "franchise-genshin" in letter
    assert "gem-anemo" in letter and "gem-cryo" in letter
    assert "Genshin Impact catch-up" in letter
    assert "The sky opens a fifth corner" in letter

    home = build.render_catchups([edition], 0)
    assert 'href="editions/genshin-catchup/index.html"' in home
    assert "catchup-card" in home
    assert "Catch-up" in home

    page = build.render_edition_page(edition, None, None)
    assert "https://btzona.github.io/KayBayz/editions/genshin-catchup/" in page
    assert "franchise-genshin" in page


if __name__ == "__main__":
    test_slug_rules()
    test_render()
    print("catch-up tests ok")
    sys.exit(0)
