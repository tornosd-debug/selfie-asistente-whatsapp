# Asistente de WhatsApp · Selfie Beauty

Contesta a las clientas por WhatsApp, consulta los huecos reales de la agenda de
Koibox y reserva citas. Cuando no puede resolver algo (dudas de salud, quejas, pagos) pasa la conversación al equipo, que la sigue desde
la app de WhatsApp Business del móvil.

## Qué hace y qué no

| Hace | No hace (lo pasa a recepción) |
|---|---|
| Responder dudas de servicios, precios y horario | Cambiar o anular citas con menos de 24 h, o citas de servicios enlazados |
| Buscar huecos libres por servicio, día y profesional | Consejos médicos o contraindicaciones |
| Reservar la cita en Koibox tras un "sí" explícito | Cobros, bonos, quejas |
| Crear la ficha de la clienta si es nueva | Audios e imágenes (pide que lo escriban) |
| Enviar recordatorios el día antes (opcional) | |
| Cambiar o anular citas (opcional, `CAMBIOS_CITAS=si`) | |

### Activar cambios y anulaciones

1. Abre `/diagnostico/estados` en el servidor: lista los estados de cita de Koibox
   (id y nombre, sin datos de clientas). Apunta el id de la anulación por la clienta.
2. En Railway pon `ESTADO_ANULADA_ID=<ese id>` y `CAMBIOS_CITAS=si`.
3. Prueba con una cita de prueba a tu nombre, nunca con la de una clienta.

Si alguien de recepción contesta desde la app del móvil, el asistente deja de
hablar en ese chat durante 12 horas.

## Núcleo del programa de gestión

El servidor también lleva el núcleo del futuro programa de gestión: una base de
datos propia que copia Koibox en modo solo lectura, guarda todas las
conversaciones y ofrece una API (`/api/v1`) para la app del equipo y la web.
Ver [docs/nucleo.md](docs/nucleo.md).

## Cómo está hecho

- `app/main.py`: servidor web que recibe los mensajes de Meta (webhook).
- `app/assistant.py`: instrucciones del asistente y herramientas sobre Koibox.
- `app/koibox.py`: llamadas a la API de Koibox.
- `app/whatsapp.py`: envío de mensajes por la WhatsApp Cloud API, sin intermediarios.
- `app/recordatorios.py`: recordatorios del día siguiente (cron diario).
- `app/store.py`: historial de conversaciones en un archivo SQLite.
- `app/nucleo/`: núcleo del programa de gestión (tablas, copia de Koibox, bandeja, API).

Modelo de IA: Claude Haiku 5.5 (`claude-haiku-5-5`) con esfuerzo bajo, el más
barato, por el tope de 70 €/mes. Se cambia con `CLAUDE_MODEL` sin tocar código.

## Tono: cómo habla el equipo

El asistente imita cómo contesta el equipo por WhatsApp, sin perder la
profesionalidad. Lo aprende de `estilo/estilo.md`: rasgos y ejemplos reales
sacados de conversaciones del salón, sin datos de clientas. Se puede retocar a
mano. Además, cada vez que alguien del equipo contesta desde la app del móvil,
el servidor guarda la pareja pregunta/respuesta (tabla `ejemplos_equipo`) para
poder regenerar la guía más adelante. Ver `estilo/README.md`.

## Coste mensual estimado

- Servidor: 5–10 €.
- Claude Haiku 5.5: unos pocos euros con el volumen del centro.
- WhatsApp: contestar a quien escribe, gratis dentro de las 24 h. Cada
  recordatorio, unos 0,017 € (unos 23 €/mes si se manda uno por cita).

## Puesta en marcha

1. **Clave de Koibox**: Configuración > Claves API > Nueva clave API.
2. **App de Meta**: en developers.facebook.com, crear una app de tipo Business
   con el producto WhatsApp, vinculada al portfolio "Cuenta Selfie". Crear un
   usuario del sistema con permiso sobre la cuenta de WhatsApp y generar un token
   permanente (`whatsapp_business_messaging`, `whatsapp_business_management`).
3. **Clave de Claude**: console.anthropic.com > API Keys.
4. **Servidor**: copiar `.env.example` a `.env`, rellenarlo y arrancar:
   ```
   docker build -t selfie-asistente .
   docker run -d --restart=always --env-file .env -v $PWD/data:/app/data -p 8000:8000 selfie-asistente
   ```
   Necesita una dirección https pública (p. ej. con Caddy o el proxy del hosting).
5. **Webhook en Meta**: URL `https://TU-DOMINIO/webhook`, token de verificación
   igual a `WA_VERIFY_TOKEN`, suscribir los campos `messages` y `smb_message_echoes`.
6. **Pruebas en el 911** (número "Selfie IA"), solo con móviles del equipo.
7. **Paso al 954** cuando funcione: cambiar `WA_PHONE_NUMBER_ID`.
8. **Recordatorios** (opcional): crear en Meta la plantilla `recordatorio_cita`
   (categoría Utilidad), esperar la aprobación, poner `RECORDATORIOS_ACTIVOS=si`
   y programar `python -m app.recordatorios` cada día a las 11:00. Antes, comprobar
   que GoHighLevel no manda ya recordatorios, para no duplicarlos.

## Pruebas

```
pip install -r requirements-dev.txt
pytest
```
Las pruebas simulan Koibox, WhatsApp y Claude: no hacen llamadas reales.

## App del equipo

Bandeja unificada, agenda, fichas y cuentas del equipo en `/equipo/`. Ver [docs/equipo.md](docs/equipo.md).
