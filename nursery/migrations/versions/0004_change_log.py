"""Change log and field provenance.

changes           every edit, applied or pending, with the old and new value. Undo adds a row that points back.
field_provenance  where each current value came from and when it was last verified.
"""
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE changes(
        id varchar primary key,
        created_at varchar not null,
        actor varchar not null,
        actor_role varchar not null,
        nursery_id varchar references nurseries(id),
        entity_type varchar not null,
        entity_id varchar not null,
        field varchar not null,
        kind varchar not null check (kind in ('update','create','confirm','undo')),
        old_value json,
        new_value json,
        source varchar not null,
        note text not null,
        policy varchar not null check (policy in ('auto','notify','approve')),
        status varchar not null check (status in ('applied','pending','rejected','reverted')),
        decided_by varchar,
        decided_at varchar,
        decision_note text not null default '',
        reverts_id varchar references changes(id),
        needs_review integer not null default 0,
        reviewed_by varchar,
        reviewed_at varchar)""")
    op.execute("CREATE INDEX ix_changes_status ON changes(status, created_at)")
    op.execute("CREATE INDEX ix_changes_nursery ON changes(nursery_id, created_at)")
    op.execute("CREATE INDEX ix_changes_entity ON changes(entity_type, entity_id, field)")
    op.execute("""CREATE TABLE field_provenance(
        entity_type varchar not null,
        entity_id varchar not null,
        field varchar not null,
        source varchar not null,
        verified_at varchar not null,
        verified_by varchar not null,
        change_id varchar references changes(id),
        primary key (entity_type, entity_id, field))""")


def downgrade():
    op.execute("DROP TABLE field_provenance")
    op.execute("DROP TABLE changes")
