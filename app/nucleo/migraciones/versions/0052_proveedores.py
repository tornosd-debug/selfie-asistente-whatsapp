"""Proveedores con tipo (inventario o gastos) y pago de facturas en efectivo de la caja

Revision ID: 0052
Revises: 0051
Create Date: 2026-12-20
"""
from alembic import op
import sqlalchemy as sa


revision = '0052'
down_revision = '0051'
branch_labels = None
depends_on = None


def _clave(nombre: str) -> str:
    return " ".join((nombre or "").lower().split())


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if 'pago_caja_id' not in {c['name'] for c in insp.get_columns('facturas_proveedor')}:
        op.add_column('facturas_proveedor', sa.Column('pago_caja_id', sa.Integer()))
        if bind.dialect.name == 'postgresql':  # SQLite no admite ALTER de restricciones
            op.create_foreign_key('fk_facturas_pago_caja', 'facturas_proveedor', 'movimientos_caja', ['pago_caja_id'], ['id'], ondelete='SET NULL')
    if 'proveedores' in insp.get_table_names():
        return  # idempotente
    op.create_table(
        'proveedores',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('nombre', sa.String(160), nullable=False),
        sa.Column('clave', sa.String(160), nullable=False, unique=True),
        sa.Column('tipo', sa.String(12), nullable=False, server_default='inventario'),
        sa.Column('categoria', sa.String(40), nullable=False, server_default='producto'),
        sa.Column('creado', sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # Semilla: los proveedores de los productos son de inventario; los de facturas confirmadas que no son de producto, de gastos
    vistos: set[str] = set()
    filas = []
    for (nombre,) in bind.execute(sa.text("SELECT DISTINCT proveedor FROM facturas_proveedor WHERE estado = 'confirmada' AND categoria <> 'producto' AND proveedor <> ''")):
        c = _clave(nombre)
        if c and c not in vistos:
            vistos.add(c)
            cat = bind.execute(sa.text("SELECT categoria FROM facturas_proveedor WHERE estado = 'confirmada' AND proveedor = :n AND categoria <> 'producto' ORDER BY id DESC LIMIT 1"), {"n": nombre}).scalar() or 'otros'
            filas.append({"nombre": nombre.strip()[:160], "clave": c[:160], "tipo": "gastos", "categoria": cat})
    for (nombre,) in bind.execute(sa.text("SELECT DISTINCT proveedor FROM productos WHERE proveedor <> ''")):
        c = _clave(nombre)
        if c and c not in vistos:
            vistos.add(c)
            filas.append({"nombre": nombre.strip()[:160], "clave": c[:160], "tipo": "inventario", "categoria": "producto"})
    if filas:
        bind.execute(sa.text("INSERT INTO proveedores (nombre, clave, tipo, categoria) VALUES (:nombre, :clave, :tipo, :categoria)"), filas)


def downgrade() -> None:
    op.drop_table('proveedores')
    op.drop_column('facturas_proveedor', 'pago_caja_id')
