from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0007'
down_revision: Union[str, None] = '0006'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'product_sales',
        sa.Column('sku', sa.String(64), sa.ForeignKey('products.sku', ondelete='CASCADE'), primary_key=True),
        sa.Column('day', sa.Date(), primary_key=True),
        sa.Column('units', sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table('product_sales')
