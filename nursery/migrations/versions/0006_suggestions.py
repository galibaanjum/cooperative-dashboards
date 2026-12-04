"""Corrections suggested by visitors through the form on each nursery's page.

A suggestion is a message for an admin, not a change: whoever handles it makes the edit in the dashboard (so it goes
through the change log) and marks the suggestion resolved, or dismisses it.
"""
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE suggestions(id varchar primary key, nursery_id varchar not null references nurseries(id),
      name varchar not null, email varchar not null, message varchar not null,
      status varchar not null default 'open' check (status in ('open','resolved','dismissed')),
      created_at varchar not null, decided_by varchar, decided_at varchar, decision_note varchar not null default '')""")
    op.execute("CREATE INDEX ix_suggestions_status ON suggestions(status, created_at)")


def downgrade():
    op.execute("DROP TABLE suggestions")
