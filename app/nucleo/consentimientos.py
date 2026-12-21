"""Consentimientos firmados y casillas de salud: qué falta antes de cada cita.

- Cada servicio puede pedir uno o varios consentimientos (plantillas). Vale la firma de la
  versión vigente: si el texto cambia, hay que volver a firmar.
- Las casillas de salud de la clienta van cifradas. Si alguna coincide con las
  contraindicaciones de un servicio de la cita, la cita lleva un aviso.
- Todo esto es una comparación fija, sin IA: los datos de salud no salen del programa.
"""

from __future__ import annotations

import base64
import hashlib
import io
import logging
from collections.abc import Iterable
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from .cifrado import Cifrador
from .modelos import (CONDICIONES_SALUD, Cita, Clienta, FirmaConsentimiento, PlantillaConsentimiento, Recurso,
                      VersionConsentimiento, ahora)

log = logging.getLogger("selfie.nucleo.consentimientos")


# --- Casillas de salud -------------------------------------------------------

def condiciones(cifrador: Cifrador | None, clienta: Clienta) -> list[str]:
    if not clienta.condiciones_cifradas or cifrador is None:
        return []
    try:
        return [c for c in cifrador.descifrar(clienta.condiciones_cifradas) if c in CONDICIONES_SALUD]
    except ValueError:
        log.error("No se pudieron descifrar las casillas de salud de la clienta %s", clienta.id)
        return []


def guardar_condiciones(cifrador: Cifrador | None, clienta: Clienta, claves: Iterable[str]) -> list[str]:
    if cifrador is None:
        raise ValueError("Falta NUCLEO_CLAVE_CIFRADO: sin ella no se guardan datos de salud")
    limpias = sorted({c for c in claves if c in CONDICIONES_SALUD})
    clienta.condiciones_cifradas = cifrador.cifrar(limpias)
    clienta.condiciones_actualizadas = ahora()
    return limpias


# --- Consentimientos -----------------------------------------------------------

def plantillas_de_servicios(s: Session, servicio_ids: Iterable[int]) -> list[PlantillaConsentimiento]:
    ids = set(servicio_ids)
    if not ids:
        return []
    todas = s.scalars(select(PlantillaConsentimiento).where(PlantillaConsentimiento.activa.is_(True))
                      .options(selectinload(PlantillaConsentimiento.servicios),
                               selectinload(PlantillaConsentimiento.recursos).selectinload(Recurso.servicios),
                               selectinload(PlantillaConsentimiento.versiones)))
    return [p for p in todas if p.vigente and ids & {x.id for x in p.servicios_cubiertos}]


def firmas_vigentes(s: Session, clienta_id: int) -> dict[int, FirmaConsentimiento]:
    """plantilla_id -> última firma de esa clienta, solo si es de la versión vigente."""
    firmas = s.scalars(select(FirmaConsentimiento).where(FirmaConsentimiento.clienta_id == clienta_id)
                       .options(selectinload(FirmaConsentimiento.version).selectinload(VersionConsentimiento.plantilla)
                                .selectinload(PlantillaConsentimiento.versiones))
                       .order_by(FirmaConsentimiento.firmada))
    vigentes: dict[int, FirmaConsentimiento] = {}
    for f in firmas:
        p = f.version.plantilla
        if p.vigente and p.vigente.id == f.version_id:
            vigentes[p.id] = f
    return vigentes


def avisos_para_citas(s: Session, cifrador: Cifrador | None, citas: list[Cita]) -> dict[int, dict]:
    """cita.id -> {"consentimientos_pendientes": [...], "contraindicaciones": [...]} (solo las que tienen algo)."""
    salida: dict[int, dict] = {}
    plantillas = s.scalars(select(PlantillaConsentimiento).where(PlantillaConsentimiento.activa.is_(True))
                           .options(selectinload(PlantillaConsentimiento.servicios),
                                    selectinload(PlantillaConsentimiento.recursos).selectinload(Recurso.servicios),
                                    selectinload(PlantillaConsentimiento.versiones))).all()
    por_servicio: dict[int, list[PlantillaConsentimiento]] = {}
    for p in plantillas:
        if p.vigente:
            for sv in p.servicios_cubiertos:
                por_servicio.setdefault(sv.id, []).append(p)
    firmas_cache: dict[int, dict] = {}
    salud_cache: dict[int, list[str]] = {}
    for c in citas:
        if c.clienta_id is None or c.borrada_en_koibox:
            continue
        pendientes = []
        for sv in c.servicios:
            for p in por_servicio.get(sv.id, []):
                if c.clienta_id not in firmas_cache:
                    firmas_cache[c.clienta_id] = firmas_vigentes(s, c.clienta_id)
                if p.id not in firmas_cache[c.clienta_id] and p.nombre not in pendientes:
                    pendientes.append(p.nombre)
        contra = []
        if any(sv.contraindicaciones for sv in c.servicios):
            if c.clienta_id not in salud_cache:
                salud_cache[c.clienta_id] = condiciones(cifrador, c.clienta)
            for sv in c.servicios:
                for clave in (sv.contraindicaciones or []):
                    etiqueta = CONDICIONES_SALUD.get(clave)
                    if clave in salud_cache[c.clienta_id] and etiqueta and etiqueta not in contra:
                        contra.append(etiqueta)
        if pendientes or contra:
            salida[c.id] = {"consentimientos_pendientes": pendientes, "contraindicaciones": contra}
    return salida


def huella_firma(texto: str, firma_png: str, firmante: str, cuando_iso: str) -> str:
    return hashlib.sha256("\n".join((texto, firma_png, firmante, cuando_iso)).encode()).hexdigest()


# --- PDF -------------------------------------------------------------------------

def _latin1(texto: str) -> str:
    """Las fuentes base del PDF son latin-1: se sustituyen los pocos signos que no entran."""
    cambios = {"€": "EUR", "“": '"', "”": '"', "‘": "'", "’": "'", "—": "-", "–": "-", "…": "...", "•": "-"}
    for a, b in cambios.items():
        texto = texto.replace(a, b)
    return texto.encode("latin-1", "replace").decode("latin-1")


def pdf_firma(f: FirmaConsentimiento, negocio: str = "Selfie Beauty") -> bytes:
    from fpdf import FPDF

    pdf = FPDF(format="A4")
    pdf.set_auto_page_break(True, margin=18)
    pdf.add_page()
    pdf.set_font("helvetica", "B", 15)
    pdf.multi_cell(0, 8, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"Consentimiento informado: {f.version.plantilla.nombre}"))
    pdf.set_font("helvetica", "", 9)
    pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"{negocio} - versión {f.version.numero} del texto "
                                 f"({f.version.creada:%d/%m/%Y})"))
    pdf.ln(3)
    pdf.set_font("helvetica", "", 10.5)
    pdf.multi_cell(0, 5.5, new_x="LMARGIN", new_y="NEXT", text=_latin1(f.version.texto))
    pedidas = f.version.casillas or []
    if pedidas:
        pdf.ln(3)
        pdf.set_font("helvetica", "B", 10.5)
        pdf.multi_cell(0, 6, new_x="LMARGIN", new_y="NEXT", text="Casillas")
        pdf.set_font("helvetica", "", 10)
        marcadas = set(f.casillas_marcadas or [])
        for i, c in enumerate(pedidas):
            marca = "[X]" if i in marcadas else "[ ]"
            pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"{marca} {c.get('texto', '')}"))
    pdf.ln(4)
    pdf.set_font("helvetica", "B", 10.5)
    pdf.multi_cell(0, 6, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"Clienta: {f.clienta.etiqueta}"))
    pdf.multi_cell(0, 6, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"Firmado por: {f.nombre_firmante}"))
    pdf.set_font("helvetica", "", 9.5)
    momento = (f.firmada if f.firmada.tzinfo else f.firmada.replace(tzinfo=ZoneInfo("UTC"))).astimezone(ZoneInfo("Europe/Madrid"))
    pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin1(
        f"Fecha y hora: {momento:%d/%m/%Y %H:%M}  -  Forma: {'enlace en su móvil' if f.metodo == 'enlace' else 'tablet del centro'}"
        + (f"  -  Recogido por: {f.recogida_por}" if f.recogida_por else "")))
    if f.sms_verificado_en is not None:
        v = (f.sms_verificado_en if f.sms_verificado_en.tzinfo else f.sms_verificado_en.replace(tzinfo=ZoneInfo("UTC"))).astimezone(ZoneInfo("Europe/Madrid"))
        pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text=_latin1(
            f"Verificado con un código por SMS al móvil terminado en {f.sms_movil[-3:]} el {v:%d/%m/%Y a las %H:%M}."))
    try:
        datos = base64.b64decode(f.firma_png.split(",", 1)[1])
        pdf.image(io.BytesIO(datos), w=70)
    except Exception:  # noqa: BLE001 - el PDF sale igual, con la huella
        pdf.multi_cell(0, 5, new_x="LMARGIN", new_y="NEXT", text="(No se pudo dibujar la imagen de la firma)")
    pdf.ln(2)
    pdf.set_font("helvetica", "", 7.5)
    pdf.multi_cell(0, 4, new_x="LMARGIN", new_y="NEXT", text=_latin1(f"Huella SHA-256 del texto, la firma, el firmante y la fecha: {f.huella}. "
                                 f"Dirección IP: {f.ip or '-'}. Navegador: {f.navegador[:120] or '-'}."))
    return bytes(pdf.output())
