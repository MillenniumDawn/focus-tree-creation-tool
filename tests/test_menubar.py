"""Help > Documentation opens the published user guide."""

import re
from pathlib import Path

from hoi4cm.ui import menubar

ROOT = Path(__file__).resolve().parents[1]


def test_open_documentation_opens_the_docs_url(monkeypatch):
    opened = []
    monkeypatch.setattr(menubar.webbrowser, "open", opened.append)

    menubar.open_documentation()

    assert opened == [menubar.DOCS_URL]


def test_docs_url_is_where_the_site_is_published():
    config = (ROOT / "site" / "astro.config.mjs").read_text(encoding="utf-8")
    site = re.search(r'^\s*site: "([^"]+)"', config, re.MULTILINE)
    base = re.search(r'^\s*base: "([^"]+)"', config, re.MULTILINE)
    assert site is not None and base is not None

    assert menubar.DOCS_URL == f"{site.group(1)}{base.group(1)}/"
