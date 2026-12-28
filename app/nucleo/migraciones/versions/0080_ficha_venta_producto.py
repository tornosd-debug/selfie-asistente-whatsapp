"""Ficha de venta de cada producto: marca, para qué sirve y argumentos de venta

Revision ID: 0080
Revises: 0079
Create Date: 2026-12-28
"""
from alembic import op
import sqlalchemy as sa


revision = '0080'
down_revision = '0079'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind())
    cols = {c['name'] for c in insp.get_columns('productos')}
    if 'ficha_marca' not in cols:
        op.add_column('productos', sa.Column('ficha_marca', sa.String(80), nullable=False, server_default=''))
    if 'para_que' not in cols:
        op.add_column('productos', sa.Column('para_que', sa.Text(), nullable=False, server_default=''))
    if 'argumentos' not in cols:
        op.add_column('productos', sa.Column('argumentos', sa.Text(), nullable=False, server_default=''))
    if 'ficha_revisar' not in cols:
        op.add_column('productos', sa.Column('ficha_revisar', sa.Boolean(), nullable=False, server_default=sa.false()))
    # Rellena la ficha de los productos que ya hay (nunca pisa una escrita a mano)
    from app.nucleo.fichas_producto import ficha_para
    bind = op.get_bind()
    t = sa.table('productos', sa.column('id', sa.Integer), sa.column('nombre', sa.String), sa.column('ficha_marca', sa.String),
                 sa.column('para_que', sa.Text), sa.column('argumentos', sa.Text), sa.column('ficha_revisar', sa.Boolean))
    for pid, nombre in bind.execute(sa.select(t.c.id, t.c.nombre).where(t.c.para_que == '')).all():
        f = ficha_para(nombre)
        bind.execute(t.update().where(t.c.id == pid).values(ficha_marca=f['marca'], para_que=f['para_que'],
                                                             argumentos='\n'.join(f['argumentos']), ficha_revisar=f['revisar']))


def downgrade() -> None:
    for c in ('ficha_revisar', 'argumentos', 'para_que', 'ficha_marca'):
        op.drop_column('productos', c)
