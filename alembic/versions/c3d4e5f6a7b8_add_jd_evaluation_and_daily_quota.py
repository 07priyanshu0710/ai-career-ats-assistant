"""Add jdevaluation table

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-18 17:45:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c3d4e5f6a7b8'
down_revision: Union[str, Sequence[str], None] = 'b2c3d4e5f6a7'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'jdevaluation',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('resume_id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('jd_hash', sa.String(length=64), nullable=False),
        sa.Column('job_description_preview', sa.String(length=120), nullable=False),
        sa.Column('job_description', sa.Text(), nullable=False),
        sa.Column('match_score', sa.Float(), nullable=False),
        sa.Column('deterministic_score', sa.Float(), nullable=True),
        sa.Column('evaluation_reasoning', sa.Text(), nullable=False),
        sa.Column('matched_skills', sa.JSON(), nullable=False),
        sa.Column('missing_keywords', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['resume_id'], ['resume.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['user_id'], ['user.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_jdevaluation_id'), 'jdevaluation', ['id'], unique=False)
    op.create_index(op.f('ix_jdevaluation_resume_id'), 'jdevaluation', ['resume_id'], unique=False)
    op.create_index(op.f('ix_jdevaluation_user_id'), 'jdevaluation', ['user_id'], unique=False)
    op.create_index(op.f('ix_jdevaluation_jd_hash'), 'jdevaluation', ['jd_hash'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_jdevaluation_jd_hash'), table_name='jdevaluation')
    op.drop_index(op.f('ix_jdevaluation_user_id'), table_name='jdevaluation')
    op.drop_index(op.f('ix_jdevaluation_resume_id'), table_name='jdevaluation')
    op.drop_index(op.f('ix_jdevaluation_id'), table_name='jdevaluation')
    op.drop_table('jdevaluation')
