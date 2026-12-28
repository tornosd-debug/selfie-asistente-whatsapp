# Plantillas de WhatsApp: aviso de falta y de anulación tardía

Una variable: `{{1}}` = enlace a la política de cancelaciones (`…/condiciones-pago`; ejemplo para Meta: `https://selfie-asistente-whatsapp-production.up.railway.app/condiciones-pago`). Idioma `es`. Nombres (otros → `AVISO_FALTA_PLANTILLA`, `AVISO_ANULACION_PLANTILLA` en Railway):
`aviso_falta_cita` y `aviso_anulacion_tardia`. El cuerpo es literal el de `TEXTO_FALTA` y `TEXTO_TARDIA` en
`app/avisos_cita.py` (con `{enlace}` → `{{1}}`, *negrita* y _cursiva_ de WhatsApp). `AVISOS_CITA_ACTIVO=no` apaga los avisos.
