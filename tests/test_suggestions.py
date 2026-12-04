"""Corrections suggested by visitors: the public form, the email to CORRECTIONS_EMAIL, and handling by admins."""
from conftest import NRPN, OWNER


def suggest(c, **over):
    body = dict(nursery_id=NRPN, name="Pat Example", email="Pat@Example.org", message="The website moved to example.org/nrpn")
    return c.post("/api/suggestions", json={**body, **over})


def test_anyone_can_suggest_and_the_maintainer_is_emailed(client, mailbox, raw):
    r = suggest(client())
    assert r.status_code == 200 and "Thank you" in r.json()["message"]
    row = raw.execute("select name, email, status from suggestions").fetchone()
    assert tuple(row) == ("Pat Example", "pat@example.org", "open")
    [sent] = mailbox
    assert sent["to"] == "ga324@cornell.edu" and "Northern Regional Performance Nursery" in sent["subject"]
    assert "example.org/nrpn" in sent["body"]


def test_bad_suggestions_are_refused(client, mailbox):
    c = client()
    assert suggest(c, message=" ").status_code == 422
    assert suggest(c, email="not-an-address").status_code == 422
    assert suggest(c, name="x" * 201).status_code == 422
    assert suggest(c, nursery_id="nursery-0").status_code == 404
    assert not mailbox


def test_only_admins_see_and_close_suggestions(client, mailbox, raw):
    suggest(client())
    sid = raw.execute("select id from suggestions").fetchone()[0]
    assert client().get("/api/suggestions").status_code == 401
    member = client("coord@example.org", "member", {NRPN: "coordinator"})
    assert member.get("/api/suggestions").status_code == 403
    assert member.post(f"/api/suggestions/{sid}/resolve", json={}).status_code == 403
    owner = client(OWNER)
    assert [s["id"] for s in owner.get("/api/suggestions").json()] == [sid]
    assert owner.get("/api/summary").json()["attention"] >= 1
    assert owner.post(f"/api/suggestions/{sid}/resolve", json={"note": "website updated"}).status_code == 200
    assert owner.get("/api/suggestions").json() == []
    assert owner.post(f"/api/suggestions/{sid}/dismiss", json={}).status_code == 404


def test_the_form_is_rate_limited(client, mailbox):
    c = client()
    codes = [suggest(c).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
