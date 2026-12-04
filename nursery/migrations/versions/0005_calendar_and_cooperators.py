"""Cooperators, the nursery calendar, planting season and a removable flag on contacts.

event_types and calendar_templates are reference data. Template months describe a typical fall- or spring-planted
nursery and are always marked as not confirmed; a nursery shows them only once its planting season is recorded.
nursery_events hold dates that are sourced or confirmed for one nursery.
"""
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

EVENT_TYPES = [
    ("call_for_entries", "Call for entries", "Coordinator asks breeders to nominate lines", 1),
    ("entries_due", "Entries due", "Nominations and entry lists due to the coordinator", 2),
    ("seed_due", "Seed due", "Seed of entries due to the coordinator", 3),
    ("seed_sent", "Seed sent to cooperators", "Coordinator distributes seed packets", 4),
    ("planting", "Planting", "Cooperators plant the nursery", 5),
    ("harvest", "Harvest", "Cooperators harvest plots", 6),
    ("pheno_data_due", "Phenotypic data", "Field data collected and returned to the coordinator", 7),
    ("geno_data", "Genotype data", "Genotyping results available", 8),
    ("report", "Annual report", "Coordinator publishes the annual report", 9),
    ("t3_submission", "T3 submission reminder", "Data loaded or due in the Triticeae Toolbox", 10),
    ("directory_checkin", "Directory check-in", "Coordinator confirms the directory entry is current", 11),
]

# (planting, event_type, month_start, month_end)
TEMPLATES = [
    ("fall", "call_for_entries", 7, 7), ("fall", "entries_due", 8, 8), ("fall", "seed_due", 8, 9),
    ("fall", "seed_sent", 9, 9), ("fall", "planting", 9, 10), ("fall", "harvest", 6, 7),
    ("fall", "pheno_data_due", 8, 10), ("fall", "report", 12, 1), ("fall", "t3_submission", 11, 12),
    ("spring", "call_for_entries", 1, 1), ("spring", "entries_due", 2, 2), ("spring", "seed_due", 2, 3),
    ("spring", "seed_sent", 3, 3), ("spring", "planting", 4, 5), ("spring", "harvest", 8, 9),
    ("spring", "pheno_data_due", 9, 11), ("spring", "report", 1, 2), ("spring", "t3_submission", 12, 1),
]


def upgrade():
    op.execute("""CREATE TABLE cooperators(id varchar primary key, nursery_id varchar not null references nurseries(id),
      name varchar not null, institution varchar not null, location varchar not null, email varchar not null,
      active integer not null default 1, source varchar not null, created_at varchar not null)""")
    op.execute("CREATE INDEX ix_cooperators_nursery ON cooperators(nursery_id)")
    op.execute("""CREATE TABLE event_types(id varchar primary key, label varchar not null, description varchar not null,
      sort integer not null)""")
    op.execute("""CREATE TABLE calendar_templates(planting varchar not null check (planting in ('fall','spring')),
      event_type varchar not null references event_types(id), month_start integer not null, month_end integer not null,
      primary key (planting, event_type))""")
    op.execute("""CREATE TABLE nursery_events(id varchar primary key, nursery_id varchar not null references nurseries(id),
      event_type varchar not null references event_types(id), month_start integer not null, month_end integer not null,
      detail varchar not null, status varchar not null check (status in ('sourced','confirmed')),
      source varchar not null, active integer not null default 1, created_at varchar not null)""")
    op.execute("CREATE INDEX ix_nursery_events_nursery ON nursery_events(nursery_id)")
    op.execute("ALTER TABLE nursery_details ADD COLUMN planting varchar not null default ''")
    op.execute("ALTER TABLE contacts ADD COLUMN active integer not null default 1")
    for row in EVENT_TYPES:
        op.execute("INSERT INTO event_types VALUES ('%s','%s','%s',%d)" % row)
    for row in TEMPLATES:
        op.execute("INSERT INTO calendar_templates VALUES ('%s','%s',%d,%d)" % row)


def downgrade():
    for t in ("nursery_events", "calendar_templates", "event_types", "cooperators"):
        op.execute(f"DROP TABLE {t}")
