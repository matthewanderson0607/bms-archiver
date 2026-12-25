#!/usr/bin/env python3
"""Mark the CSS and JavaScript links in the pages with a hash of each file.

Browsers keep these files for a while. A new address after each change stops a page
from running with an old script. Run this after changing anything in css/ or js/.
"""
import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_LINK = re.compile(r'((?:href|src)=")((?:css|js)/[\w.-]+)(?:\?v=\w*)?(")')


def stamped(page):
    """Return the text of a page with up-to-date links."""
    def link(found):
        digest = hashlib.sha256((ROOT / found[2]).read_bytes()).hexdigest()[:8]
        return f"{found[1]}{found[2]}?v={digest}{found[3]}"
    return _LINK.sub(link, page.read_text("utf-8"))


def main():
    for page in sorted(ROOT.glob("*.html")):
        text = stamped(page)
        if text != page.read_text("utf-8"):
            page.write_text(text, "utf-8")
            print(f"{page.name} updated")


if __name__ == "__main__":
    main()
