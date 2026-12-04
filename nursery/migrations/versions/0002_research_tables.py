"""Tables added by the research build: display details, T3 folder summaries, source records and review items."""
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

TABLES = {
    'person_details': '''CREATE TABLE person_details(person_id varchar primary key references people(id), display_name varchar not null,
      sort_key varchar not null, institution varchar not null, institution_location varchar not null,
      location_basis varchar not null, merged_into varchar, origin varchar not null, in_source_workbooks integer not null)''',
    'nursery_details': '''CREATE TABLE nursery_details(nursery_id varchar primary key references nurseries(id), display_name varchar not null,
      original_name varchar not null, registry_acronym varchar not null, registry_acronym_note varchar not null,
      acronym_display varchar not null, acronym_basis varchar not null, registry_state varchar not null,
      description varchar not null, description_source varchar not null, description_date varchar not null,
      documented_region varchar not null, documented_region_source varchar not null, website_url varchar not null,
      scope_category varchar not null, duplicate_group varchar not null, duplicate_note varchar not null,
      aliases json not null, report_links json not null, workbook_comment varchar not null, registry_fields json not null)''',
    'source_person_occurrences': '''CREATE TABLE source_person_occurrences(id varchar primary key, person_id varchar not null references people(id),
      workbook varchar not null, sheet varchar not null, row integer not null, column_name varchar not null,
      nursery_slno varchar, original_name varchar not null, original_affiliation varchar not null,
      original_email varchar not null, reconciliation_reason varchar not null)''',
    't3_folder_summary': '''CREATE TABLE t3_folder_summary(nursery_id varchar not null references nurseries(id), crop varchar not null,
      folder_id varchar not null, folder_name varchar not null, folder_url varchar not null, parent_program varchar not null,
      study_count integer not null, first_season varchar not null, last_season varchar not null,
      locations json not null, location_count integer not null, identity_status varchar not null,
      primary key (nursery_id, crop, folder_id))''',
    't3_candidate_folders': '''CREATE TABLE t3_candidate_folders(nursery_id varchar not null references nurseries(id), crop varchar not null,
      folder_id varchar not null, folder_name varchar not null, folder_url varchar not null, program varchar not null,
      study_count integer not null, first_season varchar not null, last_season varchar not null, assessment varchar not null,
      reason text not null, primary key (nursery_id, crop, folder_id))''',
    'review_items': '''CREATE TABLE review_items(id varchar primary key, record_type varchar not null, record_id varchar not null,
      record_label varchar not null, field varchar not null, original_value text not null, researched_value text not null,
      source_url varchar not null, source_title varchar not null, source_date varchar not null, date_checked varchar not null,
      assessment varchar not null, role_period varchar not null, limitation text not null, next_action text not null,
      proposal_id varchar, category varchar not null)''',
    'review_notes': '''CREATE TABLE review_notes(id varchar primary key, review_item_id varchar not null references review_items(id),
      reviewer varchar not null, decision varchar not null, note text not null, created_at varchar not null)''',
    'proposal_dispositions': '''CREATE TABLE proposal_dispositions(proposal_id varchar primary key references proposals(id), disposition varchar not null,
      role_type varchar not null, period varchar not null, supported_claims text not null, not_supported text not null,
      sources json not null, recommendation text not null, conflicts text not null, assessed_by varchar not null,
      assessed_at varchar not null)''',
}

COLUMNS = [
    ("appointments", "role_kind varchar"),
    ("appointments", "period_label varchar"),
    ("appointments", "display_group varchar"),
    ("appointments", "basis varchar"),
    ("contacts", "basis varchar"),
]


def upgrade():
    for ddl in TABLES.values():
        op.execute(ddl)
    for table, column in COLUMNS:
        op.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


def downgrade():
    for name in reversed(list(TABLES)):
        op.execute(f"DROP TABLE {name}")
