"""Scheduled checks: the T3 folder watcher and six-month check-ins."""
import json
import sqlite3

from conftest import NRPN, token_from

from nursery import auth, db
from nursery.jobs import checkin, t3_watch


def test_t3_watch_applies_counts_and_holds_missing_folders(database, tmp_path):
    with db.connect(write=True) as con:
        keep = db.q(con, "select * from t3_folder_summary where crop='wheat' order by nursery_id limit 2")
        con.execute("delete from t3_folder_summary where not (crop='wheat' and folder_id in (?, ?))", (keep[0]["folder_id"], keep[1]["folder_id"]))
        con.commit()
    present, gone = keep
    seasons = [present["first_season"], present["last_season"], str(int(present["last_season"]) + 1)]
    locs = json.loads(present["locations"]) or ["Somewhere, NE"]
    studies = [dict(studyDbId=str(9000 + i), studyName=f"s{i}", seasons=[seasons[i % 3]], locationName=locs[i % len(locs)])
               for i in range(max(3, len(locs)))]
    trials = "".join(f'<li id="{s["studyDbId"]}" data-jstree=\'{{"type":"trial"}}\'><a href="#">{s["studyName"]}</a></li>' for s in studies)
    html = (f'<ul><li id="p1" data-jstree=\'{{"type":"breeding_program"}}\'><a href="#">{present["parent_program"]}</a><ul>'
            f'<li id="{present["folder_id"]}" data-jstree=\'{{"type":"folder"}}\'><a href="#">{present["folder_name"]}</a><ul>{trials}</ul></li>'
            '</ul></li></ul>')
    inv = tmp_path / "inventory"
    inv.mkdir()
    (inv / "wheat_tree.json").write_text(json.dumps(dict(retrieved_at="2026-12-03T00:00:00Z", data=dict(html=html))))
    (inv / "wheat_studies.json").write_text(json.dumps(dict(retrieved_at="2026-12-03T00:00:00Z", data=studies, total=len(studies))))
    run, counts, _ = t3_watch.run_watch(run=tmp_path / "run", snapshot=inv)
    assert counts == {"updated": 1, "missing": 1}
    raw = sqlite3.connect(database)
    row = raw.execute("select study_count, last_season from t3_folder_summary where folder_id=?", (present["folder_id"],)).fetchone()
    assert row == (len(studies), seasons[2])
    pending = raw.execute("select entity_id, field, new_value from changes where status='pending'").fetchall()
    assert pending == [(f"{gone['nursery_id']}:wheat:{gone['folder_id']}", "identity_status", '"missing_from_t3_tree"')]
    assert "missing" in (run / "LINK_AUDIT.md").read_text()
    assert t3_watch.run_watch(run=tmp_path / "run2", snapshot=inv)[1] == {"ok": 1, "missing": 1}  # nothing new the second time
    assert raw.execute("select count(*) from changes where status='pending'").fetchone()[0] == 1


def test_checkin_lists_due_entries_and_sends_only_when_asked(database, tmp_path, mailbox):
    with db.connect(write=True) as con:
        auth.save_user(con, "lead@example.org", "Lee Lead", "member", "test", {NRPN: "coordinator"})
        con.commit()
    run, due, emails, nobody = checkin.run_checkin(run=tmp_path / "dry")
    assert due == 59 and emails == 1 and nobody == 58 and mailbox == []
    assert "Northern Regional Performance Nursery" in (run / "emails.txt").read_text()
    run, due, emails, nobody = checkin.run_checkin(run=tmp_path / "sent", send=True)
    assert [m["to"] for m in mailbox] == ["lead@example.org"] and token_from(mailbox[0])
