"""Interfaz de la agenda que usa el asistente.

Hoy la implementa KoiboxClient (app/koibox.py). Si el centro pasa a un programa
de gestión propio, basta con escribir otra clase con estos mismos métodos y
pasarla al Asistente: el resto del código no cambia.
"""

from __future__ import annotations

from typing import Protocol

from .koibox import Servicio


class Agenda(Protocol):
    def servicios(self) -> list[Servicio]:
        """Servicios reservables (sin los internos ni los de precio 0)."""

    def servicio(self, servicio_id: int) -> Servicio | None: ...

    def horas_disponibles(self, fecha: str, servicio_ids: list[int],
                          empleada_id: int | None = None) -> list[dict]:
        """[{"user": id_empleada, "hora": "HH:MM"}]"""

    def crear_cita(self, *, fecha: str, hora_inicio: str, servicio_ids: list[int],
                   empleada_id: int, cliente_id: int, titulo: str, observaciones: str = "",
                   profesional_pedida: bool = False) -> dict: ...

    def citas_de_cliente(self, cliente_id: int, desde: str) -> list[dict]: ...

    def actualizar_cita(self, cita_id: int, cambios: dict) -> dict: ...

    def buscar_cliente_por_movil(self, movil: str) -> dict | None: ...

    def clientes_por_movil(self, movil: str, maximo: int = 10) -> list[dict]: ...

    def crear_cliente(self, *, telefono: str, nombre: str, apellido1: str = "", apellido2: str = "",
                      email: str = "", fecha_nacimiento: str = "", sexo: str = "",
                      origen: str = "WhatsApp") -> dict: ...

    def actualizar_cliente(self, cliente_id: int, cambios: dict) -> dict: ...
