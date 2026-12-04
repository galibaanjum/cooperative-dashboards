"""Team access requests: verification, automatic approval from the directory, and delegated decisions."""
from conftest import NRPN, OWNER, token_from

import base64

from nursery import access, db

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 64).decode()
PDF = base64.b64encode(b"%PDF-1.7\n...").decode()


def request(c, email, team_role="coordinator", nursery=NRPN, name="Pat Example"):
    return c.post("/access/request", json=dict(email=email, name=name, institution="Example University",
                                               nursery_id=nursery, team_role=team_role, message="I run the 2027 trials"))


def verify(c, message):
    return c.post("/access/verify", data={"token": token_from(message)})


def test_coordinator_email_on_record_is_approved_on_confirmation(client, mailbox, raw):
    c = client()
    assert request(c, "Jeffrey.Boehm@usda.gov").status_code == 200
    assert mailbox[-1]["to"] == "jeffrey.boehm@usda.gov" and "/access/verify#token=" in mailbox[-1]["body"]
    assert raw.execute("select status from access_requests").fetchone()[0] == "unverified"
    page = verify(c, mailbox[-1])
    assert "your access is ready" in page.text
    row = raw.execute("select status, matched_record, decided_by from access_requests").fetchone()
    assert row["status"] == "approved" and "Jeff Boehm" in row["matched_record"] and row["decided_by"] == "auto-approved"
    user = raw.execute("""select u.role, m.team_role from users u join memberships m on m.user_id=u.id
        where u.email='jeffrey.boehm@usda.gov'""").fetchone()
    assert tuple(user) == ("member", "coordinator")
    assert "You're on the Cooperative Nursery Dashboard" in mailbox[-1]["subject"]
    assert "Link already used" in verify(c, mailbox[0]).text


def test_unknown_address_waits_and_approvers_are_told(client, mailbox, raw):
    c = client()
    request(c, "pat@example.org")
    assert "sent for review" in verify(c, mailbox[-1]).text
    assert tuple(raw.execute("select status, matched_record from access_requests").fetchone()) == ("pending", "")
    assert mailbox[-1]["to"] == OWNER and "Approve or deny" in mailbox[-1]["body"]
    owner = client(OWNER)
    [pending] = owner.get("/api/access-requests").json()
    assert owner.post(f"/api/access-requests/{pending['id']}/approve", json={"note": "confirmed by phone"}).status_code == 200
    assert raw.execute("select team_role from memberships").fetchone()[0] == "coordinator"
    assert owner.post(f"/api/access-requests/{pending['id']}/deny", json={}).status_code == 422


def test_research_candidates_never_vouch_for_an_address(database):
    with db.connect() as con:
        assert access.record_match(con, "sharrison@agctr.lsu.edu", "nursery-34", "coordinator")  # registry email
        assert not access.record_match(con, "sharrison@agcenter.lsu.edu", "nursery-34", "coordinator")  # found by research
        assert not access.record_match(con, "jeffrey.boehm@usda.gov", "nursery-21", "coordinator")  # not his nursery


def test_cooperator_on_record_is_approved_only_for_team_roles(client, mailbox, raw):
    owner = client(OWNER)
    owner.post("/api/changes", json=dict(entity_type="cooperator", field="*create", new_value=dict(
        nursery_id=NRPN, name="Sam Grower", institution="Example Station", location="Lincoln, NE", email="sam@example.org")))
    c = client()
    request(c, "sam@example.org", "coordinator")
    assert "sent for review" in verify(c, mailbox[-1]).text
    request(c, "sam@example.org", "cooperator")
    assert "your access is ready" in verify(c, [m for m in mailbox if "Confirm" in m["subject"]][-1]).text


def test_nursery_coordinators_decide_their_team_but_not_other_coordinators(client, mailbox):
    lead = client("lead@example.org", "member", {NRPN: "coordinator"})
    c = client()
    request(c, "breeder@example.org", "breeder", name="Bea Breeder")
    verify(c, mailbox[-1])
    assert "lead@example.org" in {m["to"] for m in mailbox}
    request(c, "boss@example.org", "co_coordinator", name="Cory Lead")
    verify(c, [m for m in mailbox if "Confirm" in m["subject"]][-1])
    visible = lead.get("/api/access-requests").json()
    assert [r["name"] for r in visible] == ["Bea Breeder"]
    assert lead.post(f"/api/access-requests/{visible[0]['id']}/approve", json={}).status_code == 200
    other = [r for r in client(OWNER).get("/api/access-requests").json() if r["name"] == "Cory Lead"][0]
    assert lead.post(f"/api/access-requests/{other['id']}/approve", json={}).status_code == 403


def test_bad_requests_are_refused(client):
    c = client()
    assert request(c, "not-an-email").status_code == 422
    assert request(c, "pat@example.org", "overlord").status_code == 422
    assert request(c, "pat@example.org", nursery="nursery-0").status_code == 404
    options = c.get("/access/options").json()
    assert len(options["nurseries"]) == 59 and set(options["team_roles"]) == {"coordinator", "co_coordinator", "cooperator", "breeder", "data_contact"}


def test_a_deactivated_account_is_not_reopened_by_its_email_on_record(client, mailbox, raw):
    c = client()
    request(c, "jeffrey.boehm@usda.gov")
    verify(c, mailbox[-1])
    raw.execute("update users set active=0 where email='jeffrey.boehm@usda.gov'")
    raw.commit()
    request(c, "jeffrey.boehm@usda.gov")
    assert "sent for review" in verify(c, [m for m in mailbox if "Confirm" in m["subject"]][-1]).text
    assert raw.execute("select active from users where email='jeffrey.boehm@usda.gov'").fetchone()[0] == 0


def test_the_form_cannot_flood_an_inbox_and_names_stay_on_one_line(client, mailbox, raw):
    c = client()
    for _ in range(5):
        assert request(c, "target@example.org", name="Pat\nExample").status_code == 200
    assert len(mailbox) == access.REQUESTS_PER_DAY
    assert {r[0] for r in raw.execute("select name from access_requests")} == {"Pat Example"}
    assert request(c, "other@example.org", name="x" * 201).status_code == 422


def test_verification_files_reach_reviewers_and_are_deleted_on_decision(client, mailbox, raw):
    c = client()
    c.post("/access/request", json=dict(email="pat@example.org", name="Pat Example", nursery_id=NRPN, team_role="coordinator",
                                        files=[dict(name="usda card.png", data=PNG), dict(name="id.pdf", data=PDF)]))
    verify(c, mailbox[-1])
    assert "attached 2 verification files" in mailbox[-1]["body"]
    owner = client(OWNER)
    [req] = owner.get("/api/access-requests").json()
    png, pdf = sorted(req["files"], key=lambda f: f["filename"], reverse=True)
    assert (png["content_type"], pdf["content_type"]) == ("image/png", "application/pdf") and "data" not in png
    r = owner.get(f"/api/access-requests/{req['id']}/files/{png['id']}")
    assert r.status_code == 200 and r.content == base64.b64decode(PNG) and r.headers["content-disposition"].startswith("inline")
    assert owner.get(f"/api/access-requests/{req['id']}/files/{pdf['id']}").headers["content-disposition"].startswith("attachment")
    assert client().get(f"/api/access-requests/{req['id']}/files/{png['id']}").status_code == 401
    owner.post(f"/api/access-requests/{req['id']}/deny", json={})
    assert raw.execute("select count(*) from access_request_files").fetchone()[0] == 0


def test_only_small_pdf_jpeg_or_png_files_are_accepted(client, raw):
    c = client()

    def send(*files):
        return c.post("/access/request", json=dict(email="pat@example.org", name="Pat Example", nursery_id=NRPN,
                                                   team_role="coordinator", files=[dict(name=n, data=d) for n, d in files]))
    html = base64.b64encode(b"<script>alert(1)</script>").decode()
    assert "isn't a PDF, JPEG or PNG" in send(("id.png", html)).json()["detail"]
    big = base64.b64encode(b"%PDF-" + b"0" * access.MAX_FILE_BYTES).decode()
    assert "larger than 5 MB" in send(("id.pdf", big)).json()["detail"]
    assert send(*[("id.png", PNG)] * 4).status_code == 422
    assert send(("id.png", "not base64!")).status_code == 422
    assert raw.execute("select count(*) from access_requests").fetchone()[0] == 0
