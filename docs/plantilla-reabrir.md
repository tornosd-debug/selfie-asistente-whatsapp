# Plantilla de WhatsApp: reabrir una conversación

Crear en Meta (WhatsApp Manager › Plantillas):

- Nombre: `reabrir_conversacion` (otro nombre → variable `WA_PLANTILLA_REABRIR` en Railway)
- Categoría: **Utilidad**, idioma Spanish (`es`)
- Cuerpo (una variable, el nombre de pila; ejemplo para Meta: `Ana`):

      Hola {{1}}, te escribimos de Selfie Beauty sobre tu cita o consulta. Contéstanos por aquí y seguimos.

Meta rechaza cuerpos de una palabra («Buenas») y textos de aire promocional; este es neutro y pide respuesta.
En la bandeja, pasadas 24 h, sale el botón «Reabrir conversación». Al contestar la clienta se abre la ventana de 24 h.
