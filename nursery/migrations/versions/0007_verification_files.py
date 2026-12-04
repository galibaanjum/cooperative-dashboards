"""Verification files (a photo or scan of an ID or USDA card) attached to a team access request.

They are kept only while the request is open: deciding the request deletes them, and so does leaving it unconfirmed
for a week. Only the people who can decide the request can open them.
"""
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""CREATE TABLE access_request_files(id varchar primary key,
      request_id varchar not null references access_requests(id) on delete cascade,
      filename varchar not null, content_type varchar not null, size integer not null, data blob not null,
      created_at varchar not null)""")
    op.execute("CREATE INDEX ix_access_request_files_request ON access_request_files(request_id)")


def downgrade():
    op.execute("DROP TABLE access_request_files")
