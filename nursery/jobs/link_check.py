"""Check that nursery websites and report links still answer. Read-only GET requests, one per second.

T3 folder links are checked by t3-watch through the folder tree instead: folder pages often answer with a browser
verification page, which says nothing about whether the folder exists.
"""
import csv
import datetime
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

from ..config import ROOT
from ..db import connect, q

AGENT = "Mozilla/5.0 (compatible; nursery-directory-link-check/1.0; read-only)"


def check(url, timeout=20):
    """GET a URL. Returns (HTTP status or None, final URL, failure reason)."""
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.geturl(), ""
    except urllib.error.HTTPError as e:
        return e.code, url, e.reason
    except Exception as e:  # DNS failure, timeout, TLS: record the kind of failure, keep going
        return None, url, type(e).__name__


def run_check(db=None, run=None, pause=1.0, log=print):
    """Check every nursery website and report link, writing links.csv and LINK_CHECK.md to a new run directory."""
    run = Path(run or ROOT / "runs" / f"link-check-{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}")
    run.mkdir(parents=True, exist_ok=True)
    with connect(db=db) as con:
        rows = q(con, "select nursery_id, display_name, website_url, report_links from nursery_details order by display_name")
    links = []
    for r in rows:
        if r["website_url"]:
            links.append((r, "website", r["website_url"]))
        links += [(r, "report", x["url"]) for x in json.loads(r["report_links"]) if x.get("url")]
    out, seen = [], {}
    for r, kind, url in links:
        if url not in seen:
            seen[url] = check(url)
            log(f"{seen[url][0]} {url}")
            time.sleep(pause)
        status, final, err = seen[url]
        out.append(dict(nursery=r["display_name"], nursery_id=r["nursery_id"], kind=kind, url=url, status=status or "",
                        outcome="ok" if status and status < 400 else "blocked" if status in (401, 403, 429) else "broken",
                        redirected_to=final if final != url else "", error=err, checked_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")))
    with (run / "links.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0]))
        w.writeheader()
        w.writerows(out)
    bad = [o for o in out if o["outcome"] != "ok"]
    lines = [f"# Website and report link check · {run.name}", "", f"{len(out)} links ({len(seen)} distinct), {len(out) - len(bad)} answered.",
             "", "`blocked` means the site refused an automated request (it may work in a browser); `broken` means an error or no answer.", ""]
    if bad:
        lines += ["| Nursery | Kind | Link | Outcome | Status |", "|---|---|---|---|---|"]
        lines += [f"| {o['nursery']} | {o['kind']} | {o['url']} | {o['outcome']} | {o['status'] or o['error']} |" for o in bad]
    (run / "LINK_CHECK.md").write_text("\n".join(lines) + "\n")
    return run, len(out), len(bad)
