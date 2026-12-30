"""«Modo OlivIA»: la agenda del asistente (WhatsApp y web de reservas) sin escribir nada en Koibox.

Decisión de david (19-dic-2026): que OlivIA trabaje solo en su sistema para no depender de Koibox.
Esta clase cumple el mismo contrato que KoiboxClient (app/agenda.py), pero lee y escribe en la base de
datos del núcleo. Las citas reales de Koibox siguen entrando con la copia, así que los huecos son realistas;
las que crea el asistente llevan origen «olivia» (la copia de Koibox nunca las toca) y se ven en la agenda
del equipo.

Todos los ids que ve el asistente son los de OlivIA (clientas.id, servicios.id, profesionales.id, citas.id),
no los de Koibox. Servicios con espera (tinte…): la profesional solo está ocupada en las fases de trabajo.
"""
from __future__ import annotations

import logging
import re
import time as _time
from collections.abc import Mapping
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..koibox import KoiboxError, Servicio as ServicioAgenda
from .comunicacion import clientas_por_telefono, reenlazar_conversaciones
from .horarios import DIAS, _horario_de_semana, _min, ausentes_el, dia_del_centro
from .nuevas import aptas_para, esperas_de, tramos_de_trabajo
from .modelos import (Bloqueo, Cita, Clienta, EstadoCita, Horario, Profesional, Recurso, Servicio,
                      servicio_profesionales)
from . import puente_koibox
from .sync import normalizar_movil

log = logging.getLogger("selfie.agenda_propia")

ORIGEN = "olivia"
PASO_MIN = 15
CORTO_MIN = 10  # un servicio de hasta 10 min (lavado) puede encajarse alargando la cita que pisa
CATEGORIA_COMBINADOS = "Servicios combinados"
NO_OCUPA = re.compile(r"anulad|perdid|eliminad", re.I)


def _min_t(t: time) -> int:
    return t.hour * 60 + t.minute


def _hhmm(minutos: int) -> str:
    return f"{minutos // 60:02d}:{minutos % 60:02d}"


def _hora(minutos: int) -> time:
    return time(minutos // 60, minutos % 60)


def fases_de(servicios: list[Servicio]) -> tuple[list[tuple[int, int]], int]:
    """(tramos de trabajo relativos al inicio, duración total). Los servicios van uno tras otro; un servicio
    sin fases es un único tramo de trabajo. La espera no ocupa a la profesional."""
    trabajo, t = [], 0
    for sv in servicios:
        fases = sorted(sv.fases, key=lambda f: f.orden)
        if not fases:
            if (sv.duracion_min or 0) > 0:
                trabajo.append((t, t + sv.duracion_min))
            t += sv.duracion_min or 0
            continue
        for f in fases:
            if f.tipo == "trabajo" and f.duracion_min > 0:
                trabajo.append((t, t + f.duracion_min))
            t += f.duracion_min or 0
    return trabajo, t


def intervalos_ocupada(c: Cita) -> list[tuple[int, int]]:
    """Minutos del día en que la profesional de esa cita está de verdad ocupada (sin sus esperas, que se
    guardan en cita.esperas al crearla; ver nuevas.tramos_de_trabajo)."""
    if c.hora_inicio is None:
        return []
    ini = _min_t(c.hora_inicio)
    fin = _min_t(c.hora_fin) if c.hora_fin else ini + (sum(x.duracion_min or 0 for x in c.servicios) or 30)
    return tramos_de_trabajo(ini, max(fin, ini + 1), c.esperas) or [(ini, max(fin, ini + 1))]


def _se_pisan(a: int, b: int, c: int, d: int) -> bool:
    return a < d and c < b


def _grupo(nombre: str) -> str:
    """«Cabina 1» y «Cabina 2» son alternativas; «Láser diodo» es otro grupo."""
    return re.sub(r"[\s\-_]*\d+$", "", nombre.strip()).lower() or nombre.lower()


class EmpleadasOlivia(Mapping):
    """{"id de OlivIA": "nombre"} de quienes aceptan citas del asistente. Se relee cada minuto, así un alta o
    una baja en Configuración se nota sin reiniciar. Si EMPLEADAS_JSON (ids de Koibox) lista a alguien, solo
    esas; si está vacío, todas las activas."""

    def __init__(self, sesiones, permitidas_koibox: Mapping[str, str] | None = None):
        self._sesiones = sesiones
        self._permitidas = {str(k) for k in (permitidas_koibox or {})}
        self._datos: dict[str, str] = {}
        self._hasta = 0.0

    def _cargar(self) -> dict[str, str]:
        if _time.monotonic() > self._hasta:
            with self._sesiones() as s:
                q = select(Profesional).where(Profesional.activa.is_(True)).order_by(
                    Profesional.orden.is_(None), Profesional.orden, Profesional.nombre)
                datos = {str(p.id): p.nombre for p in s.scalars(q)
                         if not self._permitidas or str(p.koibox_id) in self._permitidas}
            self._datos, self._hasta = datos, _time.monotonic() + 60
        return self._datos

    def __getitem__(self, k):
        return self._cargar()[k]

    def __iter__(self):
        return iter(self._cargar())

    def __len__(self):
        return len(self._cargar())


class AgendaOlivia:
    """Implementa app.agenda.Agenda sobre la base de datos del núcleo."""

    def __init__(self, sesiones, empleadas: Mapping[str, str] | None = None):
        self._sesiones = sesiones
        self.empleadas = empleadas if empleadas is not None else EmpleadasOlivia(sesiones)
        self._servicios: list[ServicioAgenda] | None = None
        self._servicios_hasta = 0.0

    # --- Servicios ----------------------------------------------------------
    def servicios(self) -> list[ServicioAgenda]:
        if self._servicios is not None and _time.monotonic() < self._servicios_hasta:
            return self._servicios
        with self._sesiones() as s:
            q = (select(Servicio).options(selectinload(Servicio.categoria), selectinload(Servicio.fases))
                 .where(Servicio.activo.is_(True), Servicio.online.is_(True), Servicio.precio > 0,
                        Servicio.duracion_min > 0).order_by(Servicio.nombre))
            lista = []
            for sv in s.scalars(q):
                con_espera = any(f.tipo == "espera" for f in sv.fases)
                categoria = CATEGORIA_COMBINADOS if con_espera else (sv.categoria.nombre if sv.categoria else "")
                # Duración total = suma de todas las fases (trabajo + espera), no solo la primera
                total = sum(f.duracion_min or 0 for f in sv.fases) or int(sv.duracion_min)
                lista.append(ServicioAgenda(id=sv.id, nombre=(sv.nombre or "").strip(), precio=float(sv.precio),
                                            duracion_min=total, categoria=categoria,
                                            familia=sv.categoria.nombre if sv.categoria else "",
                                            descripcion=(sv.texto_web or "").strip()))
        self._servicios, self._servicios_hasta = lista, _time.monotonic() + 60
        return lista

    def servicio(self, servicio_id: int) -> ServicioAgenda | None:
        return next((x for x in self.servicios() if x.id == servicio_id), None)

    # --- Huecos -------------------------------------------------------------
    def horas_disponibles(self, fecha: str, servicio_ids: list[int], empleada_id: int | None = None) -> list[dict]:
        dia = date.fromisoformat(fecha)
        with self._sesiones() as s:
            return self._huecos(s, dia, servicio_ids, empleada_id)

    def _servicios_orm(self, s: Session, ids: list[int]) -> list[Servicio] | None:
        if not ids:
            return None
        encontrados = {x.id: x for x in s.scalars(select(Servicio).options(
            selectinload(Servicio.fases), selectinload(Servicio.profesionales), selectinload(Servicio.recursos))
            .where(Servicio.id.in_(ids)))}
        if any(i not in encontrados for i in ids):
            return None
        return [encontrados[i] for i in ids]

    def aviso_dia(self, fecha: str) -> str:
        """Festivo o horario reducido del centro ese día, para que OlivIA lo explique a la clienta."""
        with self._sesiones() as s:
            return dia_del_centro(s, date.fromisoformat(fecha)).texto()

    def _huecos(self, s: Session, dia: date, servicio_ids: list[int], empleada_id: int | None) -> list[dict]:
        return [h for h, _ in self._huecos_plan(s, dia, servicio_ids, empleada_id)]

    def _huecos_plan(self, s: Session, dia: date, servicio_ids: list[int],
                     empleada_id: int | None) -> list[tuple[dict, dict | None]]:
        """Huecos con, si hace falta, el ajuste de la cita de debajo (regla de david, 2026-12-23): si el servicio
        nuevo se pasa 5-10 min del hueco, la cita siguiente de la misma profesional (de OlivIA, sin esperas) se
        baja esos minutos; si dura más de 40 min se achica (acaba a su hora) y si no, se desplaza entera."""
        servicios = self._servicios_orm(s, servicio_ids)
        centro = dia_del_centro(s, dia)
        if not servicios or centro.cerrado:
            return []
        trabajo, total = fases_de(servicios)
        if not trabajo:
            return []
        # Quién puede hacerlo: las que hacen todos los servicios (si un servicio no lista a nadie, cualquiera)
        elegibles = aptas_para(servicios)
        permitidas = {int(k) for k in self.empleadas}
        profesionales = [p for p in s.scalars(select(Profesional).where(Profesional.activa.is_(True)))
                         if p.id in permitidas and (elegibles is None or p.id in elegibles)
                         and (not empleada_id or p.id == empleada_id)]
        if not profesionales:
            return []
        horarios: dict[int, list[Horario]] = {}
        for h in s.scalars(select(Horario).where(Horario.profesional_id.in_([p.id for p in profesionales]))
                           .order_by(Horario.id)):
            horarios.setdefault(h.profesional_id, []).append(h)
        bloqueos: dict[int, list[tuple[int, int]]] = {}
        for b in s.scalars(select(Bloqueo).where(Bloqueo.fecha == dia)):
            ini = _min_t(b.hora_inicio) if b.hora_inicio else 0
            fin = _min_t(b.hora_fin) if b.hora_fin else 24 * 60
            bloqueos.setdefault(b.profesional_id, []).append((ini, fin))
        citas = list(s.scalars(select(Cita).options(
            selectinload(Cita.estado), selectinload(Cita.servicios).selectinload(Servicio.fases),
            selectinload(Cita.recursos)).where(Cita.fecha == dia, Cita.borrada_en_koibox.is_(False))))
        vivas = [c for c in citas if c.hora_inicio and not (c.estado and NO_OCUPA.search(c.estado.nombre or ""))]
        ocupada: dict[int, list[tuple[int, int]]] = {}
        por_recurso: dict[int, list[tuple[int, int]]] = {}
        movibles: dict[int, list[Cita]] = {}
        cortos: dict[int, list[tuple[int, int]]] = {}  # tramos de trabajo de ≤10 min tras una espera (lavados)
        for c in vivas:
            if c.profesional_id and c.esperas:
                cortos.setdefault(c.profesional_id, []).extend(
                    iv for iv in intervalos_ocupada(c)[1:] if iv[1] - iv[0] <= CORTO_MIN)
            if (c.profesional_id and c.origen == ORIGEN and c.koibox_id is None and not c.esperas
                    and not c.profesional_pedida and c.hora_fin and c.hora_inicio):
                movibles.setdefault(c.profesional_id, []).append(c)
            if c.profesional_id:
                ocupada.setdefault(c.profesional_id, []).extend(intervalos_ocupada(c))
            fin = _min_t(c.hora_fin) if c.hora_fin else _min_t(c.hora_inicio) + (
                sum(x.duracion_min or 0 for x in c.servicios) or 30)
            for r in c.recursos:
                por_recurso.setdefault(r.id, []).append((_min_t(c.hora_inicio), max(fin, _min_t(c.hora_inicio) + 1)))
        grupos = self._grupos_de_recursos(servicios)

        anio, semana, _ = dia.isocalendar()
        ausentes = ausentes_el(s, dia)
        salida = []
        for p in profesionales:
            if p.id in ausentes:
                continue
            h = _horario_de_semana(horarios.get(p.id, []), anio, semana)
            tramos = []
            for t in ((h.tramos or {}).get(DIAS[dia.weekday()]) or []) if h else []:
                if t and len(t) == 2 and _min(t[0]) is not None and _min(t[1]) is not None:
                    tramos.append((_min(t[0]), _min(t[1])))
            tramos = centro.recortar(tramos)
            if not tramos:
                continue
            libres_no = ocupada.get(p.id, []) + bloqueos.get(p.id, []) + bloqueos.get(None, [])
            primero = min(a for a, _ in tramos)
            ultimo = max(b for _, b in tramos)
            inicio = (primero + PASO_MIN - 1) // PASO_MIN * PASO_MIN
            for t0 in range(inicio, ultimo, PASO_MIN):
                if not all(any(a <= t0 + x and t0 + y <= b for a, b in tramos) for x, y in trabajo):
                    continue
                plan = None
                if any(_se_pisan(t0 + x, t0 + y, a, b) for x, y in trabajo for a, b in libres_no):
                    args = (t0, trabajo, total, p.id, movibles.get(p.id, []), ocupada.get(p.id, []),
                            bloqueos.get(p.id, []) + bloqueos.get(None, []), tramos, grupos, por_recurso)
                    plan = (self._ajuste_corto(*args) or self._alarga_nueva(*args, cortos.get(p.id, []))
                            or self._ajuste_siguiente(*args))
                    if plan is None:
                        continue
                elif not self._recursos_libres(grupos, por_recurso, t0, t0 + total):
                    continue
                salida.append(({"user": p.id, "hora": _hhmm(t0)}, plan))
        return sorted(salida, key=lambda h: (h[0]["hora"], h[0]["user"]))

    def _ajuste_siguiente(self, t0, trabajo, total, pid, movibles, ocupada, bloqueos, tramos, grupos, por_recurso):
        """Plan {cita, ini, fin} para bajar la cita siguiente 5-10 min, o None si el hueco no sirve."""
        for m in movibles:
            mi, mf = _min_t(m.hora_inicio), _min_t(m.hora_fin)
            propios = intervalos_ocupada(m)
            otros = [iv for iv in ocupada if iv not in propios] + bloqueos
            # solo vale si lo único que estorba es el comienzo de esa cita, por 5-10 min
            exceso = max((t0 + y - mi for x, y in trabajo if _se_pisan(t0 + x, t0 + y, mi, mf)), default=0)
            if not 0 < exceso <= 10 or any(t0 + x >= mi for x, y in trabajo if _se_pisan(t0 + x, t0 + y, mi, mf)):
                continue
            if any(_se_pisan(t0 + x, t0 + y, a, b) for x, y in trabajo for a, b in otros):
                continue
            nini = mi + exceso
            dur = mf - mi
            achica = min(exceso, 0 if dur <= 40 else 5 if dur <= 60 else 10)  # regla de david: cuánto puede acortarse
            nfin = mf + exceso - achica
            if nfin <= nini or not any(a <= nini and nfin <= b for a, b in tramos):
                continue
            if any(_se_pisan(nini, nfin, a, b) for a, b in otros):
                continue
            # recursos: la cita movida con su nuevo tramo y la nueva sin pisarse
            pr = {k: [iv for iv in v if iv != (mi, max(mf, mi + 1))] for k, v in por_recurso.items()}
            for r in m.recursos:
                pr.setdefault(r.id, []).append((nini, nfin))
            if not self._recursos_libres(grupos, pr, t0, t0 + total):
                continue
            if any(sum(1 for a, b in pr.get(r.id, []) if _se_pisan(nini, nfin, a, b) and (a, b) != (nini, nfin)) >= r.capacidad
                   for r in m.recursos):
                continue
            return {"mover": [{"cita": m.id, "ini": nini, "fin": nfin}], "alargar": 0}
        return None

    def _empujar(self, a, b, propios, movibles, ocupada, bloqueos, tramos, por_recurso):
        """Una cita pasa a ocupar también [a, b). Lista de citas de debajo que hay que bajar (o acortar si es
        larga, regla de david), [] si no estorba nada, o None si no se puede."""
        otros = [iv for iv in ocupada if iv not in propios]
        if any(_se_pisan(a, b, x, y) for x, y in bloqueos):
            return None
        tocadas = [m for m in movibles if any(_se_pisan(a, b, x, y) for x, y in intervalos_ocupada(m))]
        propias_de_m = {iv for m in tocadas for iv in intervalos_ocupada(m)}
        if any(_se_pisan(a, b, x, y) for x, y in otros if (x, y) not in propias_de_m):
            return None
        if not tocadas:
            return []
        if len(tocadas) > 1:
            return None
        m = tocadas[0]
        mi, mf = _min_t(m.hora_inicio), _min_t(m.hora_fin)
        exceso = b - mi
        if not 0 < exceso <= 10 or mi < a:
            return None
        dur = mf - mi
        achica = min(exceso, 0 if dur <= 40 else 5 if dur <= 60 else 10)
        nini, nfin = mi + exceso, mf + exceso - achica
        if nfin <= nini or not any(x <= nini and nfin <= y for x, y in tramos):
            return None
        resto = [iv for iv in otros if iv not in intervalos_ocupada(m)] + bloqueos
        if any(_se_pisan(nini, nfin, x, y) for x, y in resto):
            return None
        for r in m.recursos:
            if sum(1 for x, y in por_recurso.get(r.id, []) if (x, y) != (mi, max(mf, mi + 1))
                   and _se_pisan(nini, nfin, x, y)) >= r.capacidad:
                return None
        return [{"cita": m.id, "ini": nini, "fin": nfin}]

    def _ajuste_corto(self, t0, trabajo, total, pid, movibles, ocupada, bloqueos, tramos, grupos, por_recurso):
        """Regla de david (2026-12-28): un servicio corto (lavado de 5-10 min) de la reserva que cae sobre otra
        cita de OlivIA entra igualmente y esa cita se alarga lo que dura; si debajo hay otra, se baja o se acorta."""
        cortas = [(x, y) for x, y in trabajo if y - x <= CORTO_MIN]
        otras = [(x, y) for x, y in trabajo if y - x > CORTO_MIN]
        if not cortas or any(_se_pisan(t0 + x, t0 + y, a, b) for x, y in otras for a, b in ocupada + bloqueos):
            return None
        afectadas: dict[int, tuple[Cita, int]] = {}
        for x, y in cortas:
            a, b = t0 + x, t0 + y
            if any(_se_pisan(a, b, i, f) for i, f in bloqueos):
                return None
            hits = [m for m in movibles if any(_se_pisan(a, b, i, f) for i, f in intervalos_ocupada(m))]
            suyas = {iv for m in hits for iv in intervalos_ocupada(m)}
            if len(hits) > 1 or any(_se_pisan(a, b, i, f) for i, f in ocupada if (i, f) not in suyas):
                return None
            if hits:
                m, d = afectadas.get(hits[0].id, (hits[0], 0))
                afectadas[m.id] = (m, d + y - x)
        if len(afectadas) != 1:
            return None
        m, d = next(iter(afectadas.values()))
        mi, mf = _min_t(m.hora_inicio), _min_t(m.hora_fin)
        nfin = mf + d
        if not any(a <= mi and nfin <= b for a, b in tramos):
            return None
        pro = intervalos_ocupada(m)
        mover = self._empujar(mf, nfin, pro, [x for x in movibles if x.id != m.id], ocupada, bloqueos, tramos,
                              por_recurso)
        if mover is None:
            return None
        pr = {k: [iv for iv in v if iv != (mi, max(mf, mi + 1))] for k, v in por_recurso.items()}
        for r in m.recursos:
            pr.setdefault(r.id, []).append((mi, nfin))
        if not self._recursos_libres(grupos, pr, t0, t0 + total):
            return None
        return {"mover": [{"cita": m.id, "ini": mi, "fin": nfin}] + mover, "alargar": 0}

    def _alarga_nueva(self, t0, trabajo, total, pid, movibles, ocupada, bloqueos, tramos, grupos, por_recurso,
                      cortos):
        """Al revés: la reserva nueva cae sobre el lavado (≤10 min) de otra cita con espera. Se acepta y la
        reserva nueva se alarga lo que dura ese lavado; si debajo hay otra cita, se baja o se acorta."""
        if not cortos:
            return None
        tocados: set[tuple[int, int]] = set()
        for x, y in trabajo:
            a, b = t0 + x, t0 + y
            if any(_se_pisan(a, b, i, f) for i, f in bloqueos):
                return None
            for i, f in ocupada:
                if _se_pisan(a, b, i, f):
                    if (i, f) not in cortos:
                        return None
                    tocados.add((i, f))
        if not tocados:
            return None
        d = sum(f - i for i, f in tocados)
        fin = t0 + total
        if not any(a <= t0 and fin + d <= b for a, b in tramos):
            return None
        mover = self._empujar(fin, fin + d, list(tocados), movibles, ocupada, bloqueos, tramos, por_recurso)
        if mover is None or not self._recursos_libres(grupos, por_recurso, t0, fin + d):
            return None
        return {"mover": mover, "alargar": d}

    @staticmethod
    def _grupos_de_recursos(servicios: list[Servicio]) -> list[list[Recurso]]:
        grupos: dict[str, dict[int, Recurso]] = {}
        for sv in servicios:
            for r in sv.recursos:
                if r.activo and not r.eliminado:
                    grupos.setdefault(_grupo(r.nombre), {})[r.id] = r
        return [list(g.values()) for g in grupos.values()]

    @staticmethod
    def _elegir_recursos(grupos: list[list[Recurso]], por_recurso: dict[int, list[tuple[int, int]]],
                         ini: int, fin: int) -> list[Recurso] | None:
        """Un recurso libre de cada grupo (en «Cabina 1/2» vale cualquiera), o None si algún grupo está lleno."""
        elegidos = []
        for miembros in grupos:
            libre = next((r for r in miembros if sum(1 for a, b in por_recurso.get(r.id, [])
                                                    if _se_pisan(ini, fin, a, b)) < r.capacidad), None)
            if libre is None:
                return None
            elegidos.append(libre)
        return elegidos

    def _recursos_libres(self, grupos, por_recurso, ini: int, fin: int) -> bool:
        return self._elegir_recursos(grupos, por_recurso, ini, fin) is not None

    # --- Citas --------------------------------------------------------------
    def crear_cita(self, *, fecha: str, hora_inicio: str, servicio_ids: list[int], empleada_id: int,
                   cliente_id: int, titulo: str, observaciones: str = "",
                   profesional_pedida: bool = False) -> dict:
        dia = date.fromisoformat(fecha)
        with self._sesiones() as s:
            servicios = self._servicios_orm(s, servicio_ids)
            if not servicios:
                raise KoiboxError("Servicio desconocido")
            if s.get(Clienta, cliente_id) is None:
                raise KoiboxError("Cliente desconocido")
            # Última comprobación dentro de la misma transacción: el hueco puede haberse ocupado
            plan = next((pl for h, pl in self._huecos_plan(s, dia, servicio_ids, empleada_id)
                         if h["hora"] == hora_inicio[:5] and h["user"] == empleada_id), False)
            if plan is False:
                raise KoiboxError("Ese hueco ya está ocupado")
            alargar = 0
            if plan:  # alargar / bajar (o achicar) las citas afectadas para que entre la nueva
                for mv in plan["mover"]:
                    m = s.get(Cita, mv["cita"])
                    m.hora_inicio, m.hora_fin = _hora(mv["ini"]), _hora(min(mv["fin"], 24 * 60 - 1))
                alargar = plan["alargar"]
                s.flush()
            _, total = fases_de(servicios)
            ini = _min(hora_inicio)
            ocupacion: dict[int, list[tuple[int, int]]] = {}
            for c in s.scalars(select(Cita).options(selectinload(Cita.estado), selectinload(Cita.recursos),
                                                    selectinload(Cita.servicios))
                               .where(Cita.fecha == dia, Cita.borrada_en_koibox.is_(False))):
                if c.hora_inicio and not (c.estado and NO_OCUPA.search(c.estado.nombre or "")):
                    fin_c = _min_t(c.hora_fin) if c.hora_fin else _min_t(c.hora_inicio) + 30
                    for r in c.recursos:
                        ocupacion.setdefault(r.id, []).append((_min_t(c.hora_inicio), fin_c))
            recursos = self._elegir_recursos(self._grupos_de_recursos(servicios), ocupacion, ini, ini + total) or []
            pendiente = s.scalar(select(EstadoCita).where(func.lower(EstadoCita.nombre) == "pendiente"))
            cita = Cita(origen=ORIGEN, fecha=dia, hora_inicio=_hora(ini), hora_fin=_hora(min(ini + total + alargar, 24 * 60 - 1)),
                        profesional_id=empleada_id, clienta_id=cliente_id, estado_id=pendiente.id if pendiente else None,
                        titulo=titulo[:300], observaciones=observaciones, notas="Reservada por OlivIA (asistente)", profesional_pedida=bool(profesional_pedida),
                        precio=sum((x.precio or Decimal(0) for x in servicios), Decimal(0)))
            cita.servicios = servicios
            cita.recursos = recursos
            cita.esperas = esperas_de(servicios, cita.hora_inicio)
            s.add(cita)
            s.commit()
            puente_koibox.lanzar_cita(self._sesiones, cita.id)
            return self._dic(cita)

    def _dic(self, c: Cita) -> dict:
        """La cita con la forma que espera el asistente (la misma que daba Koibox)."""
        propia = c.origen == ORIGEN and c.koibox_id is None
        return {
            "id": c.id, "fecha": c.fecha.isoformat(),
            "hora_inicio": c.hora_inicio.strftime("%H:%M") if c.hora_inicio else "",
            "hora_fin": c.hora_fin.strftime("%H:%M") if c.hora_fin else "",
            "titulo": c.titulo or "", "observaciones": c.observaciones or "",
            "user": {"id": c.profesional_id, "text": c.profesional.nombre if c.profesional else ""},
            "estado": {"id": c.estado_id, "nombre": c.estado.nombre if c.estado else ""},
            "servicios": [x.id for x in c.servicios],
            # Una cita copiada de Koibox no se cambia desde aquí: Koibox no se enteraría y la copia la pisaría
            "parent": None if propia else -1, "solo_recepcion": not propia,
            "profesional_pedida": bool(c.profesional_pedida),
        }

    def citas_de_cliente(self, cliente_id: int, desde: str) -> list[dict]:
        with self._sesiones() as s:
            q = (select(Cita).options(selectinload(Cita.profesional), selectinload(Cita.estado),
                                      selectinload(Cita.servicios))
                 .where(Cita.clienta_id == cliente_id, Cita.fecha >= date.fromisoformat(desde),
                        Cita.borrada_en_koibox.is_(False)).order_by(Cita.fecha, Cita.hora_inicio))
            return [self._dic(c) for c in s.scalars(q)]

    def actualizar_cita(self, cita_id: int, cambios: dict) -> dict:
        with self._sesiones() as s:
            c = s.get(Cita, int(cita_id))
            if c is None:
                raise KoiboxError("La cita no existe")
            if c.origen != ORIGEN or c.koibox_id is not None:
                raise KoiboxError("Esta cita es de Koibox: se cambia en Koibox")
            if "fecha" in cambios:
                c.fecha = date.fromisoformat(str(cambios["fecha"])[:10])
            if "hora_inicio" in cambios:
                c.hora_inicio = _hora(_min(str(cambios["hora_inicio"])))
            if "hora_fin" in cambios:
                c.hora_fin = _hora(_min(str(cambios["hora_fin"])))
            if "user" in cambios:
                nueva = int(cambios["user"])
                if c.servicios and (apt := aptas_para(list(c.servicios))) is not None and nueva not in apt:
                    raise KoiboxError("Esa empleada no hace estos servicios")
                c.profesional_id = nueva
            if "profesional_pedida" in cambios:
                c.profesional_pedida = bool(cambios["profesional_pedida"])
            if cambios.get("titulo"):
                c.titulo = str(cambios["titulo"])[:300]
            if "observaciones" in cambios:
                c.observaciones = str(cambios["observaciones"] or "")
            if cambios.get("estado") is not None:
                e = cambios["estado"]
                eid = int(e.get("id") if isinstance(e, dict) else e)
                if s.get(EstadoCita, eid) is None:
                    raise KoiboxError("Ese estado no existe")
                c.estado_id = eid
            s.commit()
            s.refresh(c)
            return self._dic(c)

    def estado_anulada_id(self) -> int:
        """Id del estado «Anulada» (se crea si no existe)."""
        with self._sesiones() as s:
            estados = list(s.scalars(select(EstadoCita).order_by(EstadoCita.id)))
            exacto = next((e for e in estados if (e.nombre or "").strip().lower() == "anulada"), None)
            elegido = exacto or next((e for e in estados if "anulad" in (e.nombre or "").lower()), None)
            if elegido is None:
                elegido = EstadoCita(nombre="Anulada")
                s.add(elegido)
                s.commit()
            return elegido.id

    # --- Clientes -----------------------------------------------------------
    @staticmethod
    def _cliente(c: Clienta) -> dict:
        return {"id": c.id, "nombre": c.nombre, "apellido1": c.apellido1, "apellido2": c.apellido2,
                "movil": c.movil, "email": c.email}

    def buscar_cliente_por_movil(self, movil: str) -> dict | None:
        fichas = self.clientes_por_movil(movil, 1)
        return fichas[0] if fichas else None

    def clientes_por_movil(self, movil: str, maximo: int = 10) -> list[dict]:
        with self._sesiones() as s:
            return [self._cliente(c) for c in clientas_por_telefono(s, movil, maximo)]

    def cliente_anonimo(self) -> dict:
        """La ficha «Anónimo»: para quien quiere cita sin crear ficha."""
        from .activas import obtener_anonima
        with self._sesiones() as s:
            return self._cliente(obtener_anonima(s))

    def crear_cliente(self, *, telefono: str, nombre: str, apellido1: str = "", apellido2: str = "",
                      email: str = "", fecha_nacimiento: str = "", sexo: str = "",
                      origen: str = "WhatsApp") -> dict:
        digitos = normalizar_movil(telefono)
        with self._sesiones() as s:
            c = Clienta(nombre=nombre.strip()[:120], apellido1=apellido1.strip()[:120], apellido2=apellido2.strip()[:120],
                        movil=digitos[2:] if digitos.startswith("34") and len(digitos) == 11 else digitos,
                        movil_normalizado=digitos, email=email.strip()[:200], activa=True,
                        fecha_alta=date.today().isoformat(),
                        # Sin consentimiento de publicidad: se activa solo si lo da
                        acepta_email=False, acepta_sms=False,
                        notas=(f"Alta por {origen}. " + ("Sexo deducido por OlivIA a partir del nombre: corregidlo "
                                                          "si no es así." if sexo in ("h", "m") else "")).strip())
            if fecha_nacimiento:
                try:
                    c.fecha_nacimiento = date.fromisoformat(fecha_nacimiento[:10])
                except ValueError:
                    pass
            s.add(c)
            s.flush()
            reenlazar_conversaciones(s, c)
            s.commit()
            puente_koibox.lanzar_ficha(self._sesiones, c.id)
            return self._cliente(c)

    def actualizar_cliente(self, cliente_id: int, cambios: dict) -> dict:
        with self._sesiones() as s:
            c = s.get(Clienta, int(cliente_id))
            if c is None:
                raise KoiboxError("Cliente desconocido")
            for campo in ("nombre", "apellido1", "apellido2", "email"):
                if cambios.get(campo):
                    setattr(c, campo, str(cambios[campo]).strip()[:200])
            if cambios.get("fecha_nacimiento"):
                try:
                    c.fecha_nacimiento = date.fromisoformat(str(cambios["fecha_nacimiento"])[:10])
                except ValueError:
                    raise KoiboxError("Fecha de nacimiento no válida") from None
            s.commit()
            return self._cliente(c)
