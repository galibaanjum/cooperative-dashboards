"""Builds the read-only public site (GitHub Pages) from the snapshot.

It loads data/directory.json into a temporary database, asks the real app for every public API response, and saves
each one as a JSON file next to the same front end. The page notices it's running static and reads those files, so
the public site and the app always look and behave the same.
"""
import json
import os
import shutil
import tempfile
from pathlib import Path

from .config import PACKAGE, SNAPSHOT
from .db import migrate, now
from .snapshot import load


def build(out, snapshot=SNAPSHOT):
    """Build the site into out (replacing it) from a temporary database loaded from snapshot. Returns the page count."""
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp) / "site.sqlite"
        migrate(db)
        load(Path(snapshot), db)
        saved = {k: os.environ.get(k) for k in ("DATABASE_PATH", "REQUIRE_LOGIN")}
        os.environ.update(DATABASE_PATH=str(db), REQUIRE_LOGIN="0")
        try:
            pages = _render(out)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
    (out / "static").mkdir()
    for name in ("app.js", "style.css"):
        shutil.copy(PACKAGE / "static" / name, out / "static" / name)
    index = (PACKAGE / "static" / "index.html").read_text()
    (out / "index.html").write_text(index.replace("<head>", "<head>\n<script>window.STATIC_SITE = true;</script>", 1))
    (out / ".nojekyll").write_text("")
    return pages


def _render(out):
    """Request every public API response from the app and save each one as JSON under out/api."""
    from fastapi.testclient import TestClient
    from .web import app
    client = TestClient(app)

    def save(path):
        r = client.get(path)
        r.raise_for_status()
        target = out / (path.lstrip("/") + ".json")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(r.json(), ensure_ascii=False))
        return r.json()

    (out / "api").mkdir(parents=True)
    (out / "api" / "site.json").write_text(json.dumps({"built_at": now()}))
    save("/api/me")
    save("/api/summary")
    nurseries = save("/api/nurseries")
    people = save("/api/people")
    linked = {p["id"] for p in people}
    for n in nurseries:
        linked |= {r["person_id"] for r in save(f"/api/nurseries/{n['id']}")["roles"]}
    for pid in sorted(linked):
        save(f"/api/people/{pid}")
    return 5 + len(nurseries) + len(linked)
