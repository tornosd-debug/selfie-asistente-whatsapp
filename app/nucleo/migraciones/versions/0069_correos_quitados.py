"""Correos quitados por estar en fichas de otras personas (caso Rita Delgado Fralie)

Revision ID: 0069
Revises: 0068
Create Date: 2026-12-21
"""
from alembic import op
import sqlalchemy as sa


revision = '0069'
down_revision = '0068'
branch_labels = None
depends_on = None

MOTIVO = "Correo de Rita Delgado Fralie puesto en fichas de otras personas (a petición de david)"


def upgrade() -> None:
    bind = op.get_bind()
    insp = sa.inspect(bind)
    if 'correos_quitados' not in insp.get_table_names():
        op.create_table(
            'correos_quitados',
            sa.Column('id', sa.Integer(), primary_key=True),
            sa.Column('clienta_id', sa.Integer(), sa.ForeignKey('clientas.id', ondelete='CASCADE'), index=True, nullable=False),
            sa.Column('email', sa.String(200), nullable=False),
            sa.Column('motivo', sa.String(300), nullable=False, server_default=''),
            sa.Column('creado', sa.DateTime(timezone=True), server_default=sa.func.now()),
        )
    # Solo si existe una única ficha de Rita Delgado Fralie con correo: se le quita ese correo a las demás fichas
    # que lo tengan y no son suyas. El original queda en correos_quitados (se puede devolver con downgrade).
    rita = bind.execute(sa.text(
        "SELECT id, lower(trim(email)) FROM clientas WHERE unida_a_id IS NULL AND email <> '' "
        "AND lower(trim(nombre)) = 'rita' AND lower(trim(apellido1)) = 'delgado' "
        "AND lower(trim(apellido2)) LIKE 'fral%'")).fetchall()
    if len(rita) != 1:
        return
    rid, correo = rita[0]
    otras = bind.execute(sa.text(
        "SELECT id, email FROM clientas WHERE id <> :rid AND lower(trim(email)) = :c "
        "AND NOT (lower(trim(nombre)) = 'rita' AND lower(trim(apellido1)) = 'delgado')"), {"rid": rid, "c": correo}).fetchall()
    for cid, email in otras:
        bind.execute(sa.text("INSERT INTO correos_quitados (clienta_id, email, motivo) VALUES (:i, :e, :m)"),
                     {"i": cid, "e": email, "m": MOTIVO})
        bind.execute(sa.text("UPDATE clientas SET email = '' WHERE id = :i"), {"i": cid})


def downgrade() -> None:
    bind = op.get_bind()
    for cid, email in bind.execute(sa.text("SELECT clienta_id, email FROM correos_quitados WHERE motivo = :m"),
                                   {"m": MOTIVO}).fetchall():
        bind.execute(sa.text("UPDATE clientas SET email = :e WHERE id = :i AND email = ''"), {"e": email, "i": cid})
    op.drop_table('correos_quitados')
