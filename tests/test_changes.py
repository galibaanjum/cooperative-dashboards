"""The change flow: every edit is recorded, applied or held by policy, and can be undone."""
import json

import pytest
from conftest import NRPN, OTHER, OWNER

from nursery import changes, db


def edit(c, field, old, new, entity="nursery", eid=NRPN, **kw):
    return c.post("/api/changes", json=dict(entity_type=entity, entity_id=eid, field=field, old_value=old, new_value=new, **kw))


def lead(client):
    return client("lead@example.org", "member", {NRPN: "coordinator"}, name="Lee Lead")


def test_lead_edit_applies_and_admin_can_undo(client):
    c = lead(client)
    n = c.get(f"/api/nurseries/{NRPN}").json()
    assert n["can"]["nursery.description"] == "notify" and n["can"]["appointment.*create"] == "approve"
    old = n["description"]
    r = edit(c, "description", old, "Uniform regional test of hard winter wheat lines.")
    assert r.status_code == 200 and r.json()["change"]["status"] == "applied"
    assert edit(c, "description", old, "x").status_code == 409  # stale: the value changed since the editor loaded it
    assert edit(c, "website_url", "", "not a url").status_code == 422
    admin = client(OWNER)
    [review] = admin.get("/api/changes?needs_review=1").json()
    assert review["field"] == "description" and review["actor_name"] == "Lee Lead"
    assert admin.post(f"/api/changes/{review['id']}/undo", json={}).status_code == 200
    assert admin.get(f"/api/nurseries/{NRPN}").json()["description"] == old
    assert admin.post(f"/api/changes/{review['id']}/undo", json={}).status_code == 409
    assert admin.get("/api/changes?needs_review=1").json() == []


def test_edits_outside_your_nurseries_are_refused(client):
    c = lead(client)
    old = c.get(f"/api/nurseries/{OTHER}").json()["description"]
    assert edit(c, "description", old, "changed", eid=OTHER).status_code == 403
    viewer = client("viewer@example.org", "viewer")
    assert edit(viewer, "description", old, "changed", eid=OTHER).status_code == 403
    assert viewer.get(f"/api/nurseries/{OTHER}").json()["can"] == {}
    assert viewer.get("/api/changes").status_code == 403
    assert client().get(f"/api/nurseries/{NRPN}").json()["can"] == {}


def test_team_member_edits_wait_for_their_coordinator(client):
    member = client("coop@example.org", "member", {NRPN: "cooperator"})
    old = member.get(f"/api/nurseries/{NRPN}").json()["description"]
    cid = edit(member, "description", old, "Grown at six sites.").json()["change"]["id"]
    assert client().get(f"/api/nurseries/{NRPN}").json()["description"] == old
    c = lead(client)
    [pending] = [x for x in c.get("/api/changes?status=pending").json() if x["id"] == cid]
    assert pending["can_decide"]
    assert c.post(f"/api/changes/{cid}/approve", json={}).status_code == 200
    assert client().get(f"/api/nurseries/{NRPN}").json()["description"] == "Grown at six sites."


def test_new_coordinator_waits_for_an_admin(client):
    c = lead(client)
    r = c.post("/api/changes", json=dict(entity_type="appointment", field="*create", note="took over in 2026", new_value=dict(
        nursery_id=NRPN, name="Pat Example", institution="Example State University", role_kind="coordinator", period_label="2026–")))
    assert r.status_code == 200 and r.json()["change"]["status"] == "pending"
    cid = r.json()["change"]["id"]
    assert c.post(f"/api/changes/{cid}/approve", json={}).status_code == 403
    assert "Pat Example" not in json.dumps(c.get(f"/api/nurseries/{NRPN}").json()["roles"])
    admin = client(OWNER)
    assert admin.post(f"/api/changes/{cid}/approve", json={"note": "checked with T3"}).status_code == 200
    assert any(x["display_name"] == "Pat Example" for x in admin.get(f"/api/nurseries/{NRPN}").json()["roles"])
    assert admin.post(f"/api/changes/{cid}/approve", json={}).status_code == 409
    assert admin.post(f"/api/changes/{cid}/undo", json={}).status_code == 200
    assert "Pat Example" not in json.dumps(admin.get(f"/api/nurseries/{NRPN}").json()["roles"])


def test_rejected_change_is_kept_but_not_applied(client):
    c = lead(client)
    old = c.get(f"/api/nurseries/{NRPN}").json()["display_name"]
    cid = edit(c, "display_name", old, "NRPN renamed").json()["change"]["id"]
    admin = client(OWNER)
    assert admin.post(f"/api/changes/{cid}/reject", json={"note": "name is official"}).status_code == 200
    assert admin.get(f"/api/nurseries/{NRPN}").json()["display_name"] == old
    assert admin.get("/api/changes?status=rejected").json()[0]["decision_note"] == "name is official"


def test_confirm_sets_last_verified_and_next_check(client):
    c = lead(client)
    assert c.get(f"/api/nurseries/{NRPN}").json()["verified"]["last"] == ""
    assert edit(c, "*verified", None, None).status_code == 200
    v = c.get(f"/api/nurseries/{NRPN}").json()["verified"]
    assert v["last"] and v["next_check"] > v["last"][:10]
    assert next(n for n in c.get("/api/nurseries").json() if n["id"] == NRPN)["verified_at"] == v["last"]


def test_calendar_and_cooperators(client):
    c = lead(client)
    before = c.get(f"/api/nurseries/{NRPN}").json()["calendar"]
    assert before["template"] == []  # no planting season recorded, so no typical schedule
    assert edit(c, "planting", "", "fall").status_code == 200
    r = c.post("/api/changes", json=dict(entity_type="event", field="*create", new_value=dict(
        nursery_id=NRPN, event_type="seed_sent", month_start=9, month_end=9, detail="Sep 1")))
    assert r.status_code == 200
    cal = c.get(f"/api/nurseries/{NRPN}").json()["calendar"]
    assert len(cal["events"]) == len(before["events"]) + 1
    assert cal["template"] and not {e["event_type"] for e in cal["events"]} & {t["event_type"] for t in cal["template"]}
    bad = c.post("/api/changes", json=dict(entity_type="event", field="*create", new_value=dict(
        nursery_id=NRPN, event_type="made_up", month_start=13, month_end=8, detail="")))
    assert bad.status_code == 422
    r = c.post("/api/changes", json=dict(entity_type="cooperator", field="*create", new_value=dict(
        nursery_id=NRPN, name="Sam Grower", institution="Example Station", location="Lincoln, NE", email="sam@example.org")))
    [coop] = c.get(f"/api/nurseries/{NRPN}").json()["cooperators"]
    assert coop["name"] == "Sam Grower"
    assert edit(c, "active", 1, 0, entity="cooperator", eid=coop["id"]).status_code == 200
    assert c.get(f"/api/nurseries/{NRPN}").json()["cooperators"] == []


def test_contacts_can_be_added_corrected_and_removed(client):
    admin = client(OWNER)
    n = admin.get(f"/api/nurseries/{NRPN}").json()
    person = n["roles"][0]["person_id"]
    r = admin.post("/api/changes", json=dict(entity_type="contact", field="*create", nursery_id=NRPN,
                                             new_value=dict(nursery_id=NRPN, person_id=person, kind="phone", value="402-555-0100")))
    assert r.status_code == 200
    phone = next(x for x in admin.get(f"/api/people/{person}").json()["contacts"] if x["kind"] == "phone")
    assert edit(admin, "value", "402-555-0100", "402-555-0199", entity="contact", eid=phone["id"], nursery_id=NRPN).status_code == 200
    assert edit(admin, "active", 1, 0, entity="contact", eid=phone["id"], nursery_id=NRPN).status_code == 200
    assert all(x["kind"] != "phone" for x in client().get(f"/api/people/{person}").json()["contacts"])
    bad = dict(nursery_id=NRPN, person_id=person, kind="email", value="not an email")
    assert admin.post("/api/changes", json=dict(entity_type="contact", field="*create", new_value=bad)).status_code == 422
    elsewhere = dict(nursery_id="nursery-21", person_id=person, kind="phone", value="1")
    assert admin.post("/api/changes", json=dict(entity_type="contact", field="*create", new_value=elsewhere)).status_code == 404


def test_a_later_change_blocks_undoing_an_earlier_one(client, raw):
    admin = client(OWNER)
    start = raw.execute("select count(*) from changes").fetchone()[0]
    a = edit(admin, "planting", "", "fall").json()["change"]["id"]
    b = edit(admin, "planting", "fall", "spring").json()["change"]["id"]
    assert admin.post(f"/api/changes/{a}/undo", json={}).status_code == 409
    assert admin.post(f"/api/changes/{b}/undo", json={}).status_code == 200
    assert admin.post(f"/api/changes/{a}/undo", json={}).status_code == 200
    assert admin.get(f"/api/nurseries/{NRPN}").json()["planting"] == ""
    assert raw.execute("select count(*) from changes").fetchone()[0] == start + 4  # history only grows
    assert raw.execute("select count(*) from field_provenance where entity_id=? and field='planting'", (NRPN,)).fetchone()[0] == 0


def test_automatic_checks_follow_policy(database):
    system = dict(id="system:t3-watch", role="system", memberships={})
    with db.connect(write=True) as con:
        t = db.one(con, "select * from t3_folder_summary where nursery_id=?", NRPN)
        eid = f"{NRPN}:{t['crop']}:{t['folder_id']}"
        assert changes.submit(con, system, "t3_folder", eid, "study_count", t["study_count"], t["study_count"] + 3, source="test")["status"] == "applied"
        assert changes.submit(con, system, "t3_folder", eid, "folder_name", t["folder_name"], "Renamed", source="test")["status"] == "pending"
        with pytest.raises(changes.Forbidden):
            changes.submit(con, system, "nursery", NRPN, "description", "", "x")
