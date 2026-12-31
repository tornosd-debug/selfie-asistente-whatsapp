# Plantilla de WhatsApp: enlace de pago de la señal

Se usa cuando el equipo manda el enlace de pago de una cita pasadas 24 h desde el último mensaje de la clienta
(dentro de las 24 h se manda como texto normal). Nombre configurable con `WA_PLANTILLA_PAGO`.

- Nombre: `enlace_pago_senal`, categoría **Utilidad**, idioma `es`
- Cuerpo (3 variables: nombre de pila, concepto, importe; ejemplos `Ana`, `Señal cita 07/01 10:00 Cuerpo firme`, `35,00 €`):

      Hola {{1}}, para confirmar tu cita en Selfie Beauty necesitamos una señal: {{2}} ({{3}}). Pulsa el botón para pagarla con tarjeta. Si no la recibimos a tiempo, el hueco se libera. Antes de pagar verás nuestra política de cancelaciones.

- Botón URL «Pagar señal»: `https://app.selfie-beauty.com/pagar/{{1}}` (la variable es el token del pago).
- Enviarla a revisión: `POST /diagnostico/plantillas/crear-pago` (solo administración). Estado: `GET /diagnostico/plantillas`.
