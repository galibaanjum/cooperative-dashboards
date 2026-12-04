"""Directory snapshot: the published content of the database as one JSON file (data/directory.json).

The snapshot holds the directory itself (nurseries, people, roles, contacts, T3 links, calendar, cooperators, research
review and provenance) and never accounts, sessions, access requests or the change log. It is what a new
installation loads, what the public site is built from, and what gets committed when the directory changes.
Rows are sorted by primary key and keys are sorted, so a commit diff shows exactly what changed.
"""
import json

from .db import connect, q

FORMAT = 1
# Load order respects foreign keys.
TABLES = ["nurseries", "organizations", "people", "person_details", "nursery_details", "appointments", "contacts",
          "external_mappings", "t3_folder_summary", "t3_candidate_folders", "source_person_occurrences", "proposals",
          "revisions", "proposal_dispositions", "review_items", "review_notes", "cooperators", "nursery_events",
          "field_provenance"]


def _columns(con, table):
    """A table's columns, its primary key columns (used to order rows), and its JSON columns."""
    info = con.execute(f'pragma table_info("{table}")').fetchall()
    cols = [r[1] for r in info]
    keys = [r[1] for r in sorted(info, key=lambda r: r[5]) if r[5]] or cols
    json_cols = {r[1] for r in info if (r[2] or "").lower() == "json"}
    return cols, keys, json_cols


def export(path, db=None):
    """Write the directory tables to path as sorted, indented JSON so diffs stay small. Returns row counts."""
    out = {"format": FORMAT, "tables": {}}
    with connect(db=db) as con:
        for table in TABLES:
            cols, keys, json_cols = _columns(con, table)
            rows = q(con, f'select * from "{table}" order by {", ".join(keys)}')
            for r in rows:
                for c in json_cols:
                    r[c] = json.loads(r[c]) if r[c] is not None else None
                if table == "field_provenance":
                    r["change_id"] = None  # the change log isn't part of the snapshot
            out["tables"][table] = rows
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
    return {t: len(r) for t, r in out["tables"].items()}


def load(path, db=None):
    """Load a snapshot into a freshly migrated, empty database."""
    data = json.loads(path.read_text())
    if data.get("format") != FORMAT:
        raise ValueError(f"unsupported snapshot format {data.get('format')!r}")
    with connect(write=True, db=db) as con:
        if con.execute("select count(*) from nurseries").fetchone()[0]:
            raise RuntimeError("the database already has directory data; load a snapshot only into a new database")
        for table in TABLES:
            rows = data["tables"].get(table, [])
            if not rows:
                continue
            cols, _, json_cols = _columns(con, table)
            use = [c for c in cols if c in rows[0]]
            con.executemany(f'insert into "{table}" ({", ".join(use)}) values ({", ".join("?" * len(use))})',
                            [[json.dumps(r[c]) if c in json_cols and r[c] is not None else r[c] for c in use] for r in rows])
        con.commit()
    return {t: len(r) for t, r in data["tables"].items()}
