"""Help > Documentation opens the published user guide."""

import re
from pathlib import Path

from hoi4cm.ui import menubar

ROOT = Path(__file__).resolve().parents[1]


def test_open_documentation_opens_the_docs_url(monkeypatch):
    opened = []
    monkeypatch.setattr(menubar, "open_external", opened.append)

    menubar.open_documentation()

    assert opened == [menubar.DOCS_URL]


def test_open_documentation_shows_the_url_when_no_browser_starts(monkeypatch):
    reported = []

    def no_browser(url):
        raise FileNotFoundError("xdg-open")

    monkeypatch.setattr(menubar, "open_external", no_browser)
    monkeypatch.setattr(
        menubar, "report_error", lambda msg, exc: reported.append((msg, exc))
    )

    menubar.open_documentation()

    assert len(reported) == 1
    message, error = reported[0]
    assert menubar.DOCS_URL in message
    assert isinstance(error, FileNotFoundError)


def test_docs_url_is_where_the_site_is_published():
    config = (ROOT / "site" / "astro.config.mjs").read_text(encoding="utf-8")
    site = re.search(r'^\s*site: "([^"]+)"', config, re.MULTILINE)
    base = re.search(r'^\s*base: "([^"]+)"', config, re.MULTILINE)
    assert site is not None and base is not None

    assert menubar.DOCS_URL == f"{site.group(1)}{base.group(1)}/"
