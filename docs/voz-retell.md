# Llamadas contestadas por OlivIA (Retell AI)

Zadarma desvía la llamada por SIP a Retell; Retell oye y habla, y pide a este servidor qué decir en cada turno
(`app/voz.py`, mismo asistente que el WhatsApp en modo voz).

Pasos en Retell:
1. Crear un agente con **Custom LLM** y la URL `wss://<servidor>/api/v1/voz/llm/<RETELL_WS_TOKEN>`.
2. Webhook del agente (evento `call_ended`): `https://<servidor>/api/v1/voz/evento/<RETELL_WS_TOKEN>`.
3. Voz en español (rápida) y número por SIP trunking con la extensión de Zadarma
   (guía: https://zadarma.com/en/support/instructions/retellai/).
4. En Railway: `RETELL_WS_TOKEN` (clave larga inventada; sin ella el canal de voz no responde).

Al colgar, la transcripción queda en el Chat de la clienta (canal teléfono). Si OlivIA pasó la llamada a una
persona (recado), se crea la tarea «devolver llamada».
