"""Accounts: users, nursery team memberships, access requests, sign-in tokens and sessions.

Tokens and session ids are stored only as SHA-256 hashes.
"""
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None

TEAM_ROLES = "('coordinator','co_coordinator','cooperator','breeder','data_contact')"


def upgrade():
    op.execute("""CREATE TABLE users(
        id varchar primary key,
        email varchar not null unique,
        name varchar not null,
        role varchar not null check (role in ('admin','member','viewer')),
        active integer not null default 1,
        created_at varchar not null,
        created_by varchar not null,
        last_login_at varchar)""")
    op.execute(f"""CREATE TABLE memberships(
        user_id varchar not null references users(id),
        nursery_id varchar not null references nurseries(id),
        team_role varchar not null check (team_role in {TEAM_ROLES}),
        granted_by varchar not null,
        granted_at varchar not null,
        primary key (user_id, nursery_id))""")
    op.execute(f"""CREATE TABLE access_requests(
        id varchar primary key,
        email varchar not null,
        name varchar not null,
        institution varchar not null,
        nursery_id varchar not null references nurseries(id),
        team_role varchar not null check (team_role in {TEAM_ROLES}),
        message text not null,
        status varchar not null check (status in ('unverified','pending','approved','denied')),
        matched_record varchar not null default '',
        token_hash varchar,
        created_at varchar not null,
        verified_at varchar,
        decided_by varchar,
        decided_at varchar,
        decision_note text not null default '')""")
    op.execute("CREATE INDEX ix_access_requests_status ON access_requests(status, nursery_id)")
    op.execute("""CREATE TABLE login_tokens(
        token_hash varchar primary key,
        user_id varchar not null references users(id),
        created_at varchar not null,
        expires_at varchar not null,
        used_at varchar)""")
    op.execute("CREATE INDEX ix_login_tokens_user ON login_tokens(user_id, created_at)")
    op.execute("""CREATE TABLE sessions(
        id_hash varchar primary key,
        user_id varchar not null references users(id),
        created_at varchar not null,
        expires_at varchar not null,
        revoked_at varchar)""")
    op.execute("CREATE INDEX ix_sessions_user ON sessions(user_id)")


def downgrade():
    for table in ("sessions", "login_tokens", "access_requests", "memberships", "users"):
        op.execute(f"DROP TABLE {table}")
