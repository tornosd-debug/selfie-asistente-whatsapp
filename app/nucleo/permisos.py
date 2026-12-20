"""Perfiles de usuario de OlivIA y a qué puede entrar cada uno.

Una sola tabla manda: ROL_AREAS. El servidor la aplica en cada endpoint con `permiso("area")`; la app solo oculta
lo que el servidor rechazaría (la lista llega en /yo → permisos). Lo que no aparece aquí como área es o bien de
todo el equipo (agenda, clientas, ficha básica) o bien solo del propietario (`solo_admin`: cuentas, banco,
importaciones, Personal ajeno, ajustes fiscales, configuración del sistema).

Los datos clínicos y el DNI no dependen del perfil sino de la casilla «ve datos de salud» de cada cuenta.
"""
from __future__ import annotations

# área → qué permite (se enseña en Equipo)
AREAS = {
    "bandeja": "Chat de WhatsApp e Instagram: leer, responder, pausar a OlivIA",
    "cobrar": "Cobrar, tickets, enlaces de pago, ventas del día",
    "caja": "Caja: movimientos, cierre del día y consulta de ventas",
    "devolver": "Devolver tickets y anular ventas",
    "marketing": "Marketing: reseñas, cumpleaños, tarjetas regalo, Instagram",
    "marketing_gestion": "Marketing: ajustes, embudo y reglas",
    "catalogo_editar": "Editar servicios, productos y stock",
    "horarios_editar": "Editar horarios y ausencias del equipo",
    "duplicados": "Unir fichas duplicadas",
    "clientas_exportar": "Exportar listados de clientas",
    "cifras": "Estadísticas, beneficio, gastos y consultas con IA",
    "documentos": "Facturas de proveedores y buzón de documentos",
}

PERFILES = {
    "admin": {"nombre": "Propietaria", "areas": set(AREAS)},
    "encargada": {"nombre": "Encargada", "areas": set(AREAS)},
    "recepcion": {"nombre": "Recepción", "areas": {"bandeja", "cobrar", "caja", "marketing"}},
    "empleada": {"nombre": "Empleada", "areas": set()},
}
ROLES = tuple(PERFILES)


def areas_de(rol: str) -> set[str]:
    return set(PERFILES.get(rol, PERFILES["empleada"])["areas"])


def puede(rol: str, area: str) -> bool:
    return rol == "admin" or area in areas_de(rol)
