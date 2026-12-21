"""Control de asistencia: registro de jornada de las trabajadoras (art. 34.9 del Estatuto de los Trabajadores).

- La trabajadora ficha al abrir la app (o al hacer su primer cobro): OlivIA le PROPONE la hora prevista de su
  horario y ella la confirma o la cambia. Nunca se rellena sola ni se ficha por ella.
- Un fichaje es un tramo (entrada y salida); un día partido tiene dos. No se borra nunca (se conserva 4 años):
  administración puede añadir un tramo olvidado, corregir o anular, siempre con motivo, y todo queda en el
  historial (quién, cuándo, qué había antes). La trabajadora ve su propio registro y esos cambios.
- Se guarda además el instante real del servidor: si la hora que declara difiere mucho de él, el informe lo avisa.
- El real decreto de registro digital de jornada seguía sin aprobarse ni publicarse en el BOE a 21-dic-2026
  (dictamen desfavorable del Consejo de Estado, Cortes disueltas). Mientras tanto vale el art. 34.9 ET: registro
  diario con hora de inicio y fin, conservado 4 años y accesible a la plantilla, sus representantes y la Inspección.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .api import Quien, quien, sesion, solo_admin
from .horarios import DIAS, _horario_de_semana, _min, dia_del_centro
from .modelos import Ausencia, Fichaje, FichajeCambio, Horario, PerfilPersonal, Profesional, Usuaria, ahora

router = APIRouter(prefix="/api/v1/asistencia", tags=["asistencia"])
ZONA = ZoneInfo("Europe/Madrid")
# Si la hora que declara difiere más de esto del instante real, el informe lo señala
UMBRAL_DIF_MIN = 15
TIPOS_AUSENCIA = {"vacaciones": "Vacaciones", "asuntos": "Asuntos propios", "baja": "Baja", "otro": "Ausente"}


def _ahora_local() -> datetime:
    return datetime.now(ZONA)


def _hhmm(t: time | None) -> str | None:
    return t.strftime("%H:%M") if t else None


def _hora(texto: str) -> time:
    try:
        h, m = texto.strip()[:5].split(":")
        return time(int(h), int(m))
    except (ValueError, AttributeError):
        raise HTTPException(422, "La hora no es válida (usa HH:MM)")


def _min_t(t: time) -> int:
    return t.hour * 60 + t.minute


def _mi_profesional(q: Quien, s: Session) -> int | None:
    u = s.get(Usuaria, q.usuaria_id) if q.usuaria_id else None
    return u.profesional_id if u else None


def _registra(s: Session, profesional_id: int) -> bool:
    p = s.get(Profesional, profesional_id)
    if p is None or not p.activa:
        return False
    perfil = s.scalar(select(PerfilPersonal).where(PerfilPersonal.profesional_id == profesional_id))
    return True if perfil is None else bool(perfil.registra_jornada)


def _puede_ver(q: Quien, s: Session, profesional_id: int) -> None:
    if q.rol != "admin" and _mi_profesional(q, s) != profesional_id:
        raise HTTPException(403, "Solo puedes ver tu propio registro")


# --- Horario previsto -------------------------------------------------------------------

class Previsto:
    """Los turnos que le tocan a una profesional cada día (horario menos ausencias y festivos del centro)."""

    def __init__(self, s: Session, profesional_ids: list[int], desde: date, hasta: date):
        self.horarios: dict[int, list[Horario]] = {}
        for h in s.scalars(select(Horario).where(Horario.profesional_id.in_(profesional_ids)).order_by(Horario.id)):
            self.horarios.setdefault(h.profesional_id, []).append(h)
        self.ausencias: dict[int, list[Ausencia]] = {}
        for a in s.scalars(select(Ausencia).where(Ausencia.profesional_id.in_(profesional_ids),
                                                  Ausencia.desde <= hasta, Ausencia.hasta >= desde).order_by(Ausencia.id)):
            self.ausencias.setdefault(a.profesional_id, []).append(a)
        self.centro = {desde + timedelta(days=i): dia_del_centro(s, desde + timedelta(days=i))
                       for i in range((hasta - desde).days + 1)}

    def de(self, profesional_id: int, dia: date) -> tuple[list[list[str]], str | None]:
        """([[«09:00», «14:00»], …], tipo de ausencia o None)"""
        for a in self.ausencias.get(profesional_id, []):
            if a.desde <= dia <= a.hasta:
                return [], a.tipo
        anio, semana, _ = dia.isocalendar()
        h = _horario_de_semana(self.horarios.get(profesional_id, []), anio, semana)
        if not h:
            return [], None
        tramos = [(_min(x[0]), _min(x[1])) for x in ((h.tramos or {}).get(DIAS[dia.weekday()]) or []) if x and len(x) == 2]
        tramos = [(a, b) for a, b in tramos if a is not None and b is not None]
        centro = self.centro.get(dia)
        if centro is not None and centro.tipo:
            tramos = centro.recortar(tramos)
        return [[f"{a // 60:02d}:{a % 60:02d}", f"{b // 60:02d}:{b % 60:02d}"] for a, b in tramos], None


def _tramo(f: Fichaje) -> dict:
    dif = None
    if f.registrada_entrada:
        real = f.registrada_entrada.astimezone(ZONA)
        if real.date() == f.fecha:
            dif = _min_t(real.time()) - _min_t(f.entrada)
    return {"id": f.id, "fecha": f.fecha.isoformat(), "entrada": _hhmm(f.entrada), "salida": _hhmm(f.salida),
            "propuesta": _hhmm(f.propuesta_entrada), "origen": f.origen, "anulado": f.anulado,
            "dif_entrada_min": dif}


def _del_dia(s: Session, profesional_id: int, dia: date) -> list[Fichaje]:
    return list(s.scalars(select(Fichaje).where(Fichaje.profesional_id == profesional_id, Fichaje.fecha == dia,
                                                Fichaje.anulado.is_(False)).order_by(Fichaje.entrada, Fichaje.id)))


def _propuesta(previsto: list[list[str]], tramos: list[Fichaje], ahora_min: int) -> str:
    """La hora que se le propone: el inicio del turno que le toca ahora (o el siguiente tras su última salida); si no
    hay turno, la hora actual. Es solo una propuesta: ella la confirma o la cambia."""
    ultima = max((_min_t(f.salida) for f in tramos if f.salida), default=-1)
    for a, b in previsto:
        ini, fin = _min(a), _min(b)
        if ini is not None and fin is not None and ini >= ultima and ini <= ahora_min < fin:
            return a
    return f"{ahora_min // 60:02d}:{ahora_min % 60:02d}"


def _registrar(s: Session, f: Fichaje, q: Quien, accion: str, antes: dict | None, despues: dict | None, motivo: str = "") -> None:
    s.add(FichajeCambio(fichaje_id=f.id, quien=q.nombre, accion=accion, antes=antes, despues=despues, motivo=motivo[:300]))


def _estado(f: Fichaje) -> dict:
    return {"fecha": f.fecha.isoformat(), "entrada": _hhmm(f.entrada), "salida": _hhmm(f.salida), "anulado": f.anulado}


# --- La trabajadora ficha -----------------------------------------------------------------

@router.get("/hoy")
def hoy(motivo: str = "app", q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Qué le toca hacer ahora a quien tiene la app abierta: cerrar una salida olvidada, fichar la entrada o nada."""
    pid = _mi_profesional(q, s)
    local = _ahora_local()
    dia, ahora_min = local.date(), local.hour * 60 + local.minute
    base = {"aplica": False, "fecha": dia.isoformat(), "ahora": local.strftime("%H:%M")}
    if pid is None or not _registra(s, pid):
        return base
    previsto, ausencia = Previsto(s, [pid], dia, dia).de(pid, dia)
    tramos = _del_dia(s, pid, dia)
    abierto = next((f for f in tramos if f.salida is None), None)
    sin_cerrar = list(s.scalars(select(Fichaje).where(Fichaje.profesional_id == pid, Fichaje.fecha < dia, Fichaje.salida.is_(None),
                                                     Fichaje.anulado.is_(False)).order_by(Fichaje.fecha)))
    ultima = max((_min_t(f.salida) for f in tramos if f.salida), default=-1)
    toca = any((_min(a) or 0) >= ultima and (_min(a) or 0) <= ahora_min < (_min(b) or 0) for a, b in previsto)
    pide = motivo == "cobro" or (not tramos and bool(previsto)) or (bool(tramos) and toca)
    return {**base, "aplica": True, "profesional_id": pid, "previsto": previsto, "ausencia": ausencia,
            "tramos": [_tramo(f) for f in tramos], "abierto": _tramo(abierto) if abierto else None,
            "sin_cerrar": [_tramo(f) for f in sin_cerrar],
            "propuesta": _propuesta(previsto, tramos, ahora_min),
            "debe_fichar": bool(pide and abierto is None)}


class Entrada(BaseModel):
    hora: str  # la que ella confirma, HH:MM
    origen: str = "app"


class Salida(BaseModel):
    hora: str
    fichaje_id: int | None = None  # para cerrar una salida olvidada de un día anterior


def _comprobar_hora(hora: time, dia: date, local: datetime) -> None:
    if dia == local.date() and _min_t(hora) > _min_t(local.time()) + 1:
        raise HTTPException(422, "La hora no puede ser futura")


@router.post("/entrada")
def fichar_entrada(d: Entrada, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    pid = _mi_profesional(q, s)
    if pid is None or not _registra(s, pid):
        raise HTTPException(403, "Tu cuenta no ficha la jornada")
    local = _ahora_local()
    dia = local.date()
    hora = _hora(d.hora)
    _comprobar_hora(hora, dia, local)
    tramos = _del_dia(s, pid, dia)
    if any(f.salida is None for f in tramos):
        raise HTTPException(409, "Ya tienes la entrada fichada; ficha primero la salida")
    ultima = max((_min_t(f.salida) for f in tramos if f.salida), default=-1)
    if _min_t(hora) < ultima:
        raise HTTPException(422, "La entrada no puede ser anterior a tu última salida de hoy")
    previsto, _ = Previsto(s, [pid], dia, dia).de(pid, dia)
    prop = _hora(_propuesta(previsto, tramos, _min_t(local.time())))
    f = Fichaje(profesional_id=pid, fecha=dia, entrada=hora, propuesta_entrada=prop, registrada_entrada=ahora(),
                origen="cobro" if d.origen == "cobro" else "app")
    s.add(f)
    s.flush()
    _registrar(s, f, q, "entrada", None, _estado(f))
    s.commit()
    return _tramo(f)


@router.post("/salida")
def fichar_salida(d: Salida, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    pid = _mi_profesional(q, s)
    if pid is None or not _registra(s, pid):
        raise HTTPException(403, "Tu cuenta no ficha la jornada")
    local = _ahora_local()
    if d.fichaje_id:
        f = s.get(Fichaje, d.fichaje_id)
    else:
        f = next((x for x in _del_dia(s, pid, local.date()) if x.salida is None), None)
    if f is None or f.profesional_id != pid or f.anulado or f.salida is not None:
        raise HTTPException(409, "No tienes ninguna entrada abierta")
    hora = _hora(d.hora)
    _comprobar_hora(hora, f.fecha, local)
    if _min_t(hora) <= _min_t(f.entrada):
        raise HTTPException(422, "La salida tiene que ser posterior a la entrada")
    antes = _estado(f)
    f.salida, f.registrada_salida = hora, ahora()
    _registrar(s, f, q, "salida", antes, _estado(f))
    s.commit()
    return _tramo(f)


# --- Ver el registro -----------------------------------------------------------------------

def _mes(mes: str) -> tuple[date, date]:
    try:
        ini = date(int(mes[:4]), int(mes[5:7]), 1)
    except (ValueError, IndexError):
        raise HTTPException(422, "El mes se escribe AAAA-MM")
    fin = (ini.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    return ini, fin


def _cambios(s: Session, ids: list[int]) -> dict[int, list[dict]]:
    r: dict[int, list[dict]] = {}
    if not ids:
        return r
    for c in s.scalars(select(FichajeCambio).where(FichajeCambio.fichaje_id.in_(ids)).order_by(FichajeCambio.id)):
        r.setdefault(c.fichaje_id, []).append({
            "cuando": c.cuando.astimezone(ZONA).strftime("%d/%m/%Y %H:%M"), "quien": c.quien, "accion": c.accion,
            "antes": c.antes, "despues": c.despues, "motivo": c.motivo})
    return r


def _minutos(f: Fichaje) -> int:
    return max(_min_t(f.salida) - _min_t(f.entrada), 0) if f.salida and not f.anulado else 0


def _mes_de(s: Session, pid: int, ini: date, fin: date, previsto: Previsto, con_cambios: bool = True) -> dict:
    filas = list(s.scalars(select(Fichaje).where(Fichaje.profesional_id == pid, Fichaje.fecha >= ini, Fichaje.fecha <= fin)
                           .order_by(Fichaje.fecha, Fichaje.entrada, Fichaje.id)))
    cambios = _cambios(s, [f.id for f in filas]) if con_cambios else {}
    por_dia: dict[date, list[Fichaje]] = {}
    for f in filas:
        por_dia.setdefault(f.fecha, []).append(f)
    hoy_ = _ahora_local().date()
    dias, total, total_prev = [], 0, 0
    for i in range((fin - ini).days + 1):
        d = ini + timedelta(days=i)
        prev, aus = previsto.de(pid, d)
        fs = por_dia.get(d, [])
        validos = [f for f in fs if not f.anulado]
        mins = sum(_minutos(f) for f in validos)
        mins_prev = sum(max((_min(b) or 0) - (_min(a) or 0), 0) for a, b in prev)
        avisos = []
        if any(f.salida is None for f in validos):
            avisos.append("Sin salida" if d < hoy_ else "Jornada abierta")
        if d < hoy_ and prev and not validos and not aus:
            avisos.append("Sin fichar")
        if any(abs(_tramo(f)["dif_entrada_min"] or 0) > UMBRAL_DIF_MIN for f in validos):
            avisos.append("Hora declarada distinta de la real")
        if any(len(cambios.get(f.id, [])) > 1 for f in fs):
            avisos.append("Corregido")
        if d < hoy_ or validos:
            total += mins
            total_prev += mins_prev
        if not (fs or prev or aus):
            continue
        dias.append({"fecha": d.isoformat(), "previsto": prev, "ausencia": aus,
                     "tramos": [{**_tramo(f), "cambios": cambios.get(f.id, [])} for f in fs],
                     "minutos": mins, "minutos_previstos": mins_prev, "avisos": avisos})
    return {"profesional_id": pid, "mes": ini.strftime("%Y-%m"), "dias": dias, "minutos": total, "minutos_previstos": total_prev}


@router.get("/informe")
def informe(mes: str | None = None, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Resumen del mes de todo el equipo, con lo que hay que revisar."""
    ini, fin = _mes(mes or _ahora_local().strftime("%Y-%m"))
    profs = list(s.scalars(select(Profesional).where(Profesional.activa.is_(True)).order_by(
        Profesional.orden.is_(None), Profesional.orden, Profesional.nombre)))
    previsto = Previsto(s, [p.id for p in profs], ini, fin)
    filas = []
    for p in profs:
        registra = _registra(s, p.id)
        m = _mes_de(s, p.id, ini, fin, previsto)
        avisos = [a for d in m["dias"] for a in d["avisos"]]
        filas.append({"profesional_id": p.id, "profesional": p.nombre, "registra": registra, "minutos": m["minutos"],
                      "minutos_previstos": m["minutos_previstos"],
                      "dias_fichados": sum(1 for d in m["dias"] if d["minutos"] or any(not t["anulado"] for t in d["tramos"])),
                      "sin_salida": avisos.count("Sin salida"), "sin_fichar": avisos.count("Sin fichar"),
                      "distinta": avisos.count("Hora declarada distinta de la real"), "corregidos": avisos.count("Corregido")})
    return {"mes": ini.strftime("%Y-%m"), "profesionales": filas}


@router.get("/exportar")
def exportar(mes: str, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> Response:
    """CSV del mes con todos los tramos (también anulados) y su historial: para la Inspección de Trabajo o la gestoría."""
    ini, fin = _mes(mes)
    nombres = {p.id: p.nombre for p in s.scalars(select(Profesional))}
    filas = list(s.scalars(select(Fichaje).where(Fichaje.fecha >= ini, Fichaje.fecha <= fin).order_by(Fichaje.fecha, Fichaje.profesional_id, Fichaje.entrada)))
    cambios = _cambios(s, [f.id for f in filas])
    sal = io.StringIO()
    w = csv.writer(sal, delimiter=";")
    w.writerow(["Fecha", "Trabajadora", "Entrada", "Salida", "Minutos", "Origen", "Estado", "Historial de cambios"])
    for f in filas:
        hist = " | ".join(f"{c['cuando']} {c['quien']}: {c['accion']}" + (f" ({c['motivo']})" if c["motivo"] else "")
                          for c in cambios.get(f.id, []))
        w.writerow([f.fecha.strftime("%d/%m/%Y"), nombres.get(f.profesional_id, ""), _hhmm(f.entrada), _hhmm(f.salida) or "",
                    _minutos(f), f.origen, "Anulado" if f.anulado else "Válido", hist])
    return Response("\ufeff" + sal.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="asistencia-{ini:%Y-%m}.csv"'})


@router.get("/{profesional_id}/mes")
def mes_de(profesional_id: int, mes: str | None = None, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    _puede_ver(q, s, profesional_id)
    ini, fin = _mes(mes or _ahora_local().strftime("%Y-%m"))
    p = s.get(Profesional, profesional_id)
    if p is None:
        raise HTTPException(404, "Trabajadora no encontrada")
    r = _mes_de(s, profesional_id, ini, fin, Previsto(s, [profesional_id], ini, fin))
    return {**r, "profesional": p.nombre, "registra": _registra(s, profesional_id)}


# --- Administración: añadir, corregir, anular ----------------------------------------------

class DatosFichaje(BaseModel):
    entrada: str
    salida: str | None = None
    motivo: str = Field(min_length=3, max_length=300)


class NuevoFichaje(DatosFichaje):
    profesional_id: int
    fecha: date


class Anulacion(BaseModel):
    motivo: str = Field(min_length=3, max_length=300)


def _validar(d: DatosFichaje) -> tuple[time, time | None]:
    ent = _hora(d.entrada)
    sal = _hora(d.salida) if d.salida else None
    if sal is not None and _min_t(sal) <= _min_t(ent):
        raise HTTPException(422, "La salida tiene que ser posterior a la entrada")
    return ent, sal


@router.post("/fichajes")
def anadir(d: NuevoFichaje, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Un tramo que la trabajadora no fichó (olvido, fallo del móvil…). Queda como «manual», con motivo."""
    if s.get(Profesional, d.profesional_id) is None:
        raise HTTPException(404, "Trabajadora no encontrada")
    if d.fecha > _ahora_local().date():
        raise HTTPException(422, "No se puede añadir un fichaje futuro")
    ent, sal = _validar(d)
    f = Fichaje(profesional_id=d.profesional_id, fecha=d.fecha, entrada=ent, salida=sal, registrada_entrada=ahora(),
                registrada_salida=ahora() if sal else None, origen="manual")
    s.add(f)
    s.flush()
    _registrar(s, f, q, "crear", None, _estado(f), d.motivo)
    s.commit()
    return _tramo(f)


@router.put("/fichajes/{fichaje_id}")
def corregir(fichaje_id: int, d: DatosFichaje, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    f = s.get(Fichaje, fichaje_id)
    if f is None:
        raise HTTPException(404, "Fichaje no encontrado")
    if f.anulado:
        raise HTTPException(409, "Ese fichaje está anulado")
    ent, sal = _validar(d)
    antes = _estado(f)
    f.entrada, f.salida = ent, sal
    if sal and not f.registrada_salida:
        f.registrada_salida = ahora()
    _registrar(s, f, q, "corregir", antes, _estado(f), d.motivo)
    s.commit()
    return _tramo(f)


@router.post("/fichajes/{fichaje_id}/anular")
def anular(fichaje_id: int, d: Anulacion, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """No se borra: queda marcado como anulado y no cuenta horas, con su motivo en el historial."""
    f = s.get(Fichaje, fichaje_id)
    if f is None:
        raise HTTPException(404, "Fichaje no encontrado")
    if f.anulado:
        raise HTTPException(409, "Ya estaba anulado")
    antes = _estado(f)
    f.anulado = True
    _registrar(s, f, q, "anular", antes, _estado(f), d.motivo)
    s.commit()
    return _tramo(f)


class Ajuste(BaseModel):
    registra_jornada: bool


@router.put("/ajuste/{profesional_id}")
def ajuste(profesional_id: int, d: Ajuste, _: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Quién ficha: por defecto toda trabajadora con cuenta; la propietaria puede quitárselo a una (p. ej. a sí misma)."""
    if s.get(Profesional, profesional_id) is None:
        raise HTTPException(404, "Trabajadora no encontrada")
    p = s.scalar(select(PerfilPersonal).where(PerfilPersonal.profesional_id == profesional_id))
    if p is None:
        p = PerfilPersonal(profesional_id=profesional_id, dias_vacaciones=30, dias_asuntos=0)
        s.add(p)
    p.registra_jornada = d.registra_jornada
    s.commit()
    return {"profesional_id": profesional_id, "registra_jornada": p.registra_jornada}
