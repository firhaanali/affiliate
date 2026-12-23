from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('videos', sa.Column('pre_edited', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('videos', sa.Column('mute_audio', sa.Boolean(), server_default=sa.false(), nullable=False))
    op.add_column('transcripts', sa.Column('visual_json', sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column('transcripts', 'visual_json')
    op.drop_column('videos', 'mute_audio')
    op.drop_column('videos', 'pre_edited')
