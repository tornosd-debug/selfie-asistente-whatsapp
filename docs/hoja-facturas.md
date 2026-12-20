# Hoja de facturas para la gestoría

Una hoja de Google con Nº factura, Fecha, Proveedor, CIF, Base imponible, IVA y Total. OlivIA la reescribe sola (A2:G) con las
facturas confirmadas, sin duplicadas (mismo proveedor y número), cada 15 minutos y solo si algo cambió. Es solo de salida.

Variables de Railway: `GOOGLE_SHEETS_CREDENCIALES` (JSON de la cuenta de servicio), opcionales `GOOGLE_SHEETS_FACTURAS_ID` y
`GOOGLE_SHEETS_FACTURAS_PESTANA`. La hoja se comparte con el correo de la cuenta de servicio como editora.

API (solo propietaria): `GET /api/v1/hoja-facturas` (estado y último error), `POST /api/v1/hoja-facturas/sincronizar` (fuerza).
El CIF lo lee la IA de la factura (editable en el borrador) y se recuerda por proveedor (mig. 0057).
