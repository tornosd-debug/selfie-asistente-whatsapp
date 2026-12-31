"""TPV virtual Redsys (Santander): enlaces de pago por «Redirección» con firma HMAC SHA-256.

Flujo: el equipo crea un enlace (POST /api/v1/pagos) → la clienta abre /pagar/{token}, que la lleva a la pasarela del
banco → el banco avisa a /api/v1/pagos/redsys/notificacion con una firma que se comprueba aquí; solo esa notificación
marca un pago como «pagado» (nunca la página a la que vuelve la clienta). Sin claves en el servidor no hace nada.

Variables de entorno (las pone david en Railway; este código nunca las muestra ni las guarda en la base de datos):
  REDSYS_FUC        código de comercio (9 cifras)
  REDSYS_TERMINAL   número de terminal (por defecto 1)
  REDSYS_CLAVE      clave SHA-256 del comercio (base64)
  REDSYS_ENTORNO    «pruebas» (por defecto) o «real»
  REDSYS_URL_PUBLICA  dirección pública del servidor (por defecto, URL_PUBLICA o la de Railway)
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import json
import os
import re
import logging
import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import condiciones_pago
from ..url_publica import url_publica
from .api import Quien, nucleo_actual, quien, sesion, solo_admin, permiso
from .modelos import Clienta, PagoRedsys, Servicio

try:  # cryptography ≥ 43 movió 3DES a «decrepit»
    from cryptography.hazmat.decrepit.ciphers.algorithms import TripleDES
except ImportError:  # pragma: no cover
    from cryptography.hazmat.primitives.ciphers.algorithms import TripleDES
from cryptography.hazmat.primitives.ciphers import Cipher, modes

router = APIRouter(tags=["pagos"])
log = logging.getLogger("selfie.redsys")

URLS = {"pruebas": "https://sis-t.redsys.es:25443/sis/realizarPago", "real": "https://sis.redsys.es/sis/realizarPago"}
TIPOS = ("senal", "bono", "tarjeta_regalo", "otro")
MAX_CENT = 200_000


class Config:
    def __init__(self) -> None:
        e = os.environ
        self.fuc = e.get("REDSYS_FUC", "").strip()
        self.terminal = e.get("REDSYS_TERMINAL", "1").strip() or "1"
        self.clave = e.get("REDSYS_CLAVE", "").strip()
        self.entorno = "real" if e.get("REDSYS_ENTORNO", "pruebas").strip().lower() == "real" else "pruebas"
        self.url_publica = (e.get("REDSYS_URL_PUBLICA", "").strip() or url_publica()).rstrip("/")

    @property
    def lista(self) -> bool:
        return bool(self.fuc and self.clave)

    @property
    def cobro_clientas(self) -> bool:
        """Interruptor general: mientras no sea «si» OlivIA no pide ni manda pagos online a las clientas
        (reservas, tarjeta regalo web, reincidentes). El equipo sí puede crear enlaces a mano en Control › Pagos."""
        return os.environ.get("COBRO_CLIENTAS", "no").strip().lower() in ("si", "sí", "yes", "true", "1")


# --- Firma ------------------------------------------------------------------------------

def _clave_pedido(clave_b64: str, pedido: str) -> bytes:
    """Clave del pedido: la del comercio cifrada con 3DES-CBC (IV a ceros) sobre el número de pedido rellenado con ceros."""
    clave = base64.b64decode(clave_b64)
    datos = pedido.encode()
    datos += b"\0" * (-len(datos) % 8)
    c = Cipher(TripleDES(clave), modes.CBC(b"\0" * 8)).encryptor()
    return c.update(datos) + c.finalize()


def diagnostico_clave(clave: str) -> dict:
    """Solo comprueba la forma de la clave (nunca la devuelve): hay que poder firmar con ella."""
    if not clave:
        return {"valida": False, "motivo": "vacía"}
    try:
        n = len(base64.b64decode(clave, validate=True))
        _clave_pedido(clave, "000000000001")
    except Exception:
        return {"valida": False, "motivo": "no es una clave Redsys válida (debe ser base64 de 16 o 24 bytes: unos 32 caracteres, sin comillas ni espacios)", "caracteres": len(clave)}
    # La clave pública de pruebas de Redsys es conocida (no es secreta): si es esa, nunca valdrá en el entorno real.
    return {"valida": True, "bytes": n, "es_clave_publica_de_pruebas": clave == "sq7HjrUOBfKmC576ILgskD5srU870gJ7"}


def firmar(clave_b64: str, pedido: str, parametros_b64: str) -> str:
    return base64.b64encode(hmac.new(_clave_pedido(clave_b64, pedido), parametros_b64.encode(), hashlib.sha256).digest()).decode()


def _b64_seguro(t: str) -> str:
    return t.replace("-", "+").replace("_", "/") + "=" * (-len(t) % 4)


def parametros_de(b64: str) -> dict:
    return json.loads(base64.b64decode(_b64_seguro(b64)).decode())


def comprobar_notificacion(clave_b64: str, parametros_b64: str, firma: str) -> dict | None:
    """Devuelve los parámetros si la firma del banco es válida; None si no."""
    try:
        datos = parametros_de(parametros_b64)
        pedido = datos.get("Ds_Order") or datos.get("DS_ORDER") or ""
        esperada = firmar(clave_b64, pedido, parametros_b64)
    except Exception:
        return None
    # La firma de vuelta viene en base64 «seguro para URL»: se compara normalizada
    ok = hmac.compare_digest(_b64_seguro(firma).rstrip("="), esperada.rstrip("="))
    return datos if ok else None


def formulario_pago(cfg: Config, pago: PagoRedsys) -> dict:
    params = {
        "DS_MERCHANT_AMOUNT": str(pago.importe_cent),
        "DS_MERCHANT_ORDER": pago.pedido,
        "DS_MERCHANT_MERCHANTCODE": cfg.fuc,
        "DS_MERCHANT_CURRENCY": "978",
        "DS_MERCHANT_TRANSACTIONTYPE": "0",
        "DS_MERCHANT_TERMINAL": cfg.terminal,
        "DS_MERCHANT_MERCHANTURL": f"{cfg.url_publica}/api/v1/pagos/redsys/notificacion",
        "DS_MERCHANT_URLOK": f"{cfg.url_publica}/pagar/{pago.token}/resultado",
        "DS_MERCHANT_URLKO": f"{cfg.url_publica}/pagar/{pago.token}/resultado",
        "DS_MERCHANT_PRODUCTDESCRIPTION": pago.concepto[:125],
        "DS_MERCHANT_CONSUMERLANGUAGE": "001",
    }
    b64 = base64.b64encode(json.dumps(params, separators=(",", ":")).encode()).decode()
    return {"Ds_SignatureVersion": "HMAC_SHA256_V1", "Ds_MerchantParameters": b64, "Ds_Signature": firmar(cfg.clave, pago.pedido, b64)}


# --- API del equipo ------------------------------------------------------------------------

class PagoIn(BaseModel):
    importe: float = Field(gt=0, le=MAX_CENT / 100)
    concepto: str = Field(min_length=3, max_length=120)
    tipo: str = "otro"
    clienta_id: int | None = None


def _ver(p: PagoRedsys, cfg: Config) -> dict:
    return {"id": p.id, "importe": p.importe_cent / 100, "concepto": p.concepto, "tipo": p.tipo, "estado": p.estado,
            "clienta_id": p.clienta_id, "entorno": p.entorno, "creado": p.creado.isoformat(),
            "pagado_en": p.pagado_en.isoformat() if p.pagado_en else None,
            "promo_codigo": p.promo_codigo, "promo_descuento_precio": p.promo_descuento_precio_cent / 100,
            "excepcion": p.excepcion, "excepcion_motivo": p.excepcion_motivo, "excepcion_por": p.excepcion_por, "cita_id": p.cita_id, "libera_en": p.libera_en.isoformat() if p.libera_en else None,
            "enviado_en": p.enviado_en.isoformat() if p.enviado_en else None, "enlace": f"{cfg.url_publica}/pagar/{p.token}"}


@router.get("/api/v1/pagos/estado", dependencies=[Depends(permiso("cobrar"))])
def estado(_: Quien = Depends(quien)) -> dict:
    c = Config()
    return {"configurado": c.lista, "entorno": c.entorno, "terminal": c.terminal, "cobro_clientas": c.cobro_clientas, "clave": diagnostico_clave(c.clave)}


@router.get("/api/v1/pagos/senal", dependencies=[Depends(permiso("cobrar"))])
def senal(servicio_id: int, _: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Señal que corresponde a un servicio según la regla (porcentaje del precio en tratamientos largos)."""
    sv = s.get(Servicio, servicio_id)
    if sv is None:
        raise HTTPException(404, "No existe ese servicio")
    return {"servicio": sv.nombre, "precio": float(sv.precio), "duracion_min": sv.duracion_min,
            "senal": condiciones_pago.senal_cent(sv.precio, sv.duracion_min) / 100, "regla": condiciones_pago.reglas()}


@router.post("/api/v1/pagos", status_code=201, dependencies=[Depends(permiso("cobrar"))])
def crear(datos: PagoIn, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    cfg = Config()
    if not cfg.lista:
        raise HTTPException(503, "El TPV virtual aún no está configurado en el servidor (faltan REDSYS_FUC y REDSYS_CLAVE)")
    if datos.tipo not in TIPOS:
        raise HTTPException(422, f"Tipo no válido: {', '.join(TIPOS)}")
    if datos.clienta_id is not None and s.get(Clienta, datos.clienta_id) is None:
        raise HTTPException(404, "No existe esa clienta")
    p = PagoRedsys(token=secrets.token_urlsafe(24), pedido=f"tmp{secrets.token_hex(4)}"[:12],
                   importe_cent=round(datos.importe * 100), concepto=datos.concepto.strip(), tipo=datos.tipo,
                   clienta_id=datos.clienta_id, entorno=cfg.entorno, creado_por=q.nombre)
    s.add(p)
    s.flush()
    # Pedido: 4 cifras + resto (el banco exige que empiece por 4 dígitos); único por pago
    p.pedido = f"{p.id:012d}"
    s.commit()
    return _ver(p, cfg)


class SenalCitaIn(BaseModel):
    cita_id: int
    retener: bool = False  # True: la cita queda «pendiente de pago» y se libera sola pasado el plazo
    importe: float | None = Field(default=None, gt=0, le=MAX_CENT / 100)  # solo si el servicio no lleva señal por regla


@router.post("/api/v1/pagos/senal-cita", status_code=201, dependencies=[Depends(permiso("cobrar"))])
def senal_de_cita(datos: SenalCitaIn, q: Quien = Depends(quien), s: Session = Depends(sesion)) -> dict:
    """Botón «Enlace de señal» de la cita: crea el enlace (no lo manda). No depende de COBRO_CLIENTAS: lo pide una persona."""
    from . import senal_cita
    cfg = Config()
    if not cfg.lista:
        raise HTTPException(503, "El TPV virtual aún no está configurado en el servidor (faltan REDSYS_FUC y REDSYS_CLAVE)")
    p = senal_cita.crear_senal(s, cfg, datos.cita_id, retener=datos.retener, creado_por=q.nombre,
                               importe_cent=round(datos.importe * 100) if datos.importe else None)
    if p is None:
        raise HTTPException(422, "Esta cita no lleva señal por la regla (servicios de 50 min o menos): indica tú el importe")
    s.commit()
    return {**_ver(p, cfg), "retencion_min": senal_cita.retencion_min()}


@router.post("/api/v1/pagos/{pago_id}/enviar-whatsapp", dependencies=[Depends(permiso("cobrar"))])
def enviar_por_whatsapp(pago_id: int, n=Depends(nucleo_actual), s: Session = Depends(sesion)) -> dict:
    """Manda el enlace de un pago pendiente a la clienta por WhatsApp. Dentro de las 24 h desde su último mensaje va como
    texto; fuera, con la plantilla aprobada (WA_PLANTILLA_PAGO). Lo pide una persona, así que pasa aunque los envíos
    automáticos estén apagados."""
    cfg = Config()
    p = s.get(PagoRedsys, pago_id)
    if p is None:
        raise HTTPException(404, "No existe ese pago")
    if p.estado != "pendiente":
        raise HTTPException(409, "Ese pago ya no está pendiente")
    c = s.get(Clienta, p.clienta_id) if p.clienta_id else None
    if c is None or not c.movil_normalizado:
        raise HTTPException(422, "La clienta no tiene móvil en su ficha")
    if n.enviar_whatsapp is None:
        raise HTTPException(503, "WhatsApp no está conectado todavía (faltan las claves de Meta)")
    from .modelos import Conversacion, Mensaje, ahora
    from datetime import timedelta
    ultimo = s.scalar(select(Mensaje.creado).join(Conversacion, Mensaje.conversacion_id == Conversacion.id)
                      .where(Conversacion.canal == "whatsapp", Conversacion.contacto == c.movil_normalizado,
                             Mensaje.sentido == "entrante").order_by(Mensaje.id.desc()).limit(1))
    if ultimo is not None and ultimo.tzinfo is None:
        ultimo = ultimo.replace(tzinfo=ahora().tzinfo)
    enlace = f"{cfg.url_publica}/pagar/{p.token}"
    importe = f"{p.importe_cent / 100:.2f}".replace(".", ",") + " €"
    try:
        if ultimo is not None and ahora() - ultimo < timedelta(hours=24):
            from . import senal_cita
            texto = (f"Hola, te mandamos el enlace para pagar {p.concepto} ({importe}):\n{enlace}"
                     + (f"\nTe guardamos el hueco {senal_cita.retencion_min()} minutos." if p.libera_en else ""))
            n.enviar_whatsapp(c.movil_normalizado, texto)
        else:
            if n.enviar_pago_whatsapp is None:
                raise HTTPException(409, "Han pasado más de 24 h desde su último mensaje y la plantilla no está disponible: copia el enlace y mándalo desde el móvil")
            texto = f"[plantilla de pago] {p.concepto} · {importe}"
            n.enviar_pago_whatsapp(c.movil_normalizado, c.nombre or "", p.concepto, importe, p.token)
    except HTTPException:
        raise
    except Exception as e:  # noqa: BLE001
        log.exception("No se pudo mandar el enlace de pago por WhatsApp")
        raise HTTPException(502, "WhatsApp no aceptó el mensaje (si pasaron más de 24 h, la plantilla debe estar aprobada). Copia el enlace y mándalo desde el móvil.") from e
    p.enviado_en = ahora()
    s.commit()
    n.registrar_whatsapp(telefono=c.movil_normalizado, sentido="saliente", autor="equipo", texto=texto)
    return {"ok": True}


class ExcepcionIn(BaseModel):
    accion: str = Field(pattern="^(devolver|conservar_credito)$")
    motivo: str = Field(min_length=3, max_length=300)


@router.post("/api/v1/pagos/{pago_id}/excepcion")
def excepcion(pago_id: int, datos: ExcepcionIn, q: Quien = Depends(solo_admin), s: Session = Depends(sesion)) -> dict:
    """Excepción manual a la cláusula (p. ej. enfermedad justificada): devolver la señal o dejarla como crédito para otra fecha.
    Solo anota la decisión y quién la tomó; la devolución del dinero se hace en el panel de Redsys."""
    p = s.get(PagoRedsys, pago_id)
    if p is None:
        raise HTTPException(404, "No existe ese pago")
    if p.estado != "pagado":
        raise HTTPException(409, "Solo se pueden hacer excepciones sobre pagos ya cobrados")
    p.excepcion, p.excepcion_motivo = datos.accion, datos.motivo.strip()
    p.excepcion_por, p.excepcion_en = q.nombre, datetime.now(timezone.utc)
    s.commit()
    return _ver(p, Config())


@router.get("/api/v1/pagos", dependencies=[Depends(permiso("cobrar"))])
def listar(_: Quien = Depends(quien), s: Session = Depends(sesion), clienta_id: int | None = None) -> list[dict]:
    cfg = Config()
    consulta = select(PagoRedsys).order_by(PagoRedsys.id.desc()).limit(200)
    if clienta_id:
        consulta = consulta.where(PagoRedsys.clienta_id == clienta_id)
    return [_ver(p, cfg) for p in s.scalars(consulta)]


# --- Páginas públicas ----------------------------------------------------------------------

def _boton_whatsapp(token: str = "") -> str:
    """Botón verde a WhatsApp del centro con el mensaje sobre el pago ya escrito (wa.me)."""
    from urllib.parse import quote
    numero = re.sub(r"\D", "", os.environ.get("RESERVA_WA_NUMERO", "").strip()) or "34954424813"
    texto = "Hola, tengo un problema con un pago online" + (f" (referencia {token[:6]})" if token else "") + ". ¿Me ayudáis?"
    return (f"<p><a href='https://wa.me/{numero}?text={quote(texto)}' style='display:inline-block;background:#25d366;color:#fff;"
            "padding:.8rem 1.4rem;border-radius:.6rem;text-decoration:none;font-weight:bold'>Escribir por WhatsApp</a></p>")


def _pagina(titulo: str, cuerpo: str, status: int = 200) -> HTMLResponse:
    return HTMLResponse(
        f"<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
        f"<meta name=robots content=noindex><title>{html.escape(titulo)}</title>"
        "<body style='font-family:system-ui;max-width:28rem;margin:4rem auto;padding:0 1rem;text-align:center'>"
        f"{cuerpo}</body>", status_code=status, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


def _pago_por_token(n, token: str) -> tuple[Session, PagoRedsys | None]:
    s = n.sesiones()
    return s, s.scalar(select(PagoRedsys).where(PagoRedsys.token == token))


@router.get("/pagar/{token}", include_in_schema=False)
def pagar(token: str, n=Depends(nucleo_actual)) -> HTMLResponse:
    cfg = Config()
    s, p = _pago_por_token(n, token)
    with s:
        if p is None or not cfg.lista:
            return _pagina("Pago", "<h2>Este enlace de pago no está disponible</h2><p>Escríbenos por WhatsApp y te ayudamos.</p>" + _boton_whatsapp(), 404)
        if p.estado == "pagado":
            return _pagina("Pago", "<h2>Este pago ya está hecho</h2><p>¡Gracias!</p>")
        if p.estado == "anulado":
            return _pagina("Pago", "<h2>Este enlace ha caducado</h2><p>El hueco de tu cita se ha liberado por no llegar la señal a tiempo. "
                           "Escríbenos por WhatsApp y te buscamos otro.</p>" + _boton_whatsapp(), 410)
        if p.entorno != cfg.entorno:
            return _pagina("Pago", "<h2>Este enlace ya no es válido</h2><p>Pídenos uno nuevo por WhatsApp.</p>", 410)
        euros = f"{p.importe_cent / 100:.2f}".replace(".", ",")
        return _pagina("Pago seguro", f"<h2>Selfie Beauty</h2><p>{html.escape(p.concepto)}: <b>{euros} €</b></p>"
                       f"<form method=post action='/pagar/{html.escape(token)}'>"
                       "<p><label><input type=checkbox name=acepto value=1 required> He leído y acepto la <a href=\"/condiciones-pago\" target=_blank rel=noopener>política de cancelaciones</a></label></p>"
                       "<button style='font-size:1.1rem;padding:.7rem 1.5rem'>Continuar al pago con tarjeta</button></form>"
                       "<p style='font-size:.8rem;color:#666'>Después serás dirigida a la pasarela segura de Banco Santander.</p>"
                       + (_formulario_tarjeta_regalo(token) if p.tipo != "tarjeta_regalo" else ""))


def _formulario_tarjeta_regalo(token: str, error: str = "") -> str:
    return ("<hr style='margin:1.5rem 0;border:0;border-top:1px solid #ddd'>"
            f"<form method=post action='/pagar/{html.escape(token)}/tarjeta'>"
            "<p><b>¿Tienes una tarjeta regalo o un código promocional?</b><br>Escríbelo aquí y se descuenta de este pago.</p>"
            + (f"<p style='color:#b3261e'>{html.escape(error)}</p>" if error else "")
            + "<p><input name=codigo maxlength=20 required autocomplete=off autocapitalize=characters "
            "style='font-size:1.2rem;padding:.5rem;width:11rem;text-align:center;letter-spacing:.1em;text-transform:uppercase'></p>"
            "<button style='font-size:1rem;padding:.5rem 1.2rem'>Aplicar</button></form>")


@router.post("/pagar/{token}/tarjeta", include_in_schema=False)
async def pagar_con_tarjeta_regalo(token: str, request: Request, n=Depends(nucleo_actual)) -> HTMLResponse:
    """Descuenta del pago el saldo de una tarjeta regalo (código de 5 cifras). Si la cubre entera, el pago queda hecho;
    si no, queda por pagar solo la diferencia con la tarjeta del banco."""
    from decimal import Decimal
    from .marketing import _estado_tarjeta
    from .modelos import MovimientoTarjetaRegalo, TarjetaRegalo
    from .tarjeta_regalo_web import _ip, _limitar
    cfg = Config()
    f = await request.form()
    codigo = str(f.get("codigo", "")).strip()
    s, p = _pago_por_token(n, token)
    with s:
        if p is None or not cfg.lista or p.entorno != cfg.entorno or p.estado == "pagado" or p.tipo == "tarjeta_regalo":
            return _pagina("Pago", "<h2>Este enlace de pago no está disponible</h2>", 404)
        try:
            _limitar("tarjeta:" + _ip(request), 10, 3600)
            _limitar("tarjeta-pago:" + token, 5, 3600)
        except HTTPException:
            return _pagina("Pago", "<h2>Demasiados intentos</h2><p>Prueba más tarde o escríbenos por WhatsApp.</p>", 429)
        t = s.scalar(select(TarjetaRegalo).where(TarjetaRegalo.codigo == codigo)) if codigo.isdigit() and len(codigo) == 5 else None
        if t is None:  # no es una tarjeta regalo: puede ser un código promocional
            from .promos import aplicar
            ok, msg = aplicar(s, p, codigo)
            if ok:
                return _pagina("Pago", f"<h2>{html.escape(msg)}</h2><p><a href='/pagar/{html.escape(token)}'>Continuar al pago</a></p>")
            if msg != "Ese código no es válido.":
                return _pagina("Pago", f"<h2>Selfie Beauty</h2>{_formulario_tarjeta_regalo(token, msg)}<p><a href='/pagar/{html.escape(token)}'>Volver</a></p>", 400)
        if t is None or _estado_tarjeta(t) != "activa":
            return _pagina("Pago", f"<h2>Selfie Beauty</h2>{_formulario_tarjeta_regalo(token, 'Ese código no es válido o la tarjeta no tiene saldo. Revísalo o escríbenos por WhatsApp.')}"
                           f"<p><a href='/pagar/{html.escape(token)}'>Volver</a></p>", 400)
        if t.asignada_clienta_id is not None and p.clienta_id is not None and t.asignada_clienta_id != p.clienta_id:
            return _pagina("Pago", "<h2>Esa tarjeta es de otra persona</h2><p>Escríbenos por WhatsApp y lo vemos.</p>" + _boton_whatsapp(token), 403)
        usar = min(Decimal(t.saldo), Decimal(p.importe_cent) / 100)
        t.saldo -= usar
        t.movimientos.append(MovimientoTarjetaRegalo(tipo="canje", importe=usar, por="Pago online", nota=f"Pago {p.pedido}: {p.concepto}"[:300]))
        cent = int(usar * 100)
        quedan = p.importe_cent - cent
        if quedan <= 0:
            p.estado, p.pagado_en, p.autorizacion = "pagado", datetime.now(timezone.utc), ("TR" + t.codigo)[:20]
            from .promos import contar_uso
            contar_uso(s, p)
            s.commit()
            return _pagina("Pago", f"<h2>Pago hecho con tu tarjeta regalo</h2><p>Se han descontado {usar:.2f} € de la tarjeta.</p>".replace(".", ","))
        p.importe_cent = quedan
        p.concepto = f"{p.concepto} (tarjeta regalo −{usar:.2f} €)"[:120]
        s.commit()
        return _pagina("Pago", f"<h2>Tarjeta regalo aplicada</h2><p>Se han descontado {usar:.2f} €. Te queda por pagar {quedan / 100:.2f} €.</p>"
                       f"<p><a href='/pagar/{html.escape(token)}'>Continuar al pago</a></p>".replace(".", ","))


@router.post("/pagar/{token}", include_in_schema=False)
async def pagar_aceptando(token: str, request: Request, n=Depends(nucleo_actual)) -> HTMLResponse:
    """Registra que aceptó las condiciones y la envía a la pasarela del banco."""
    cfg = Config()
    f = await request.form()
    s, p = _pago_por_token(n, token)
    with s:
        if p is None or not cfg.lista or p.entorno != cfg.entorno or p.estado in ("pagado", "anulado"):
            return _pagina("Pago", "<h2>Este enlace de pago no está disponible</h2>", 404)
        if not f.get("acepto"):
            return _pagina("Pago", f"<h2>Debes aceptar las condiciones</h2><p><a href='/pagar/{html.escape(token)}'>Volver</a></p>", 400)
        p.condiciones_version, p.condiciones_aceptadas = condiciones_pago.VERSION, datetime.now(timezone.utc)
        s.commit()
        try:
            campos = formulario_pago(cfg, p)
        except Exception:
            return _pagina("Pago", "<h2>El pago online no está disponible ahora</h2><p>Escríbenos por WhatsApp y lo resolvemos.</p>" + _boton_whatsapp(token), 503)
        entradas = "".join(f"<input type=hidden name={k} value='{html.escape(v, quote=True)}'>" for k, v in campos.items())
        return _pagina("Pago seguro", f"<form id=f method=post action='{URLS[cfg.entorno]}'>{entradas}"
                       "<button>Ir al pago seguro</button></form><script>document.getElementById('f').submit()</script>")


@router.get("/pagar/{token}/resultado", include_in_schema=False)
def resultado(token: str, n=Depends(nucleo_actual)) -> HTMLResponse:
    s, p = _pago_por_token(n, token)
    with s:
        if p is not None and p.estado == "pagado":
            return _pagina("Pago", "<h2>Pago recibido</h2><p>¡Gracias! Te lo confirmamos por WhatsApp.</p>")
        return _pagina("Pago", "<h2>No hemos recibido el pago</h2><p>Si lo has hecho y el banco te ha cobrado, "
                       "escríbenos por WhatsApp y lo comprobamos enseguida.</p>" + _boton_whatsapp(token))


@router.post("/api/v1/pagos/redsys/notificacion", include_in_schema=False)
async def notificacion(request: Request, n=Depends(nucleo_actual)) -> dict:
    cfg = Config()
    if not cfg.lista:
        raise HTTPException(503, "TPV sin configurar")
    f = await request.form()
    datos = comprobar_notificacion(cfg.clave, str(f.get("Ds_MerchantParameters", "")), str(f.get("Ds_Signature", "")))
    if datos is None:
        raise HTTPException(400, "Firma no válida")
    pedido = datos.get("Ds_Order") or datos.get("DS_ORDER") or ""
    with n.sesiones() as s:
        p = s.scalar(select(PagoRedsys).where(PagoRedsys.pedido == pedido))
        if p is None:
            raise HTTPException(404, "Pedido desconocido")
        cod = str(datos.get("Ds_Response", ""))
        autorizado = cod.isdigit() and int(cod) <= 99 and str(datos.get("Ds_Amount", "")) == str(p.importe_cent)
        if p.estado != "pagado":  # un pago confirmado no se vuelve a tocar
            p.codigo_respuesta = cod[:10]
            p.autorizacion = str(datos.get("Ds_AuthorisationCode", ""))[:20]
            if autorizado:
                p.estado, p.pagado_en = "pagado", datetime.now(timezone.utc)
                from .promos import contar_uso
                contar_uso(s, p)
            else:
                p.estado = "denegado"
            s.commit()
            if autorizado:
                from . import tarjeta_regalo_web
                tarjeta_regalo_web.al_pagar(s, p)  # tarjeta regalo pedida por la web: se activa y se hace su vídeo
                from . import senal_cita
                senal_cita.al_pagar(s, p)  # señal de una cita: deja de estar «pendiente de pago»
    return {"ok": True}


@router.get("/condiciones-pago", include_in_schema=False)
def pagina_condiciones() -> HTMLResponse:
    """Página pública con la cláusula completa: para enlazarla desde /reservar/ y la web."""
    nombres = {"senal": "Señales de reserva", "bono": "Bonos", "tarjeta_regalo": "Tarjetas regalo"}
    cuerpo = "<h2>Política de cancelaciones y devoluciones</h2>"
    for t, nom in nombres.items():
        cuerpo += f"<h3>{nom}</h3><ul style='text-align:left'>" + "".join(f"<li>{html.escape(x)}</li>" for x in condiciones_pago.POR_TIPO[t]) + "</ul>"
    cuerpo += "<h3>Faltas y anulaciones de última hora</h3><ul style='text-align:left'>" + "".join(f"<li>{html.escape(x)}</li>" for x in condiciones_pago.FALTAS) + "</ul>"
    cuerpo += "<h3>Bonos, tarjetas regalo y otros pagos</h3><ul style='text-align:left'>" + "".join(f"<li>{html.escape(x)}</li>" for x in condiciones_pago.COMUNES) + "</ul>"
    return _pagina("Política de cancelaciones", cuerpo)
