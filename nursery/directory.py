"""Read queries behind the dashboard.

Everything here is public, contacts included, except:
  - people found only by research (origin 'research_candidate') until someone reviews them
  - registry comments, possible T3 folders, workbook source records and the research review
which only signed-in users see. Functions take `user` (None for the public) to apply that rule.
"""
import datetime
import json

from . import changes
from .db import one, q
from .policy import decide

ROLE_LABEL = {"registry": "Coordinator (registry)", "coordinator": "Coordinator", "co_coordinator": "Co-coordinator",
              "trial_coordinator": "Trial coordinator", "report_contact": "Report contact",
              "survey_respondent": "Survey respondent", "program_contact": "T3 program record"}
PUBLIC_ORIGINS = ("source_workbook", "directory_change")
CHECK_DAYS = 182


def roles(con, user, where, *args):
    """People's roles on the nurseries matching `where`, in display order. Signed-out visitors only see people
    whose origin is in PUBLIC_ORIGINS.
    """
    rows = q(con, f"""select a.id appointment_id, a.nursery_id, a.person_id, a.role, a.role_kind, a.period_label, a.display_group,
        a.evidence_status, a.basis, d.display_name, d.institution, d.origin, n.source_slno, nd.display_name nursery_name
        from appointments a join person_details d on d.person_id=a.person_id
        join nurseries n on n.id=a.nursery_id join nursery_details nd on nd.nursery_id=n.id where {where}
        order by case a.role_kind when 'registry' then 0 when 'coordinator' then 1 when 'co_coordinator' then 2
        when 'trial_coordinator' then 3 when 'report_contact' then 4 else 5 end, d.sort_key""", *args)
    for r in rows:
        r["role_label"] = ROLE_LABEL.get(r["role_kind"], r["role"])
    return rows if user else [r for r in rows if r["origin"] in PUBLIC_ORIGINS]


def contacts(con, person_id):
    """A person's active emails and phone numbers."""
    return q(con, """select id, kind, value, basis, evidence_status, checked_at from contacts
        where person_id=? and active=1 order by kind, evidence_status desc""", person_id)


def next_check(verified_at):
    """When an entry confirmed at verified_at is due for its next check, or '' if it was never confirmed."""
    if not verified_at:
        return ""
    return (datetime.datetime.fromisoformat(verified_at) + datetime.timedelta(days=CHECK_DAYS)).date().isoformat()


def summary(con, user):
    """Counts for the header: nurseries, people, linked T3 folders and crops, and when the directory last changed."""
    people = q(con, "select origin from person_details where merged_into is null")
    checked = q(con, "select max(verified_at) at from field_provenance where entity_type='t3_folder'")[0]["at"]
    updated = one(con, """select max(at) at from (select max(verified_at) at from field_provenance
        union all select max(decided_at) from changes where status in ('applied', 'reverted'))""")["at"]
    crops = {}
    for n in q(con, "select crops from nurseries"):
        for crop in json.loads(n["crops"]):
            crops[crop] = crops.get(crop, 0) + 1
    return dict(nurseries=q(con, "select count(*) n from nurseries")[0]["n"],
                people=sum(1 for p in people if user or p["origin"] in PUBLIC_ORIGINS),
                t3_folders=q(con, "select count(*) n from t3_folder_summary")[0]["n"],
                t3_checked_at=checked or "", updated_at=updated or "", crops=dict(sorted(crops.items(), key=lambda kv: -kv[1])))


def nurseries(con, user):
    """Every nursery for the list view, with its current people, T3 folders and check-in dates."""
    base = q(con, """select n.id, n.source_slno slno, n.crops, n.t3_prefix, d.display_name name, d.original_name,
        d.acronym_display acronym, d.acronym_basis, d.registry_state state, d.website_url website, d.scope_category scope,
        d.duplicate_group, d.report_links, d.planting from nurseries n join nursery_details d on d.nursery_id=n.id""")
    allroles = roles(con, user, "1=1")
    t3 = q(con, "select * from t3_folder_summary")
    mails = {r["person_id"]: r["value"] for r in q(con, """select person_id, value from contacts where kind='email' and active=1
        order by case evidence_status when 'source_supported' then 0 when 'candidate' then 1 else 2 end desc, rowid desc""")}
    verified = {r["entity_id"]: r["at"] for r in q(con, """select entity_id, max(verified_at) at from field_provenance
        where entity_type='nursery' group by entity_id""")}
    for b in base:
        b["crops"] = json.loads(b["crops"])
        rr = [r for r in allroles if r["nursery_id"] == b["id"]]
        seen, people = set(), []
        for r in rr:
            if r["display_group"] == "current" and r["person_id"] not in seen:
                seen.add(r["person_id"])
                people.append(dict(id=r["person_id"], name=r["display_name"], role=r["role_label"], period=r["period_label"],
                                   institution=r["institution"], email=mails.get(r["person_id"], "")))
        b["people"] = people
        b["has_history"] = any(r["display_group"] == "history" for r in rr)
        b["t3"] = [dict(crop=t["crop"], folder_id=t["folder_id"], url=t["folder_url"], name=t["folder_name"], studies=t["study_count"],
                        first=t["first_season"], last=t["last_season"]) for t in t3 if t["nursery_id"] == b["id"]]
        reports = json.loads(b.pop("report_links"))
        b["report"] = b["website"] or (reports[0]["url"] if reports else "")
        b["verified_at"] = verified.get(b["id"], "")
        b["next_check"] = next_check(b["verified_at"])
    return sorted(base, key=lambda b: float(b["slno"]))


def permissions(user, nursery_id):
    """{'entity.field': outcome} for everything this user may change on the nursery."""
    if not user:
        return {}
    fields = [("nursery", f) for f in changes.ENTITIES["nursery"]["fields"]] + [
        ("nursery", "*verified"), ("nursery_codes", "official_acronym"), ("cooperator", "*create"), ("cooperator", "name"),
        ("event", "*create"), ("event", "month_start"), ("appointment", "*create"), ("appointment", "display_group"),
        ("person", "display_name"), ("contact", "*create"), ("contact", "value"), ("t3_folder", "folder_url")]
    out = {}
    for entity, field in fields:
        outcome = decide(user, nursery_id, entity, field)
        if outcome != "forbidden":
            out[f"{entity}.{field}"] = outcome
    return out


def nursery(con, user, nid):
    """Everything on one nursery's page, plus what this user may edit there. None if there's no such nursery."""
    rows = q(con, """select n.id, n.source_slno slno, n.crops, n.t3_prefix, n.official_acronym, d.* from nurseries n
        join nursery_details d on d.nursery_id=n.id where n.id=?""", nid)
    if not rows:
        return None
    r = rows[0]
    r["roles"] = roles(con, user, "a.nursery_id=?", nid)
    for x in r["roles"]:
        x["contacts"] = contacts(con, x["person_id"])
    checked = {p["entity_id"]: p["at"] for p in q(con, """select entity_id, max(verified_at) at from field_provenance
        where entity_type='t3_folder' and entity_id like ? group by entity_id""", nid + ":%")}
    r["t3"] = q(con, "select * from t3_folder_summary where nursery_id=?", nid)
    for t in r["t3"]:
        t["locations"] = json.loads(t["locations"])
        t["checked_at"] = checked.get(f"{nid}:{t['crop']}:{t['folder_id']}", "")
    r["t3_candidates"] = q(con, "select * from t3_candidate_folders where nursery_id=?", nid) if user else []
    r["cooperators"] = q(con, """select id, name, institution, location, email, source, created_at from cooperators
        where nursery_id=? and active=1 order by name""", nid)
    events = q(con, """select e.id, e.event_type, t.label, e.month_start, e.month_end, e.detail, e.status, e.source
        from nursery_events e join event_types t on t.id=e.event_type where e.nursery_id=? and e.active=1
        order by t.sort, e.month_start""", nid)
    template = q(con, """select c.event_type, t.label, c.month_start, c.month_end from calendar_templates c
        join event_types t on t.id=c.event_type where c.planting=? order by t.sort""", r["planting"]) if r["planting"] else []
    have = {e["event_type"] for e in events}
    r["calendar"] = dict(planting=r["planting"], events=events, template=[t for t in template if t["event_type"] not in have],
                         event_types=q(con, "select id, label from event_types order by sort"))
    prov = q(con, """select p.field, p.source, p.verified_at, coalesce(u.name, p.verified_by) verified_by from field_provenance p
        left join users u on u.id=p.verified_by where p.entity_type='nursery' and p.entity_id=? order by p.verified_at desc""", nid)
    r["verified"] = dict(last=prov[0]["verified_at"] if prov else "", next_check=next_check(prov[0]["verified_at"]) if prov else "",
                         fields=prov if user else [], edited={p["field"]: p["verified_at"] for p in prov})
    r["can"] = permissions(user, nid)
    r["pending"] = q(con, """select id, entity_type, field, new_value, actor_role, created_at from changes
        where nursery_id=? and status='pending' order by created_at""", nid) if r["can"] else []
    for p in r["pending"]:
        p["new_value"] = json.loads(p["new_value"])
    for k in ("crops", "aliases", "report_links", "registry_fields"):
        r[k] = json.loads(r[k])
    if not user:
        r["workbook_comment"] = ""
    return r


def people(con, user):
    """Every person with their roles and contacts, for the People view."""
    ps = q(con, "select * from person_details where merged_into is null")
    allroles = roles(con, user, "1=1")
    cons = q(con, "select person_id, kind, value from contacts where active=1")
    out = []
    for p in ps:
        if not user and p["origin"] not in PUBLIC_ORIGINS:
            continue
        rr = [r for r in allroles if r["person_id"] == p["person_id"]]
        nurs = {}
        for r in rr:
            nurs.setdefault(r["nursery_id"], dict(id=r["nursery_id"], name=r["nursery_name"], slno=r["source_slno"], roles=[], history=True))
            nurs[r["nursery_id"]]["roles"].append(r["role_label"] + (f" ({r['period_label']})" if r["period_label"] else ""))
            if r["display_group"] == "current":
                nurs[r["nursery_id"]]["history"] = False
        mine = [c for c in cons if c["person_id"] == p["person_id"]]
        out.append(dict(id=p["person_id"], name=p["display_name"], sort_key=p["sort_key"], institution=p["institution"],
                        location=p["institution_location"], emails=[c["value"] for c in mine if c["kind"] == "email"],
                        phones=[c["value"] for c in mine if c["kind"] == "phone"], origin=p["origin"],
                        nurseries=sorted(nurs.values(), key=lambda n: float(n.pop("slno"))),
                        roles=sorted({r["role_label"] for r in rr})))
    return sorted(out, key=lambda p: p["sort_key"].lower())


def person(con, user, pid):
    """One person's page, or None if they don't exist or aren't visible to this user."""
    ps = q(con, "select * from person_details where person_id=?", pid)
    if not ps or (not user and ps[0]["origin"] not in PUBLIC_ORIGINS):
        return None
    p = ps[0]
    if p["merged_into"]:
        return person(con, user, p["merged_into"])
    p["contacts"] = contacts(con, pid)
    p["roles"] = roles(con, user, "a.person_id=?", pid)
    p["source_records"] = q(con, """select workbook, sheet, row, column_name, nursery_slno, original_name, original_affiliation,
        original_email from source_person_occurrences where person_id in (select person_id from person_details
        where person_id=? or merged_into=?) order by workbook, sheet, row""", pid, pid) if user else []
    p["status_notes"] = q(con, """select researched_value, source_url, source_title, next_action from review_items
        where category='Person status' and record_id=?""", pid) if user else []
    p["can"] = {}
    for r in p["roles"]:
        for key, outcome in permissions(user, r["nursery_id"]).items():
            if key.split(".")[0] in ("person", "contact") and key not in p["can"]:
                p["can"][key] = outcome
                p["can_nursery"] = r["nursery_id"]
    return p


def review_items(con):
    """The research review: each item with the notes and decisions recorded on it."""
    rows = q(con, """select r.*, coalesce((select json_group_array(json_object('reviewer', reviewer, 'decision', decision,
        'note', note, 'created_at', created_at)) from review_notes n where n.review_item_id=r.id), '[]') notes,
        coalesce((select json_group_array(json_object('reviewer', reviewer, 'decision', decision, 'note', reason,
        'created_at', created_at)) from revisions v where v.proposal_id=r.proposal_id), '[]') revisions,
        x.supported_claims, x.not_supported, x.sources disposition_sources, x.assessed_by
        from review_items r left join proposal_dispositions x on x.proposal_id=r.proposal_id
        order by case r.category when 'Pending proposal' then 0 when 'Person status' then 1 when 'Possible duplicate' then 2
        when 'Workbook conflict' then 3 when 'Acronym decision' then 4 else 5 end, r.record_label, r.field""")
    for r in rows:
        r["decisions"] = json.loads(r.pop("notes")) + json.loads(r.pop("revisions"))
        r["disposition_sources"] = json.loads(r["disposition_sources"] or "[]")
    return rows
