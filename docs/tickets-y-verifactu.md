# Caja propia: tickets (factura simplificada) y sistema de facturación

Módulo: `app/nucleo/tickets.py`. Pantalla: Configuración › Tickets y Nueva venta (Cobrar).

## Qué emite
Solo **facturas simplificadas** (F2, el «ticket») y **rectificativas simplificadas** (R5, devoluciones). Nunca facturas
completas. Un salón de belleza puede usar factura simplificada hasta 3.000 € IVA incluido (art. 4 del RD 1619/2012:
peluquerías e institutos de belleza; 400 € como regla general). OlivIA rechaza tickets de más de 3.000 €.

Contenido del ticket (art. 7 RD 1619/2012): número y serie correlativos, fecha de expedición, NIF y razón social del
emisor, descripción de los servicios/productos, tipo de IVA («IVA incluido» + desglose), total, y en las rectificativas la
referencia a la factura rectificada y el motivo.

## Interruptor
`ajustes_tickets.activo`, apagado de serie. Encenderlo exige NIF, razón social y domicilio, y confirmar que Koibox deja de
emitir tickets (dos numeraciones legales a la vez no valen). Encender y apagar queda en el registro de eventos.
Apagado, «Nueva venta» sigue siendo el registro interno «No es ticket» y no cuenta en Caja ni en Estadísticas.

## Qué cumple ya (RD 1007/2023 y Orden HAC/1177/2024)
- Numeración correlativa por serie, sin huecos (el número se reserva en la misma transacción que el ticket).
- Registros inalterables: el ORM rechaza UPDATE/DELETE y la base de datos también (disparador en SQLite y Postgres).
- Huella SHA-256 encadenada con los campos y el orden de la Orden (probada con el ejemplo publicado).
- Registro de eventos encadenado (ajustes, rectificativas, cierres de caja, verificaciones, exportaciones).
- Comprobación de integridad (cadenas y numeración) y exportación JSON de los registros.

## Lo que NO cubre todavía (necesita asesoría o certificado)
1. **Firma electrónica** de los registros (obligatoria en modo no verificable) y su certificado.
2. **Envío a la AEAT** (VERI*FACTU) y **formato XML oficial** de los registros.
3. **Declaración responsable** del productor del programa (art. 13 RD 1007/2023): si OlivIA es solo para uso propio del
   salón, la asesoría debe decir si hay que hacerla igualmente.
4. **QR**: ajuste `con_qr` (apagado). Sin envío a la AEAT el QR no se podría comprobar.
5. Si una clienta empresaria o profesional pide **factura completa**, este módulo no la emite.
6. Calendario: el RDL 43/2026 aplaza la obligación de uso al 6-oct-2028; verificar convalidación en el Congreso en BOE
   o AEAT (las fuentes consultadas son secundarias, no el BOE).
7. **IVA de las tarjetas regalo**: hoy el ticket de venta de una tarjeta lleva IVA 21 %. Si es un bono multiuso, el IVA
   puede devengarse al canjearla, no al venderla: confirmar con la asesoría antes de usar tarjetas en serio.
8. Stock: el cobro descuenta existencias solo de productos con existencias apuntadas (nunca queda negativo) y la
   devolución las repone.

## Día del corte (lista)
1. Exportar todo de Koibox y anotar el último número de ticket. 2. Rellenar datos del emisor en Configuración › Tickets.
3. Apagar emisión en Koibox. 4. Encender tickets propios. 5. Imprimir un ticket de prueba y revisarlo con la asesoría.
6. Comprobar integridad al cierre de cada semana.
