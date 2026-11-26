from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0003'
down_revision: Union[str, None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column('products', 'price', existing_type=sa.Numeric(precision=12, scale=0), nullable=True)


def downgrade() -> None:
    op.execute("UPDATE products SET price = 0 WHERE price IS NULL")
    op.alter_column('products', 'price', existing_type=sa.Numeric(precision=12, scale=0), nullable=False)
