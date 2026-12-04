"""The directory snapshot (data/directory.json) and the static public site built from it."""
import json

import pytest

from nursery import db
from nursery.config import SNAPSHOT
from nursery.site import build
from nursery.snapshot import export, load


def test_snapshot_round_trips_exactly(database, tmp_path):
    out = tmp_path / "directory.json"
    export(out)
    assert out.read_text() == SNAPSHOT.read_text()


def test_snapshot_holds_the_directory_and_nothing_about_accounts():
    data = json.loads(SNAPSHOT.read_text())
    assert data["format"] == 1
    assert not set(data["tables"]) & {"users", "memberships", "sessions", "login_tokens", "access_requests", "changes"}
    assert all(r["change_id"] is None for r in data["tables"]["field_provenance"])


def test_snapshot_loads_only_into_an_empty_database(database):
    with pytest.raises(RuntimeError):
        load(SNAPSHOT, database)


def test_public_site_matches_the_public_view(database, tmp_path, client):
    out = tmp_path / "site"
    build(out)
    index = (out / "index.html").read_text()
    assert "window.STATIC_SITE = true" in index and 'src="static/app.js"' in index
    assert json.loads((out / "api" / "me.json").read_text())["user"] is None
    public = client()
    assert json.loads((out / "api" / "nurseries.json").read_text()) == public.get("/api/nurseries").json()
    for n in public.get("/api/nurseries").json():
        assert (out / "api" / "nurseries" / f"{n['id']}.json").exists()
    people = json.loads((out / "api" / "people.json").read_text())
    assert people == public.get("/api/people").json() and all(p["origin"] != "research_candidate" for p in people)
    assert not (out / "api" / "review.json").exists() and not (out / "api" / "changes.json").exists()
