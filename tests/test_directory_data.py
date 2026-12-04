"""Checks on the directory content itself, so an edit or export can't quietly break what the research established."""
import json
import re

import pytest

from nursery.config import SNAPSHOT


@pytest.fixture(scope="module")
def tables():
    return json.loads(SNAPSHOT.read_text())["tables"]


def test_every_registry_row_is_kept_with_its_original_name(tables):
    assert len(tables["nurseries"]) == 59
    assert all(d["original_name"] for d in tables["nursery_details"])


def test_official_acronym_and_t3_prefix_stay_separate(tables):
    details = {d["nursery_id"]: d for d in tables["nursery_details"]}
    for n in tables["nurseries"]:
        d = details[n["id"]]
        assert d["acronym_display"] in ("", n["official_acronym"], d["registry_acronym"])
        if n["official_acronym"]:
            assert d["acronym_display"] == n["official_acronym"]
    row4 = next(n for n in tables["nurseries"] if n["source_slno"] == "4.0")
    assert (details[row4["id"]]["acronym_display"], row4["t3_prefix"]) == ("WRSWWN", "WRSWN")


def test_t3_folder_ids_are_crop_specific(tables):
    assert [(t["crop"], t["folder_name"]) for t in tables["t3_folder_summary"] if t["folder_id"] == "6207"] == \
        [("wheat", "Southern Regional Performance Nursery")]
    assert len(tables["t3_folder_summary"]) == len(tables["external_mappings"])


def test_research_proposals_are_assessed_but_never_auto_approved(tables):
    assert len(tables["proposals"]) == 13 and {p["status"] for p in tables["proposals"]} == {"pending"}
    for x in tables["proposal_dispositions"]:
        assert "not human review" in x["assessed_by"] and all(s["excerpt"] for s in x["sources"])


def test_former_roles_are_separate_from_current_ones(tables):
    slno = {n["id"]: n["source_slno"] for n in tables["nurseries"]}
    assert sorted(slno[a["nursery_id"]] for a in tables["appointments"] if a["display_group"] == "history") == ["105.0", "106.0"]
    assert all(a["display_group"] for a in tables["appointments"])


def test_people_are_not_duplicated(tables):
    names = [p["display_name"] for p in tables["person_details"] if not p["merged_into"]]
    assert len(names) == len(set(names))


def test_no_placeholder_text_in_display_fields(tables):
    bad = re.compile(r"\b(unknown|undated|not found|not established|tbd)\b", re.I)
    values = [d[k] for d in tables["nursery_details"] for k in ("display_name", "acronym_display", "registry_state", "description")]
    values += [p[k] for p in tables["person_details"] for k in ("display_name", "institution", "institution_location")]
    values += [a["period_label"] for a in tables["appointments"]]
    assert not [v for v in values if bad.search(v or "")]


def test_review_items_keep_their_sources(tables):
    cats = {}
    for r in tables["review_items"]:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    assert cats["Pending proposal"] == 13 and cats["Workbook conflict"] == 3 and cats["Prior research finding"] == 219
    assert all(r["source_url"] for r in tables["review_items"] if r["category"] == "Pending proposal")
