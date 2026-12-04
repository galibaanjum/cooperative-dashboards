"""Permission rules: what each kind of user may change, and what happens when they do.

Outcomes for a change:
  auto       applied immediately
  notify     applied immediately and flagged for an admin to look over (and undo if needed)
  approve    held until someone allowed to decide approves it
  forbidden  refused

Actors are admins, members (people on a nursery team, with a team role per nursery), viewers, the public and
system jobs. The README's "Roles and permissions" section describes the same table in words; keep the two in step.
"""

TEAM_ROLES = {
    "coordinator": "Coordinator",
    "co_coordinator": "Co-coordinator",
    "cooperator": "Cooperator (grows the nursery)",
    "breeder": "Breeder (submits entries)",
    "data_contact": "Data contact",
}
LEADS = ("coordinator", "co_coordinator")

CATEGORY = {
    ("nursery", "description"): "nursery_info",
    ("nursery", "website_url"): "nursery_info",
    ("nursery", "planting"): "nursery_info",
    ("nursery", "documented_region"): "nursery_info",
    ("nursery", "display_name"): "nursery_identity",
    ("nursery", "*verified"): "confirm",
    ("nursery_codes", "*"): "nursery_identity",
    ("cooperator", "*"): "cooperators",
    ("event", "*"): "calendar",
    ("person", "*"): "people",
    ("contact", "*"): "people",
    ("appointment", "*"): "people",
    ("t3_folder", "study_count"): "t3_stats",
    ("t3_folder", "first_season"): "t3_stats",
    ("t3_folder", "last_season"): "t3_stats",
    ("t3_folder", "locations"): "t3_stats",
    ("t3_folder", "location_count"): "t3_stats",
    ("t3_folder", "*"): "t3_link",
}

LEAD = {"nursery_info": "notify", "cooperators": "notify", "calendar": "notify", "confirm": "notify",
        "people": "approve", "nursery_identity": "approve", "t3_link": "approve"}
TEAM = {"nursery_info": "approve", "cooperators": "approve", "calendar": "approve", "people": "approve"}
SYSTEM = {"t3_stats": "auto", "t3_link": "approve"}
LEAD_DECIDES = ("nursery_info", "cooperators", "calendar")


def category(entity_type, field):
    """The permission category of a field (nursery_info, people, t3_link, ...). LookupError if it isn't editable."""
    found = CATEGORY.get((entity_type, field)) or CATEGORY.get((entity_type, "*"))
    if not found:
        raise LookupError(f"{entity_type}.{field} cannot be changed here")
    return found


def team_role(actor, nursery_id):
    """The actor's team role on this nursery, or None."""
    return (actor.get("memberships") or {}).get(nursery_id)


def decide(actor, nursery_id, entity_type, field):
    """actor: dict with role ('admin', 'member', 'viewer', 'public', 'system') and memberships {nursery_id: team_role}."""
    cat = category(entity_type, field)
    role = actor["role"]
    if role == "admin":
        return "auto"
    if role == "system":
        return SYSTEM.get(cat, "forbidden")
    if role == "member" and nursery_id:
        level = team_role(actor, nursery_id)
        if level in LEADS:
            return LEAD.get(cat, "forbidden")
        if level:
            return TEAM.get(cat, "forbidden")
    return "forbidden"


def can_decide_change(actor, nursery_id, entity_type, field):
    """Admins decide everything; a nursery's coordinators decide their team's edits to day-to-day information."""
    if actor["role"] == "admin":
        return True
    return team_role(actor, nursery_id) in LEADS and category(entity_type, field) in LEAD_DECIDES


def can_decide_access(actor, nursery_id, requested_role):
    """Admins approve anyone; a nursery's coordinators approve cooperators, breeders and data contacts for it."""
    if actor["role"] == "admin":
        return True
    return team_role(actor, nursery_id) in LEADS and requested_role not in LEADS
