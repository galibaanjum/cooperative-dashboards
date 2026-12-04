"""T3 watcher: re-check every linked T3 folder against T3 and send differences through the change flow.

Two modes, both read-only:
  tree-only (default for live runs)  the public folder tree, fetched anonymously. Checks that each linked folder
      still exists, its name, its top-level program and how many trials sit under it. T3's BrAPI answers anonymous
      requests with 401 (checked 2026-12-03 on wheat, barley and oat), so seasons and locations are not refreshed here.
  full (--snapshot DIR)  compares against a complete inventory made by the authenticated R collector
      (code/refresh_research.R in the research repository), which also covers seasons and locations.
A live fetch writes its snapshot to a new timestamped run directory and reuses it if the run is resumed.

Summaries are computed the same way the research build computed the stored ones: a study belongs to a folder when the folder is
among the ancestors of the study's trial node in the tree; seasons and locations come from the BrAPI study records;
parent_program is the folder's top ancestor. Folder ids are crop-specific.

Outcomes per linked folder (policy decides what applies):
  ok        all checked values match; provenance is refreshed (verified now, from this run)
  updated   study counts, seasons or locations differ -> system change, applied automatically (full mode)
  counts    tree-only: the number of trials differs; reported, not applied, because seasons and locations
            need the authenticated refresh to stay consistent with the count
  review    the folder was renamed or moved to another program -> change waiting for admin approval
  missing   the folder is not in the tree -> identity_status change waiting for admin approval
"""
import csv
import datetime
import json
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

from .. import changes
from .tree import Tree
from ..config import ROOT
from ..db import connect, now, one, q

ACTOR = dict(id="system:t3-watch", role="system", nurseries=[])
AGENT = "nursery-directory-t3-watch/1.0 (read-only)"
PAGE_SIZE = 1000
PAUSE = 1.0
STAT_FIELDS = ("study_count", "first_season", "last_season", "locations", "location_count")
LINK_FIELDS = ("folder_name", "parent_program")


def stamp():
    """The current UTC time for report headers."""
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def get_json(url, timeout=90):
    """Fetch and decode a JSON URL, identifying as a read-only client."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def _save(path, obj):
    """Write JSON through a temporary file so an interrupted run never leaves half a file."""
    tmp = path.with_suffix(".part")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    tmp.replace(path)


def collect_tree(run, crops, log=print):
    """Fetch the public folder tree per crop into run/inventory (anonymous), resuming any snapshot already saved."""
    inv = run / "inventory"
    inv.mkdir(parents=True, exist_ok=True)
    for crop in crops:
        path = inv / f"{crop}_tree.json"
        if not path.exists():
            url = f"https://{crop}.triticeaetoolbox.org/ajax/breeders/get_trials_with_folders_cached?type=trial"
            body = get_json(url)
            if not isinstance(body, dict) or not body.get("html"):
                raise RuntimeError(f"{crop}: folder tree unavailable (the site may require browser verification)")
            _save(path, dict(crop=crop, endpoint="tree", url=url, retrieved_at=stamp(), data=body, total=None))
            time.sleep(PAUSE)
        log(f"{crop}: tree snapshot ready")


def collect(run, crops, log=print):
    """Full anonymous collection. Kept for servers that allow anonymous BrAPI; T3 currently answers 401."""
    inv = run / "inventory"
    inv.mkdir(parents=True, exist_ok=True)
    for crop in crops:
        base = f"https://{crop}.triticeaetoolbox.org"
        info_path = inv / f"{crop}_serverinfo.json"
        if not info_path.exists():
            body = get_json(f"{base}/brapi/v2/serverinfo")
            calls = body.get("result", {}).get("calls") or []
            _save(info_path, dict(crop=crop, endpoint="serverinfo", url=f"{base}/brapi/v2/serverinfo", retrieved_at=stamp(),
                                  data=body["result"], total=len(calls)))
            time.sleep(PAUSE)
        calls = json.loads(info_path.read_text())["data"]["calls"]
        if not any(c.get("service") == "studies" and "GET" in (c.get("methods") or []) for c in calls):
            raise RuntimeError(f"{crop}: serverinfo does not advertise GET studies")
        st_path = inv / f"{crop}_studies.json"
        if not st_path.exists():
            url, page, rows, total = f"{base}/brapi/v2/studies", 0, [], None
            while True:
                body = get_json(f"{url}?pageSize={PAGE_SIZE}&page={page}")
                pg = body["metadata"]["pagination"]
                total, pages = pg["totalCount"], pg["totalPages"]
                rows += body["result"]["data"]
                log(f"{crop} studies page {page + 1}/{pages}")
                page += 1
                time.sleep(PAUSE)
                if page >= pages:
                    break
            ids = [str(r["studyDbId"]) for r in rows]
            if len(ids) != total or len(set(ids)) != total:
                raise RuntimeError(f"{crop}: received {len(ids)} studies ({len(set(ids))} distinct), server reported {total}")
            _save(st_path, dict(crop=crop, endpoint="studies", url=url, retrieved_at=stamp(), data=rows, total=total))
        tr_path = inv / f"{crop}_tree.json"
        if not tr_path.exists():
            url = f"{base}/ajax/breeders/get_trials_with_folders_cached?type=trial"
            body = get_json(url)
            if not isinstance(body, dict) or not body.get("html"):
                raise RuntimeError(f"{crop}: folder tree unavailable (the site may require browser verification)")
            _save(tr_path, dict(crop=crop, endpoint="tree", url=url, retrieved_at=stamp(), data=body, total=None))
            time.sleep(PAUSE)
        log(f"{crop}: snapshots ready")


def summarize(inv, crop, tree_only=False):
    """{folder_id: summary} for every folder in the crop's tree, computed the same way as the stored summaries.

    tree_only: count trial nodes under each folder instead of BrAPI study records; no seasons or locations."""
    tree_snap = json.loads((inv / f"{crop}_tree.json").read_text())
    t = Tree()
    t.feed(tree_snap["data"]["html"])
    nodes = {(n["type"], n["id"]): n for n in t.nodes}
    if tree_only:
        trials = defaultdict(int)
        for (typ, _), node in nodes.items():
            if typ == "trial":
                for atyp, fid, _ in node["ancestors"]:
                    if atyp == "folder":
                        trials[fid] += 1
        return ({fid: dict(folder_name=n["name"], parent_program=n["ancestors"][0][2] if n["ancestors"] else "", study_count=trials[fid])
                 for (typ, fid), n in nodes.items() if typ == "folder"}, dict(tree=tree_snap["retrieved_at"], studies=None, total=None))
    studies_snap = json.loads((inv / f"{crop}_studies.json").read_text())
    by_folder = defaultdict(list)
    for s in studies_snap["data"]:
        node = nodes.get(("trial", str(s["studyDbId"])))
        for typ, fid, _ in (node["ancestors"] if node else []):
            if typ == "folder":
                by_folder[fid].append(s)
    out = {}
    for (typ, fid), node in nodes.items():
        if typ != "folder":
            continue
        ss = by_folder.get(fid, [])
        seasons = sorted({x for s in ss for x in (s.get("seasons") or []) if x})
        locs = sorted({s["locationName"] for s in ss if s.get("locationName")})
        out[fid] = dict(folder_name=node["name"], parent_program=node["ancestors"][0][2] if node["ancestors"] else "",
                        study_count=len(ss), first_season=seasons[0] if seasons else "", last_season=seasons[-1] if seasons else "",
                        locations=locs, location_count=len(locs))
    return out, dict(tree=tree_snap["retrieved_at"], studies=studies_snap["retrieved_at"], total=studies_snap.get("total"))


def compare(con, inv, run_label, apply=True, tree_only=False):
    """Compare every linked folder with the snapshot; submit changes when apply=True. Returns report rows."""
    checked = ("study_count",) + LINK_FIELDS if tree_only else STAT_FIELDS + LINK_FIELDS
    rows = q(con, "select * from t3_folder_summary order by crop, nursery_id")
    names = {r["nursery_id"]: r["display_name"] for r in q(con, "select nursery_id, display_name from nursery_details")}
    cache, report = {}, []
    for r in rows:
        crop = r["crop"]
        if crop not in cache:
            cache[crop] = summarize(inv, crop, tree_only)
        summary, when = cache[crop]
        eid = f"{r['nursery_id']}:{crop}:{r['folder_id']}"
        source = (f"T3 {crop} public folder tree {when['tree']} ({run_label})" if tree_only else
                  f"T3 {crop} BrAPI studies {when['studies']} and folder tree {when['tree']} ({run_label})")
        current = dict(r, locations=json.loads(r["locations"]))
        new = summary.get(r["folder_id"])
        line = dict(nursery=names.get(r["nursery_id"], r["nursery_id"]), nursery_id=r["nursery_id"], crop=crop, folder_id=r["folder_id"],
                    folder_url=r["folder_url"], stored_name=r["folder_name"], t3_name=new["folder_name"] if new else "",
                    stored_studies=r["study_count"], t3_studies=new["study_count"] if new else "",
                    stored_seasons=f"{r['first_season']}–{r['last_season']}",
                    t3_seasons=f"{new['first_season']}–{new['last_season']}" if new and not tree_only else "",
                    differences="", outcome="", change_ids="")
        if new is None:
            line["outcome"], line["differences"] = "missing", "folder not in the T3 tree"
            if apply and current["identity_status"] != "missing_from_t3_tree":
                line["change_ids"] = _submit(con, eid, "identity_status", current["identity_status"], "missing_from_t3_tree", source,
                                             "Folder no longer appears in the public T3 folder tree")
        else:
            diffs = [f for f in checked if current[f] != new[f]]
            line["differences"] = "; ".join(f"{f}: {_short(current[f])} → {_short(new[f])}" for f in diffs)
            line["outcome"] = ("review" if any(f in LINK_FIELDS for f in diffs) else ("counts" if tree_only else "updated") if diffs else "ok")
            submit = [f for f in diffs if not (tree_only and f == "study_count")]
            if apply:
                ids = [_submit(con, eid, f, current[f], new[f], source, "T3 watcher") for f in submit]
                line["change_ids"] = " ".join(i for i in ids if i)
                for f in checked:
                    if f not in diffs:
                        changes.verify(con, ACTOR, "t3_folder", eid, f, source)
        report.append(line)
    return report


def _short(v):
    """A short display form of a value for the report; long lists show the first three items."""
    return ", ".join(v[:3]) + (f" (+{len(v) - 3})" if len(v) > 3 else "") if isinstance(v, list) else str(v)


def _submit(con, eid, field, old, new, source, note):
    """Skip if the same change is already waiting for approval."""
    dup = one(con, "select id, new_value from changes where status='pending' and entity_type='t3_folder' and entity_id=? and field=?", eid, field)
    if dup and json.loads(dup["new_value"]) == new:
        return dup["id"]
    return changes.submit(con, ACTOR, "t3_folder", eid, field, old, new, note=note, source=source)["id"]


def write_report(run, report, meta):
    """Write link_audit.csv and LINK_AUDIT.md for the run."""
    run.mkdir(parents=True, exist_ok=True)
    with (run / "link_audit.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(report[0]))
        w.writeheader()
        w.writerows(report)
    counts = defaultdict(int)
    for r in report:
        counts[r["outcome"]] += 1
    lines = [f"# T3 link audit · {meta['label']}", "", f"Checked {len(report)} linked folders ({meta['mode']}).", "",
             "| Outcome | Folders | Meaning |", "|---|---|---|",
             f"| ok | {counts['ok']} | " + ("folder present; name, program and trial count match" if meta["tree_only"]
                                             else "name, program, study count, seasons and locations all match") + " |",
             f"| updated | {counts['updated']} | study count, seasons or locations changed (applied automatically) |",
             f"| counts | {counts['counts']} | number of trials under the folder changed (reported; refresh seasons and locations with the authenticated collector) |",
             f"| review | {counts['review']} | folder renamed or moved to another program (waits for an admin) |",
             f"| missing | {counts['missing']} | folder not in the T3 tree (waits for an admin) |", "",
             "Snapshots: " + "; ".join(f"{c}: " + (f"studies {w['studies']} ({w['total']} records), " if w["studies"] else "") + f"tree {w['tree']}"
                                       for c, w in meta["when"].items()), "",
             ("Mode: tree only (anonymous). Checked folder presence, name, program and trial count; seasons and locations were "
              "not refreshed because T3 BrAPI requires sign-in." if meta["tree_only"] else "Mode: full inventory."), "",
             "Membership in a folder is not independent identity verification: an `ok` row means the linked folder still "
             "exists and its contents match, not that the folder was re-established as this nursery's.", "",
             "| Nursery | Crop | Folder | Outcome | Differences |", "|---|---|---|---|---|"]
    lines += [f"| {r['nursery']} | {r['crop']} | [{r['folder_id']}]({r['folder_url']}) | {r['outcome']} | {r['differences']} |"
              for r in sorted(report, key=lambda r: (r["outcome"] == "ok", r["crop"], r["nursery"]))]
    (run / "LINK_AUDIT.md").write_text("\n".join(lines) + "\n")
    return {k: v for k, v in counts.items() if v}


def run_watch(db=None, run=None, snapshot=None, apply=True, tree_only=None, log=print):
    """snapshot: an existing inventory directory to compare against instead of fetching (no requests are made).
    Without a snapshot the run fetches the public tree and is tree-only."""
    tree_only = (not snapshot) if tree_only is None else tree_only
    run = Path(run or ROOT / "runs" / f"t3-watch-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")
    with connect(db=db) as con:
        crops = sorted({r["crop"] for r in q(con, "select distinct crop from t3_folder_summary")})
    if snapshot:
        inv = Path(snapshot)
    else:
        collect_tree(run, crops, log)
        inv = run / "inventory"
    label = f"{'snapshot ' + str(inv) if snapshot else 'run ' + run.name}"
    with connect(write=apply, db=db) as con:
        report = compare(con, inv, label, apply=apply, tree_only=tree_only)
        if apply:
            con.commit()
    when = {}
    for crop in crops:
        t = json.loads((inv / f"{crop}_tree.json").read_text())["retrieved_at"]
        s = {} if tree_only else json.loads((inv / f"{crop}_studies.json").read_text())
        when[crop] = dict(tree=t, studies=s.get("retrieved_at"), total=s.get("total"))
    counts = write_report(run, report, dict(label=label, when=when, tree_only=tree_only,
                                            mode="changes submitted" if apply else "dry run, nothing changed"))
    (run / "run.json").write_text(json.dumps(dict(finished_at=now(), apply=apply, tree_only=tree_only, snapshot=str(inv), counts=counts), indent=2))
    return run, counts, report
