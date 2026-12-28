# Plantilla de WhatsApp: confirmación de una cita cogida por teléfono

Cuando OlivIA coge una cita por teléfono manda el detalle por WhatsApp. Si la clienta no ha escrito en las últimas 24 h,
Meta solo deja mandarlo con una plantilla. Crear en Meta (WhatsApp Manager › Plantillas):

- Nombre: `confirmacion_llamada` (otro nombre → variable `WA_PLANTILLA_CONFIRMACION` en Railway)
- Categoría: **Utilidad**
- Idioma: Spanish (`es`)
- Cuerpo: `Hola {{1}}, esto es lo que hemos acordado por teléfono: {{2}}. Cualquier cambio, escríbenos por aquí.`
- Ejemplos: {{1}} = `Marta` (sin nombre: `de nuevo`)  {{2}} = `✅ Cita reservada · 📅 Fecha: martes 29 de diciembre, 10:30 · 👤 Profesional: Marga · ✂ Servicios: Corte`
