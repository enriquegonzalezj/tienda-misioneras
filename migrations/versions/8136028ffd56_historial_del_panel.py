"""historial del panel

Tarea 8.9: tabla admin_activity, el historial de cambios del panel (qué cuenta
hizo qué y cuándo). Solo crea una tabla nueva: no toca ninguna tabla que ya
exista ni sus datos. Generada con flask db migrate y revisada a mano (Alembic
detectó solo esta tabla).

En Render se aplica sola con el push (preDeployCommand: flask db upgrade); en
local, pipenv run upgrade.

Revision ID: 8136028ffd56
Revises: 93df31029044
Create Date: 2026-12-09 15:28:28.088783

"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = '8136028ffd56'
down_revision = '93df31029044'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('admin_activity',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('user_id', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('action', sa.String(length=40), nullable=False),
    sa.Column('target_type', sa.String(length=20), nullable=True),
    sa.Column('target_id', sa.Integer(), nullable=True),
    sa.Column('target_label', sa.String(length=200), nullable=True),
    sa.Column('details', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.CheckConstraint("action ~ '^[a-z_]+\\.[a-z_]+$'", name=op.f('ck_admin_activity_action_format')),
    sa.CheckConstraint("target_type IS NULL OR target_type IN ('product', 'category', 'shipping_method', 'campaign', 'order')", name=op.f('ck_admin_activity_target_type_valid')),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_admin_activity_user_id_users'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('pk_admin_activity'))
    )
    with op.batch_alter_table('admin_activity', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_admin_activity_action'), ['action'], unique=False)
        batch_op.create_index('ix_admin_activity_created_at_id', ['created_at', 'id'], unique=False)
        batch_op.create_index(batch_op.f('ix_admin_activity_user_id'), ['user_id'], unique=False)


def downgrade():
    with op.batch_alter_table('admin_activity', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_admin_activity_user_id'))
        batch_op.drop_index('ix_admin_activity_created_at_id')
        batch_op.drop_index(batch_op.f('ix_admin_activity_action'))

    op.drop_table('admin_activity')
