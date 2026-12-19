# TPV virtual Redsys (enlaces de pago)

Variables en Railway (las pone david; nunca van al repositorio): `REDSYS_FUC`, `REDSYS_TERMINAL` (1 por defecto),
`REDSYS_CLAVE` (clave SHA-256 del comercio), `REDSYS_ENTORNO` (`pruebas` por defecto, `real`), `REDSYS_URL_PUBLICA` (opcional).

- `POST /api/v1/pagos` {importe, concepto, tipo: senal|bono|tarjeta_regalo|otro, clienta_id?} → enlace `/pagar/{token}`.
- `GET /api/v1/pagos`, `GET /api/v1/pagos/estado`.
- El banco avisa a `POST /api/v1/pagos/redsys/notificacion` (firma HMAC_SHA256_V1 comprobada, importe y código 0000–0099).
  Solo ese aviso marca «pagado»; la página de vuelta nunca lo hace.
- En el panel de Redsys la URL de notificación debe apuntar a esa dirección, o bien el terminal debe aceptar la URL enviada en la petición.
- Antes de pagar se muestra la cláusula de devoluciones (app/nucleo/condiciones_pago.py, BORRADOR pendiente de revisión legal) con casilla obligatoria; se guarda versión y hora. Página pública `/condiciones-pago`.
- Los enlaces creados en `pruebas` dejan de valer si se pasa a `real`.
