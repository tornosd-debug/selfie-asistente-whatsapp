# Plantilla de WhatsApp: enlace de pago de la señal

Se usa cuando el equipo manda el enlace de pago de una cita pasadas 24 h desde el último mensaje de la clienta
(dentro de las 24 h se manda como texto normal). Nombre configurable con `WA_PLANTILLA_PAGO`.

- Nombre: `enlace_pago_senal`, categoría **Utilidad**, idioma `es`
- Cuerpo (3 variables: nombre de pila, concepto, importe; ejemplos `Ana`, `Señal cita 07/01 10:00 Cuerpo firme`, `35,00 €`):

      Hola {{1}}, tienes una cita reservada en Selfie Beauty pendiente de la señal de pago. Cita: {{2}}. Importe: {{3}}. Puedes abonarla con el botón de abajo para confirmar tu reserva.

- Botón URL «Pagar señal»: `https://app.selfie-beauty.com/pagar/{{1}}` (la variable es el token del pago).
- Enviarla a revisión: `POST /diagnostico/plantillas/crear-pago` (solo administración). Estado: `GET /diagnostico/plantillas`.

Estado: creada a mano en WhatsApp Manager (WABA Selfie Beauty) y enviada a revisión el 31-dic-2026. Con el primer texto («necesitamos una señal… el hueco se libera…») el comprobador de Meta la clasificaba como Autenticación; este texto pasó como Utilidad.
