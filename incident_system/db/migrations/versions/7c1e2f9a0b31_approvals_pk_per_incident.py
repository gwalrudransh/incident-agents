"""approvals: primary key (incident_id, action_id)

Revision ID: 7c1e2f9a0b31
Revises: 5a732a013abb
"""

from alembic import op

revision = "7c1e2f9a0b31"
down_revision = "5a732a013abb"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_constraint("approvals_pkey", "approvals", type_="primary")
    op.drop_index("ix_approvals_incident_id", table_name="approvals")
    op.create_primary_key("approvals_pkey", "approvals", ["incident_id", "action_id"])


def downgrade() -> None:
    op.drop_constraint("approvals_pkey", "approvals", type_="primary")
    op.create_index("ix_approvals_incident_id", "approvals", ["incident_id"])
    op.create_primary_key("approvals_pkey", "approvals", ["action_id"])
