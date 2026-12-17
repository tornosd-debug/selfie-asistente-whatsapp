# Recordatorios de cita por WhatsApp

Todo está **apagado** hasta que pongas `RECORDATORIOS_ACTIVOS=si`. Mientras tanto no se
manda nada a ninguna clienta y no se crea nada en Meta.

## Qué recibe la clienta

Un mensaje al día anterior a su cita (uno solo aunque tenga varias citas ese día):

> Muy buenas, María 👋 Te recordamos tu cita en Selfie Beauty el martes 13 de enero a las
> 17:30 (Láser piernas completas). ¿Nos confirmas que vienes?
>
> [Confirmo] [No puedo ir]
> _Si no quieres recibir recordatorios, responde BAJA_

| Si la clienta… | El asistente… |
|---|---|
| Pulsa **Confirmo** | "Perfecto, ¡te esperamos! 😊". Lo anota; si pones `ESTADO_CONFIRMADA_ID`, cambia también el estado en Koibox. |
| Pulsa **No puedo ir** | "Vaya. ¿Te buscamos otro día o la anulamos?" con dos botones: **Otro día** / **Anular cita**. |
| Pulsa **Anular cita** | Con `RECORDATORIO_ANULAR=si` la anula en Koibox (estado `ESTADO_ANULADA_ID`, con una nota en observaciones). Si no, pasa a recepción: "Una compañera te la anula en un momento" y avisa a `AVISOS_A`. |
| Pulsa **Otro día** | Con `CAMBIOS_CITAS=si` lo lleva el asistente (busca huecos y la cambia; con menos de `HORAS_MINIMAS_CAMBIO` pasa a recepción). Si no, pasa a recepción. |
| Escribe cualquier cosa | Le contesta el asistente normal, que sabe qué recordatorio recibió. |
| Escribe **BAJA** | No se le vuelven a mandar recordatorios. |

## Cuándo se manda

El propio servidor (no hace falta otro servicio en Railway) mira cada minuto y, a partir de
`RECORDATORIO_HORA` (11:00), manda los de las citas de mañana. Una sola tanda al día aunque el
servidor se reinicie. Pasada `RECORDATORIO_HORA_LIMITE` (20:00) ya no se manda la de ese día.

No se manda a: citas anuladas, perdidas, realizadas o eliminadas; clientas sin móvil (los fijos
se saltan) o sin nombre; quien dijo BAJA; ni dos veces la misma cita.

## Cuánto cuesta y el tope

- Cada recordatorio es un mensaje de **Utilidad**: unos 0,0166 € en España (tarifa de Meta
  desde el 1-oct-2026; compruébala en la tabla de Meta y corrígela con `PRECIOS_WHATSAPP_JSON`
  si cambia). Con ~1.200 clientas al mes: unos **20 €/mes**.
- Desde octubre de 2026 Meta también cobra las respuestas (mensajes de "servicio") a partir de
  la 1.001 del mes en cada número. El servidor lee de cada aviso de Meta si ese mensaje se cobra
  y lleva la cuenta del mes.
- **Tope**: si el gasto de WhatsApp del mes llegara a `TOPE_WHATSAPP_EUR_MES` (35 € por defecto),
  la tanda se para y queda en el registro. Así WhatsApp + servidor (5 $) + Claude quedan por
  debajo de los 70 €/mes.
- `/diagnostico/recordatorios` muestra, sin datos de clientas: si está activo, cuántas se
  mandarían mañana y su coste, el gasto del mes, las respuestas (confirmadas, anuladas…) y si
  Meta ya aprobó la plantilla.

## Pasos para activarlo (david)

1. **Comprobar que nadie más los manda.** Hoy los recordatorios salen por el 954 desde la
   herramienta actual (LeadConnector/GoHighLevel). Si funcionan los dos a la vez, las clientas
   reciben dos. Activa estos solo cuando se apaguen aquellos.
2. **Crear la plantilla en Meta** (una vez, en la cuenta de WhatsApp del número que la va a
   mandar; si luego pasáis al 954, otra vez en la del 954). Dos formas:
   - **A mano** en WhatsApp Manager > Plantillas de mensajes > Crear plantilla:
     categoría *Utilidad*, nombre `recordatorio_cita`, idioma *Español (ESP)*, cuerpo, pie y
     dos botones de respuesta rápida exactamente como salen en `python -m app.plantillas ver`
     (o copiados de `app/plantillas.py`). Ejemplos de las variables: María / martes 13 de
     enero / 17:30 / Láser piernas completas.
   - **Con el script**, con `WA_WABA_ID` y `WA_TOKEN` puestos (p. ej. `railway run`):
     ```
     python -m app.plantillas ver                # cómo queda, sin tocar Meta
     python -m app.plantillas crear --confirmo   # la manda a revisión
     python -m app.plantillas estado             # APPROVED cuando Meta la acepte
     ```
   Si Meta la clasifica como Marketing, no actives nada: cuesta 3,5 veces más y hay que
   retocar el texto.
3. **Modo prueba.** En Railway pon:
   ```
   RECORDATORIOS_ACTIVOS=si
   RECORDATORIOS_SOLO_A=34XXXXXXXXX     (tu móvil, con el 34 delante)
   ```
   y crea en Koibox una cita de prueba para mañana a tu nombre con ese móvil. Al día siguiente
   a las 11:00 te llega solo a ti. Prueba los dos botones.
   (Antes de esperar, mira `/diagnostico/recordatorios`: debe decir `"omitidos": {"modo_prueba": N}`.)
4. **Para todas las clientas**, borra `RECORDATORIOS_SOLO_A`. Opcional:
   - `RECORDATORIO_ANULAR=si` (y `ESTADO_ANULADA_ID=5`) para que "Anular cita" la anule sola
     y libere el hueco sin esperar a recepción.
   - `ESTADO_CONFIRMADA_ID=<id>` si en Koibox hay un estado "Confirmada" (míralo en
     `/diagnostico/estados`).
5. **Apagarlo** en cualquier momento: `RECORDATORIOS_ACTIVOS=no`.

## Archivos

- `app/plantillas.py`: texto de la plantilla y órdenes ver / estado / crear.
- `app/recordatorios.py`: tanda diaria, respuestas a los botones, bajas.
- `app/store.py`: qué se mandó, qué contestó cada clienta y el gasto del mes.
