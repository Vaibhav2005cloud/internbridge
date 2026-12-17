"""Add email verification

Revision ID: 63a25328c329
Revises: 224dc4285067
Create Date: 2026-12-17 11:39:57.990518

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = '63a25328c329'
down_revision = '224dc4285067'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('email_verified', sa.Boolean(), nullable=True))
    op.execute(sa.text("UPDATE users SET email_verified = true"))
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.alter_column('email_verified', existing_type=sa.Boolean(), nullable=False)


def downgrade():
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('email_verified')
