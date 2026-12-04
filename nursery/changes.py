"""Every edit to the directory goes through here and is recorded in the changes table.

submit()           checks permissions and that the value hasn't changed underneath the editor, then applies the
                   change or holds it for approval
approve(), reject() decide a held change
undo()             reverses an applied change by recording a new one, so history only grows
ack()              an admin marks an applied coordinator edit as looked over
verify()           records that a value was checked against a source and still matches (used by jobs)
"""
import re

from . import policy
from .auth import EMAIL
from .db import dumps, loads, new_id, now, one, q


class Forbidden(Exception):
    pass


class Conflict(Exception):
    pass


def _url(v):
    """Validator: an http(s) address, or empty."""
    v = _text(v, blank=True)
    if v and not re.match(r"^https?://\S+$", v):
        raise ValueError("a web address must start with http:// or https://")
    return v


def _text(v, blank=False):
    """Validator: trimmed text of at most 4000 characters; empty only when blank=True."""
    if not isinstance(v, str):
        raise ValueError("expected text")
    v = v.strip()
    if not v and not blank:
        raise ValueError("this field cannot be empty")
    if len(v) > 4000:
        raise ValueError("text is longer than 4000 characters")
    return v


def _choice(*options):
    """Validator factory: the value must be one of options."""
    def check(v):
        if v not in options:
            raise ValueError("must be one of: " + ", ".join(repr(o) for o in options))
        return v
    return check


def _int(lo, hi):
    """Validator factory: a whole number from lo to hi (booleans don't count)."""
    def check(v):
        if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
            raise ValueError(f"must be a whole number from {lo} to {hi}")
        return v
    return check


def _email(v):
    """Validator: a lower-cased email address, or empty."""
    v = _text(v, blank=True).lower()
    if v and not EMAIL.match(v):
        raise ValueError("not an email address")
    return v


def _season(v):
    """Validator: a four-digit year, or empty."""
    v = _text(v, blank=True)
    if v and not re.match(r"^\d{4}$", v):
        raise ValueError("a season is a four-digit year")
    return v


def _strings(v):
    """Validator: a list of strings, such as T3 location names."""
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ValueError("expected a list of names")
    return v


blank_text = lambda v: _text(v, blank=True)  # noqa: E731
month = _int(1, 12)

# table, key columns, editable fields with their validators, json columns
ENTITIES = {
    "nursery": dict(table="nursery_details", key=("nursery_id",), json=(), fields=dict(
        description=blank_text, website_url=_url, planting=_choice("", "fall", "spring"),
        documented_region=blank_text, display_name=_text)),
    "cooperator": dict(table="cooperators", key=("id",), json=(), fields=dict(
        name=_text, institution=blank_text, location=blank_text, email=_email, active=_int(0, 1))),
    "event": dict(table="nursery_events", key=("id",), json=(), fields=dict(
        event_type=_text, month_start=month, month_end=month, detail=blank_text, active=_int(0, 1))),
    "person": dict(table="person_details", key=("person_id",), json=(), fields=dict(
        display_name=_text, institution=blank_text, institution_location=blank_text)),
    "appointment": dict(table="appointments", key=("id",), json=(), fields=dict(
        display_group=_choice("current", "history"), period_label=blank_text,
        role_kind=_choice("registry", "coordinator", "co_coordinator", "trial_coordinator", "report_contact"))),
    "contact": dict(table="contacts", key=("id",), json=(), fields=dict(value=_text, active=_int(0, 1))),
    "nursery_codes": dict(table="nurseries", key=("id",), json=(), fields=dict(official_acronym=blank_text, t3_prefix=blank_text)),
    "t3_folder": dict(table="t3_folder_summary", key=("nursery_id", "crop", "folder_id"), json=("locations",), fields=dict(
        folder_name=_text, folder_url=_url, parent_program=blank_text, study_count=_int(0, 10**6),
        first_season=_season, last_season=_season, locations=_strings, location_count=_int(0, 10**6),
        identity_status=_text)),
}
CREATE = {  # entities that can be added, with the fields a new one needs
    "cooperator": ("nursery_id", "name", "institution", "location", "email"),
    "event": ("nursery_id", "event_type", "month_start", "month_end", "detail"),
    "appointment": ("nursery_id", "name", "institution", "role_kind", "period_label"),
    "contact": ("nursery_id", "person_id", "kind", "value"),
    "t3_folder": ("nursery_id", "crop", "folder_id", "folder_name", "folder_url", "parent_program", "study_count",
                  "first_season", "last_season", "locations", "location_count", "identity_status"),
}
ROLE_KINDS = {"coordinator": "Coordinator", "co_coordinator": "Co-coordinator", "trial_coordinator": "Trial coordinator"}


def spec(entity_type):
    """The ENTITIES entry for an entity type. LookupError for unknown types."""
    if entity_type not in ENTITIES:
        raise LookupError(f"unknown entity type {entity_type!r}")
    return ENTITIES[entity_type]


def split_id(entity_type, entity_id):
    """Split an entity id into its key columns. T3 folders use nursery_id:crop:folder_id."""
    key = spec(entity_type)["key"]
    parts = entity_id.split(":", len(key) - 1) if len(key) > 1 else [entity_id]
    if len(parts) != len(key):
        raise LookupError(f"{entity_type} ids look like {':'.join(key)}")
    return dict(zip(key, parts))


def _where(entity_type, entity_id):
    """SQL condition and arguments that select one entity by its id."""
    k = split_id(entity_type, entity_id)
    return " and ".join(f"{c}=?" for c in k), list(k.values())


def read(con, entity_type, entity_id):
    """The current row for an entity with JSON columns decoded, or None."""
    s = spec(entity_type)
    where, args = _where(entity_type, entity_id)
    row = one(con, f"select * from {s['table']} where {where}", *args)
    if row:
        for c in s["json"]:
            row[c] = loads(row[c])
    return row


def nursery_of(con, entity_type, entity_id, row=None, context=None):
    """The nursery a change belongs to, which decides whose rules apply.

    People and contacts aren't tied to one nursery, so for them it's the nursery the editor was working on
    (context), and only if the person has a role there. None means only admins can make the change.
    """
    if entity_type in ("nursery", "nursery_codes"):
        return entity_id
    if entity_type == "t3_folder":
        return split_id(entity_type, entity_id)["nursery_id"]
    if entity_type in ("person", "contact"):
        # A person can serve several nurseries: the editor names one, and it must be one the person serves.
        person = entity_id if entity_type == "person" else (row or {}).get("person_id")
        ok = context and one(con, "select 1 x from appointments where person_id=? and nursery_id=?", person, context)
        return context if ok else None
    return (row or {}).get("nursery_id")


def validate(entity_type, field, value):
    """Check a new value for an editable field and return it cleaned. LookupError if the field isn't editable."""
    fields = spec(entity_type)["fields"]
    if field not in fields:
        raise LookupError(f"{entity_type}.{field} cannot be changed through the directory")
    return fields[field](value)


def validate_new(con, entity_type, value):
    """Check the fields of a record being added and return them cleaned."""
    if entity_type not in CREATE:
        raise LookupError(f"new {entity_type} records cannot be added through the directory")
    if not isinstance(value, dict) or set(value) != set(CREATE[entity_type]):
        raise ValueError(f"a new {entity_type} needs exactly: {', '.join(CREATE[entity_type])}")
    if not one(con, "select 1 x from nurseries where id=?", value["nursery_id"]):
        raise LookupError(f"unknown nursery {value['nursery_id']!r}")
    out = dict(value)
    fields = ENTITIES[entity_type]["fields"]
    for k, v in value.items():
        if k in fields:
            out[k] = fields[k](v)
    if entity_type == "appointment":
        out["name"], out["institution"], out["period_label"] = _text(value["name"]), blank_text(value["institution"]), blank_text(value["period_label"])
        _choice(*ROLE_KINDS)(value["role_kind"])
    if entity_type == "event":
        _known_event(con, out["event_type"])
    if entity_type == "contact":
        _choice("email", "phone")(value["kind"])
        out["value"] = _email(value["value"]) if value["kind"] == "email" else _text(value["value"])
        if not out["value"]:
            raise ValueError("this field cannot be empty")
        if not one(con, "select 1 x from appointments where person_id=? and nursery_id=?", value["person_id"], value["nursery_id"]):
            raise LookupError("that person has no role at this nursery")
    return out


def _known_event(con, event_type):
    """Refuse event types that aren't in the event_types table."""
    if not one(con, "select 1 x from event_types where id=?", event_type):
        raise ValueError(f"unknown event type {event_type!r}")


# ---- applying -------------------------------------------------------------------------------------------------------

def _set(con, entity_type, entity_id, field, value):
    """Write one field of an existing record."""
    s = spec(entity_type)
    if entity_type == "event" and field == "event_type":
        _known_event(con, value)
    where, args = _where(entity_type, entity_id)
    con.execute(f"update {s['table']} set {field}=? where {where}", [dumps(value) if field in s["json"] else value, *args])


def _create(con, change):
    """Insert the record a create change describes. A new appointment also creates the person it names."""
    v, eid, t = change["new_value"], change["entity_id"], now()
    if change["entity_type"] == "cooperator":
        con.execute("insert into cooperators values (?,?,?,?,?,?,1,?,?)",
                    (eid, v["nursery_id"], v["name"], v["institution"], v["location"], v["email"], change["source"], t))
    elif change["entity_type"] == "event":
        con.execute("insert into nursery_events values (?,?,?,?,?,?,?,?,1,?)",
                    (eid, v["nursery_id"], v["event_type"], v["month_start"], v["month_end"], v["detail"],
                     "sourced" if change["source"] else "confirmed", change["source"] or f"entered by {change['actor']}", t))
    elif change["entity_type"] == "appointment":
        pid = "person-" + eid
        last = v["name"].split()[-1]
        con.execute("insert into people values (?,?,?,?)", (pid, v["name"], "", "directory_submitted"))
        con.execute("insert into person_details values (?,?,?,?,?,?,null,?,0)",
                    (pid, v["name"], f"{last}, {v['name']}", v["institution"], "", "", "directory_change"))
        con.execute("""insert into appointments(id, nursery_id, person_id, organization_id, role, temporal_status, start_date,
            end_date, evidence_status, source_refs, publication_status, role_kind, period_label, display_group, basis)
            values (?,?,?,null,?,'current',null,null,'directory_submitted','[]','private',?,?,'current',?)""",
                    (eid, v["nursery_id"], pid, ROLE_KINDS[v["role_kind"]], v["role_kind"], v["period_label"],
                     f"Added through directory change {change['id']} by {change['actor']}"))
    elif change["entity_type"] == "contact":
        con.execute("""insert into contacts(id, person_id, kind, value, evidence_status, publication_status, source_refs,
            checked_at, basis, active) values (?,?,?,?,'directory_entered','public','[]',?,?,1)""",
                    (eid, v["person_id"], v["kind"], v["value"], t, f"Added by {change['actor']}"))
    elif change["entity_type"] == "t3_folder":
        cols = CREATE["t3_folder"]
        con.execute(f"insert into t3_folder_summary({', '.join(cols)}) values ({', '.join('?' * len(cols))})",
                    [dumps(v[c]) if c == "locations" else v[c] for c in cols])


def _remove(con, change):
    """Undo of an addition. Rows that only this change created are deleted; the change rows keep the full record."""
    et, eid = change["entity_type"], change["entity_id"]
    if et == "appointment":
        pid = "person-" + eid
        con.execute("delete from appointments where id=?", (eid,))
        con.execute("delete from person_details where person_id=? and origin='directory_change'", (pid,))
        con.execute("delete from people where id=? and identity_status='directory_submitted'", (pid,))
    else:
        where, args = _where(et, eid)
        con.execute(f"delete from {spec(et)['table']} where {where}", args)


def _provenance(con, change):
    """Record where an applied value came from and who set it. Additions have no single field and are skipped."""
    if change["kind"] == "create":
        return
    con.execute("""insert into field_provenance values (?,?,?,?,?,?,?) on conflict(entity_type, entity_id, field) do update set
        source=excluded.source, verified_at=excluded.verified_at, verified_by=excluded.verified_by, change_id=excluded.change_id""",
                (change["entity_type"], change["entity_id"], change["field"], change["source"] or "directory edit",
                 change["decided_at"] or change["created_at"], change["actor"], change["id"]))


def _restore_provenance(con, change):
    """After an undo, provenance goes back to the latest earlier change that still stands (or none)."""
    prev = one(con, """select * from changes where entity_type=? and entity_id=? and field=? and status='applied'
        and reverts_id is null and id<>? order by coalesce(decided_at, created_at) desc limit 1""",
               change["entity_type"], change["entity_id"], change["field"], change["id"])
    con.execute("delete from field_provenance where entity_type=? and entity_id=? and field=?",
                (change["entity_type"], change["entity_id"], change["field"]))
    if prev:
        _provenance(con, prev)


def _apply(con, change):
    """Make an applied change take effect in the directory tables."""
    if change["kind"] == "update":
        _set(con, change["entity_type"], change["entity_id"], change["field"], change["new_value"])
    elif change["kind"] == "create":
        _create(con, change)
    _provenance(con, change)


def _current(con, change):
    """The value the change expects to replace (compare-and-set)."""
    if change["kind"] == "create":
        return None if change["entity_type"] in ("cooperator", "event", "appointment") else read(con, change["entity_type"], change["entity_id"])
    row = read(con, change["entity_type"], change["entity_id"])
    if row is None:
        raise LookupError(f"{change['entity_type']} {change['entity_id']} not found")
    if change["kind"] == "confirm":
        return change["old_value"]
    return row[change["field"]]


def _store(con, c):
    """Insert a change row."""
    con.execute("""insert into changes(id, created_at, actor, actor_role, nursery_id, entity_type, entity_id, field, kind,
        old_value, new_value, source, note, policy, status, decided_by, decided_at, decision_note, reverts_id, needs_review)
        values (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (c["id"], c["created_at"], c["actor"], c["actor_role"], c["nursery_id"], c["entity_type"], c["entity_id"],
                 c["field"], c["kind"], dumps(c["old_value"]), dumps(c["new_value"]), c["source"], c["note"], c["policy"],
                 c["status"], c["decided_by"], c["decided_at"], c.get("decision_note", ""), c.get("reverts_id"), c["needs_review"]))


def get(con, change_id):
    """One change with its old and new values decoded. LookupError if it doesn't exist."""
    c = one(con, "select * from changes where id=?", change_id)
    if not c:
        raise LookupError(f"no change {change_id}")
    c["old_value"], c["new_value"] = loads(c["old_value"]), loads(c["new_value"])
    return c


# ---- public operations ----------------------------------------------------------------------------------------------

def submit(con, actor, entity_type, entity_id, field, old_value, new_value, note="", source="", context_nursery=None):
    """actor: dict(id, role, memberships). field '*create' adds a record, '*verified' confirms a nursery entry.

    Returns the stored change. Raises Forbidden, Conflict, LookupError or ValueError.
    """
    spec(entity_type)
    if field == "*create":
        kind, new_value = "create", validate_new(con, entity_type, new_value)
        nid = new_value["nursery_id"]
        if entity_type == "t3_folder":
            entity_id = ":".join(str(new_value[k]) for k in ENTITIES["t3_folder"]["key"])
        else:
            entity_id = new_id()
        old_value = None
    elif field == "*verified":
        if entity_type != "nursery":
            raise LookupError("only a nursery entry can be confirmed as a whole")
        kind, nid = "confirm", entity_id
        prev = one(con, "select verified_at from field_provenance where entity_type='nursery' and entity_id=? and field='*verified'", entity_id)
        old_value, new_value = prev and prev["verified_at"], now()
    else:
        kind, new_value = "update", validate(entity_type, field, new_value)
        row = read(con, entity_type, entity_id)
        if row is None:
            raise LookupError(f"{entity_type} {entity_id} not found")
        if entity_type == "contact" and field == "value" and row["kind"] == "email":
            new_value = _email(new_value)
        nid = nursery_of(con, entity_type, entity_id, row, context_nursery)
    outcome = policy.decide(actor, nid, entity_type, field)
    if outcome == "forbidden":
        raise Forbidden(f"{actor['role']} {actor['id']} may not change {entity_type}.{field.lstrip('*')} for this nursery")
    c = dict(id=new_id(), created_at=now(), actor=actor["id"], actor_role=actor["role"], nursery_id=nid, entity_type=entity_type,
             entity_id=entity_id, field=field, kind=kind, old_value=old_value, new_value=new_value, source=source or "",
             note=note or "", policy=outcome, decided_by=None, decided_at=None, needs_review=int(outcome == "notify"))
    current = _current(con, c)
    if kind == "create" and current is not None:
        raise Conflict(f"{entity_type} {entity_id} already exists")
    if kind == "update":
        if current != old_value:
            raise Conflict(f"{entity_type}.{field} changed since you loaded it (now {current!r}); reload and try again")
        if current == new_value:
            raise ValueError("the new value is the same as the current one")
    if outcome == "approve":
        c["status"] = "pending"
        if kind != "update":
            pending = one(con, """select id from changes where status='pending' and entity_type=? and entity_id=? and field=?""",
                          entity_type, entity_id, field)
            if pending:
                raise Conflict(f"the same change is already waiting for approval ({pending['id']})")
        _store(con, c)
    else:
        c.update(status="applied", decided_by=actor["id"], decided_at=c["created_at"])
        _store(con, c)
        _apply(con, c)
    return c


def _decider(actor, c):
    """Forbidden unless the actor may approve or reject this change."""
    if not policy.can_decide_change(actor, c["nursery_id"], c["entity_type"], c["field"]):
        raise Forbidden("you can't decide this change")


def approve(con, admin, change_id, note=""):
    """Apply a pending change. Refused if the value it replaces changed after it was submitted."""
    c = get(con, change_id)
    _decider(admin, c)
    if c["status"] != "pending":
        raise Conflict(f"change {change_id} is {c['status']}, not pending")
    current = _current(con, c)
    if c["kind"] == "create" and current is not None:
        raise Conflict(f"{c['entity_type']} {c['entity_id']} already exists")
    if c["kind"] == "update" and current != c["old_value"]:
        raise Conflict(f"{c['entity_type']}.{c['field']} changed after this request (now {current!r}); reject it and resubmit")
    c.update(status="applied", decided_by=admin["id"], decided_at=now())
    con.execute("update changes set status='applied', decided_by=?, decided_at=?, decision_note=? where id=?",
                (c["decided_by"], c["decided_at"], note, change_id))
    _apply(con, c)
    return c


def reject(con, admin, change_id, note=""):
    """Close a pending change without applying it."""
    c = get(con, change_id)
    _decider(admin, c)
    if c["status"] != "pending":
        raise Conflict(f"change {change_id} is {c['status']}, not pending")
    con.execute("update changes set status='rejected', decided_by=?, decided_at=?, decision_note=? where id=?",
                (admin["id"], now(), note, change_id))
    return get(con, change_id)


def undo(con, admin, change_id, note=""):
    """Reverse an applied change by recording a new 'undo' change. Admins only.

    Refused when a later change builds on this one, or when the value was changed outside the directory since.
    """
    _admin(admin)
    c = get(con, change_id)
    if c["status"] != "applied" or c["reverts_id"]:
        raise Conflict(f"change {change_id} is {c['status']}{' (an undo)' if c['reverts_id'] else ''} and cannot be undone")
    later = one(con, f"""select id from changes where entity_type=? and entity_id=? and status='applied' and reverts_id is null
        and id<>? and decided_at > ? {'' if c['kind'] == 'create' else 'and field=?'}""",
                c["entity_type"], c["entity_id"], change_id, c["decided_at"], *([] if c["kind"] == "create" else [c["field"]]))
    if later:
        raise Conflict(f"a later change ({later['id']}) builds on this one; undo that first")
    t = now()
    if c["kind"] == "update":
        if _current(con, c) != c["new_value"]:
            raise Conflict("the value changed outside the directory since this change; it cannot be undone automatically")
        _set(con, c["entity_type"], c["entity_id"], c["field"], c["old_value"])
    elif c["kind"] == "create":
        _remove(con, c)
    r = dict(id=new_id(), created_at=t, actor=admin["id"], actor_role="admin", nursery_id=c["nursery_id"],
             entity_type=c["entity_type"], entity_id=c["entity_id"], field=c["field"], kind="undo",
             old_value=c["new_value"], new_value=c["old_value"], source=f"undo of {change_id}", note=note or "",
             policy="auto", status="applied", decided_by=admin["id"], decided_at=t, needs_review=0, reverts_id=change_id)
    _store(con, r)
    con.execute("update changes set status='reverted', needs_review=0 where id=?", (change_id,))
    if c["kind"] != "create":
        _restore_provenance(con, c)
    return r


def ack(con, admin, change_id):
    """Mark a change that applied under the 'notify' rule as looked over by an admin."""
    _admin(admin)
    if con.execute("update changes set needs_review=0, reviewed_by=?, reviewed_at=? where id=? and needs_review=1",
                   (admin["id"], now(), change_id)).rowcount != 1:
        raise Conflict(f"change {change_id} is not waiting for review")


def verify(con, actor, entity_type, entity_id, field, source):
    """Record that a value was checked against a source and still matches (no change row)."""
    con.execute("""insert into field_provenance values (?,?,?,?,?,?,null) on conflict(entity_type, entity_id, field) do update set
        source=excluded.source, verified_at=excluded.verified_at, verified_by=excluded.verified_by, change_id=excluded.change_id""",
                (entity_type, entity_id, field, source, now(), actor["id"]))


def listing(con, viewer, status=None, nursery_id=None, actor_role=None, needs_review=None, limit=200):
    """Changes the viewer may see, newest first: everything for admins, their own nurseries for team members."""
    where, args = ["1=1"], []
    if viewer["role"] == "member":
        teams = list(viewer["memberships"])
        where.append(f"c.nursery_id in ({', '.join('?' * len(teams)) or 'null'})")
        args += teams
    elif viewer["role"] != "admin":
        raise Forbidden("only admins and nursery teams can see changes")
    for col, val in (("c.status", status), ("c.nursery_id", nursery_id), ("c.actor_role", actor_role)):
        if val:
            where.append(f"{col}=?")
            args.append(val)
    if needs_review is not None:
        where.append("c.needs_review=?")
        args.append(int(needs_review))
    rows = q(con, f"""select c.*, coalesce(u.name, c.actor) actor_name, coalesce(dd.name, c.decided_by) decided_by_name,
        nd.display_name nursery_name from changes c left join users u on u.id=c.actor left join users dd on dd.id=c.decided_by
        left join nursery_details nd on nd.nursery_id=c.nursery_id where {' and '.join(where)}
        order by c.created_at desc, c.rowid desc limit ?""", *args, limit)
    for r in rows:
        r["old_value"], r["new_value"] = loads(r["old_value"]), loads(r["new_value"])
        r["can_decide"] = r["status"] == "pending" and policy.can_decide_change(viewer, r["nursery_id"], r["entity_type"], r["field"])
    return rows


def _admin(user):
    """Forbidden unless the user is an admin."""
    if user["role"] != "admin":
        raise Forbidden("only admins can do this")
