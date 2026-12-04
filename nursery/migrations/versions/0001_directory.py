"""Core directory tables: nurseries, people, roles, contacts, T3 mappings and the research proposals."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('nurseries',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('source_slno', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('crops', sa.JSON(), nullable=False),
    sa.Column('aliases', sa.JSON(), nullable=False),
    sa.Column('region', sa.String(), nullable=False),
    sa.Column('purpose', sa.Text(), nullable=False),
    sa.Column('activity', sa.String(), nullable=False),
    sa.Column('official_acronym', sa.String(), nullable=False),
    sa.Column('t3_prefix', sa.String(), nullable=False),
    sa.Column('version', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('organizations',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('url', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('people',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('name', sa.String(), nullable=False),
    sa.Column('profile_url', sa.String(), nullable=False),
    sa.Column('identity_status', sa.String(), nullable=False),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('appointments',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('nursery_id', sa.String(), nullable=False),
    sa.Column('person_id', sa.String(), nullable=False),
    sa.Column('organization_id', sa.String(), nullable=True),
    sa.Column('role', sa.String(), nullable=False),
    sa.Column('temporal_status', sa.String(), nullable=False),
    sa.Column('start_date', sa.String(), nullable=True),
    sa.Column('end_date', sa.String(), nullable=True),
    sa.Column('evidence_status', sa.String(), nullable=False),
    sa.Column('source_refs', sa.JSON(), nullable=False),
    sa.Column('publication_status', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['nursery_id'], ['nurseries.id'], ),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], ),
    sa.ForeignKeyConstraint(['person_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('contacts',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('person_id', sa.String(), nullable=False),
    sa.Column('kind', sa.String(), nullable=False),
    sa.Column('value', sa.String(), nullable=False),
    sa.Column('evidence_status', sa.String(), nullable=False),
    sa.Column('publication_status', sa.String(), nullable=False),
    sa.Column('source_refs', sa.JSON(), nullable=False),
    sa.Column('checked_at', sa.String(), nullable=True),
    sa.ForeignKeyConstraint(['person_id'], ['people.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('external_mappings',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('nursery_id', sa.String(), nullable=False),
    sa.Column('crop', sa.String(), nullable=False),
    sa.Column('object_type', sa.String(), nullable=False),
    sa.Column('external_id', sa.String(), nullable=False),
    sa.Column('url', sa.String(), nullable=False),
    sa.Column('identity_status', sa.String(), nullable=False),
    sa.Column('membership_status', sa.String(), nullable=False),
    sa.Column('source_refs', sa.JSON(), nullable=False),
    sa.Column('publication_status', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['nursery_id'], ['nurseries.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('nursery_id', 'crop', 'object_type', 'external_id')
    )
    op.create_table('proposals',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('nursery_id', sa.String(), nullable=False),
    sa.Column('field', sa.String(), nullable=False),
    sa.Column('proposed_value', sa.JSON(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('source_refs', sa.JSON(), nullable=False),
    sa.Column('contributor', sa.String(), nullable=False),
    sa.Column('base_version', sa.Integer(), nullable=False),
    sa.Column('status', sa.String(), nullable=False),
    sa.Column('created_at', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['nursery_id'], ['nurseries.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_table('revisions',
    sa.Column('id', sa.String(), nullable=False),
    sa.Column('proposal_id', sa.String(), nullable=False),
    sa.Column('reviewer', sa.String(), nullable=False),
    sa.Column('decision', sa.String(), nullable=False),
    sa.Column('reason', sa.Text(), nullable=False),
    sa.Column('previous_value', sa.JSON(), nullable=True),
    sa.Column('accepted_value', sa.JSON(), nullable=True),
    sa.Column('created_at', sa.String(), nullable=False),
    sa.ForeignKeyConstraint(['proposal_id'], ['proposals.id'], ),
    sa.PrimaryKeyConstraint('id')
    )


def downgrade():
    op.drop_table('revisions')
    op.drop_table('proposals')
    op.drop_table('external_mappings')
    op.drop_table('contacts')
    op.drop_table('appointments')
    op.drop_table('people')
    op.drop_table('organizations')
    op.drop_table('nurseries')
