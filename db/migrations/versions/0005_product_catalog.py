from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0005'
down_revision: Union[str, None] = '0004'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('products', sa.Column('catalog_slug', sa.String(200), nullable=True))
    op.add_column('products', sa.Column('full_name', sa.String(300), nullable=True))
    op.add_column('products', sa.Column('price_now', sa.Numeric(12, 0), nullable=True))
    op.add_column('products', sa.Column('discount_pct', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('stock', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('sold_90d', sa.Integer(), nullable=True))
    op.add_column('products', sa.Column('links', sa.JSON(), server_default=sa.text("'{}'"), nullable=False))
    op.add_column('products', sa.Column('image_url', sa.String(500), nullable=True))
    op.add_column('products', sa.Column('listed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_index('ix_products_catalog_slug', 'products', ['catalog_slug'], unique=True)


def downgrade() -> None:
    op.drop_index('ix_products_catalog_slug', table_name='products')
    for column in ('listed_at', 'image_url', 'links', 'sold_90d', 'stock', 'discount_pct', 'price_now',
                   'full_name', 'catalog_slug'):
        op.drop_column('products', column)
