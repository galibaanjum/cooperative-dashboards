"""The permission table: who may change what, and whether it applies now, applies with a notice, or waits."""
import pytest

from nursery import policy

NRPN, OTHER = "nursery-10", "nursery-11"
ADMIN = dict(role="admin", memberships={})
LEAD = dict(role="member", memberships={NRPN: "coordinator"})
CO_LEAD = dict(role="member", memberships={NRPN: "co_coordinator"})
TEAM = dict(role="member", memberships={NRPN: "cooperator"})
VIEWER = dict(role="viewer", memberships={})
PUBLIC = dict(role="public", memberships={})
SYSTEM = dict(role="system", memberships={})


@pytest.mark.parametrize("actor,nid,entity,field,expected", [
    (ADMIN, NRPN, "nursery", "display_name", "auto"),
    (ADMIN, NRPN, "t3_folder", "folder_url", "auto"),
    (LEAD, NRPN, "nursery", "description", "notify"),
    (LEAD, NRPN, "nursery", "*verified", "notify"),
    (LEAD, NRPN, "cooperator", "*create", "notify"),
    (LEAD, NRPN, "event", "month_start", "notify"),
    (CO_LEAD, NRPN, "event", "month_start", "notify"),
    (LEAD, NRPN, "nursery", "display_name", "approve"),
    (LEAD, NRPN, "nursery_codes", "official_acronym", "approve"),
    (LEAD, NRPN, "appointment", "*create", "approve"),
    (LEAD, NRPN, "contact", "value", "approve"),
    (LEAD, NRPN, "t3_folder", "folder_url", "approve"),
    (LEAD, OTHER, "nursery", "description", "forbidden"),
    (LEAD, None, "person", "display_name", "forbidden"),
    (TEAM, NRPN, "nursery", "description", "approve"),
    (TEAM, NRPN, "person", "display_name", "approve"),
    (TEAM, NRPN, "nursery", "*verified", "forbidden"),
    (TEAM, NRPN, "nursery_codes", "t3_prefix", "forbidden"),
    (VIEWER, NRPN, "nursery", "description", "forbidden"),
    (PUBLIC, NRPN, "nursery", "description", "forbidden"),
    (SYSTEM, NRPN, "t3_folder", "study_count", "auto"),
    (SYSTEM, NRPN, "t3_folder", "folder_name", "approve"),
    (SYSTEM, NRPN, "nursery", "description", "forbidden"),
])
def test_policy_table(actor, nid, entity, field, expected):
    assert policy.decide(actor, nid, entity, field) == expected


def test_unknown_fields_cannot_be_changed():
    with pytest.raises(LookupError):
        policy.decide(ADMIN, NRPN, "users", "role")


def test_who_decides_held_changes():
    assert policy.can_decide_change(ADMIN, NRPN, "appointment", "*create")
    assert policy.can_decide_change(LEAD, NRPN, "nursery", "description")
    assert not policy.can_decide_change(LEAD, NRPN, "appointment", "*create")
    assert not policy.can_decide_change(LEAD, OTHER, "nursery", "description")
    assert not policy.can_decide_change(TEAM, NRPN, "nursery", "description")


def test_who_decides_access_requests():
    assert policy.can_decide_access(ADMIN, NRPN, "coordinator")
    assert policy.can_decide_access(LEAD, NRPN, "breeder")
    assert not policy.can_decide_access(LEAD, NRPN, "co_coordinator")
    assert not policy.can_decide_access(LEAD, OTHER, "breeder")
    assert not policy.can_decide_access(TEAM, NRPN, "breeder")
