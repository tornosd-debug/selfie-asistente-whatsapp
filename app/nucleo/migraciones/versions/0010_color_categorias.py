"""Color de cada familia de servicios para la agenda

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-18
"""
from alembic import op
import sqlalchemy as sa


revision = '0010'
down_revision = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('categorias', schema=None) as batch_op:
        batch_op.add_column(sa.Column('color', sa.String(length=20), nullable=False, server_default=''))
    # Los mismos colores que en Koibox (Configuración → Categorías, 18-dic-2026)
    colores = {'faciales': '#d4a8fa', 'corporales': '#ff5423', 'cera mujer': '#6acbf0', 'cera hombre': '#6acbf0', 'laser mujer': '#f9952f', 'laser hombre': '#f9952f', 'manos': '#eed5f1', 'pies': '#eed5f1', 'mirada & hilo': '#26ffea', 'color peluquería': '#dad866', 's. técnicos peluquería': '#dad866', 'tratamientos peluquería': '#dad866', 'bronceado': '#ecde48', '-': '#afadf0'}
    tabla = sa.table('categorias', sa.column('nombre', sa.String), sa.column('color', sa.String))
    conexion = op.get_bind()
    for fila in conexion.execute(sa.select(tabla.c.nombre)).fetchall():
        color = colores.get((fila[0] or '').strip().lower())
        if color:
            conexion.execute(tabla.update().where(tabla.c.nombre == fila[0]).values(color=color))


def downgrade() -> None:
    with op.batch_alter_table('categorias', schema=None) as batch_op:
        batch_op.drop_column('color')
