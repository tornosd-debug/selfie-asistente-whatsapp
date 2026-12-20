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
    "operativa": "Agenda, fichas de clientas, bonos y catálogo en lectura, su propio perfil",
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
    "documentos": "Facturas de proveedores y buzón de documentos: subir, clasificar y borrar",
    "documentos_ver": "Leer facturas de proveedores y buzón, y descargar sus archivos",
    "banco_ver": "Leer el extracto del banco y su conciliación",
    "tickets_ver": "Leer tickets y exportarlos",
    "caja_ver": "Leer la caja y las ventas",
    "cifras_editar": "Cambiar gastos y calendario del beneficio",
}

# Un área que da otras de solo lectura
IMPLICA = {"documentos": {"documentos_ver"}, "caja": {"caja_ver"}, "cobrar": {"tickets_ver"}}

# Perfiles externos o de una sola tarea: solo pueden llamar a estas rutas, aunque el endpoint no pida área
# (así una ruta nueva queda cerrada para ellos por defecto).
RUTAS_RESTRINGIDAS = {
    "fiscal": ("/api/v1/yo", "/api/v1/buzon", "/api/v1/facturas-proveedor", "/api/v1/banco", "/api/v1/tickets",
               "/api/v1/caja", "/api/v1/control", "/api/v1/estadisticas", "/api/v1/agenda/ingresos"),
    "marketing": ("/api/v1/yo", "/api/v1/marketing"),
}

PERFILES = {
    "admin": {"nombre": "Propietaria", "areas": set(AREAS)},
    "encargada": {"nombre": "Encargada", "areas": set(AREAS)},
    "recepcion": {"nombre": "Recepción", "areas": {"operativa", "bandeja", "cobrar", "caja", "marketing"}},
    "empleada": {"nombre": "Empleada", "areas": {"operativa"}},
    # Asesoría o gestoría: solo lectura de lo económico, sin chat, agenda ni datos clínicos
    "fiscal": {"nombre": "Fiscal (gestoría)", "areas": {"documentos_ver", "banco_ver", "tickets_ver", "caja_ver", "cifras"}},
    # Solo la pestaña Marketing: sin cifras económicas ni datos clínicos
    "marketing": {"nombre": "Marketing", "areas": {"marketing", "marketing_gestion"}},
}
ROLES = tuple(PERFILES)


def areas_de(rol: str) -> set[str]:
    base = set(PERFILES.get(rol, {"areas": set()})["areas"])
    for area in list(base):
        base |= IMPLICA.get(area, set())
    return base


def ruta_permitida(rol: str, ruta: str) -> bool:
    prefijos = RUTAS_RESTRINGIDAS.get(rol)
    return prefijos is None or any(ruta == p or ruta.startswith(p + "/") for p in prefijos)


def puede(rol: str, area: str) -> bool:
    return rol == "admin" or area in areas_de(rol)
