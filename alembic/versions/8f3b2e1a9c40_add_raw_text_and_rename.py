"""Add raw_text and rename raw_text_path to filename

Revision ID: 8f3b2e1a9c40
Revises: d2620b7862ec
Create Date: 2026-08-04 10:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '8f3b2e1a9c40'
down_revision: Union[str, Sequence[str], None] = 'd2620b7862ec'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('resume', sa.Column('filename', sa.String(length=500), nullable=True))
    op.add_column('resume', sa.Column('raw_text', sa.Text(), nullable=True))
    # Preserve existing data: raw_text_path held the uploaded file name
    op.execute('UPDATE resume SET filename = raw_text_path')
    op.drop_column('resume', 'raw_text_path')


def downgrade() -> None:
    """Downgrade schema."""
    op.add_column('resume', sa.Column('raw_text_path', sa.String(length=500), nullable=True))
    op.execute('UPDATE resume SET raw_text_path = filename')
    op.drop_column('resume', 'raw_text')
    op.drop_column('resume', 'filename')
