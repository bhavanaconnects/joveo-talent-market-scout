"""A logo file must really be the image type its extension claims."""
import re
from pathlib import Path

import scout.web as web

STATIC = Path(web.__file__).parent / "static"
PNG = b"\x89PNG\r\n\x1a\n"


def test_logo_files_match_their_extension():
    logos = sorted(STATIC.glob("joveo-logo.*"))
    assert logos, "the app loader expects static/joveo-logo.png"
    for path in logos:
        data = path.read_bytes()
        if path.suffix == ".png":
            assert data.startswith(PNG), f"{path.name} is not a PNG"
        elif path.suffix == ".svg":
            assert b"<svg" in data[:1000], f"{path.name} is not SVG text"
        else:
            raise AssertionError(f"unexpected logo type: {path.name}")


def test_app_loader_only_requests_existing_logo_files():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    lines = [line for line in js.splitlines() if "for (const file of" in line]
    assert lines, "app.js no longer has the logo loader"
    names = re.findall(r"'([^']+)'", lines[0])
    assert names and all((STATIC / n).exists() for n in names), names
