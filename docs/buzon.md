# Buzón de documentos

Pantalla **Buzón** (solo administración). Arrastras PDFs o fotos y OlivIA decide qué son:

| Tipo | Qué hace | ¿Revisión? |
|---|---|---|
| Factura de proveedor (producto) | Borrador en el escáner de facturas: entradas de stock, coste y propuesta de precio | Sí, siempre (decisión de david) |
| Factura de gasto / acreedor (luz, teléfono, gestoría…) | Se confirma sola si proveedor, número, fecha y base están y base + IVA = total; suma en gastos de Caja | Solo si algo no cuadra. Botón «Deshacer» |
| Nómina | Perfil cifrado de la trabajadora (por nombre de pila) y mes | Si no se sabe de quién o de qué mes, o ya hay nómina de ese mes |
| Parte de baja | Perfil cifrado + ausencia «Baja» en Horarios si trae fecha de inicio y de alta | Si no se sabe de quién |
| Parte de alta, contrato, justificante | Perfil cifrado | Igual |
| Otro / no se entiende | Se archiva en «Sin clasificar» y se elige a mano | Sí |

Un **PDF con varias páginas** se separa solo en sus documentos (una factura de 3 hojas sigue siendo uno) y cada parte sigue su camino y su carpeta. Si la IA no separa con coherencia, se trata como un único documento. Hasta 100 páginas.

**Por trimestre:** Gastos y Productos (las compras de producto cuentan también en los gastos del trimestre). **Por año:** Laboral (nóminas, bajas, altas, contratos) y Otros.

Archivo: `AAAA/Tn/<carpeta>/<fecha> <emisor> <número>.pdf`, p. ej. `2026/T4/Productos/2026-12-15 Cosmética Sur F-118.pdf`.

Los originales se guardan cifrados con `NUCLEO_CLAVE_CIFRADO`; sin esa clave los documentos de personal **no** se guardan.
Un archivo idéntico (misma huella) no se sube dos veces.

## Dropbox (cuentas de entrada y de salida)

El Buzón puede vigilar una carpeta de Dropbox (entrada) y dejar lo archivado en otra (salida), desde el servidor. Código en
`app/nucleo/dropbox.py`; el planificador lo revisa cada 15 min y hay «Revisar ahora» en el Buzón.

1. En dropbox.com/developers crear una app «Scoped access» con acceso «Full Dropbox» y permisos `files.content.read`,
   `files.content.write`, `files.metadata.read`, `account_info.read`. Redirect URI:
   `https://selfie-asistente-whatsapp-production.up.railway.app/api/v1/dropbox/callback`.
2. En Railway: `DROPBOX_APP_KEY` y `DROPBOX_APP_SECRET` (y `NUCLEO_CLAVE_CIFRADO`, ya puesta).
3. En Buzón › Dropbox: «Conectar cuenta de entrada» / «de salida» (una vez por cuenta; sirve la misma app) y elegir la carpeta.

Reglas: la entrada mueve lo procesado a `Procesados/AAAA-MM` (no borra); la salida usa modo «add» con renombrado automático
(nunca sobrescribe); cada carpeta de salida lleva un tipo: Escaneadas (productos y gastos), Laboral (datos de salud, sin cifrar en Dropbox, lo pidió david) u Otras; entrada y salida de una misma cuenta no pueden solaparse.
- Factura con misma fecha, número y proveedor que otra registrada (aunque esté en borrador) = estado «duplicada» en el Buzón: se borra el borrador, no suma gasto/stock y no va a Dropbox.
