# Plantilla de WhatsApp: confirmar ficha abierta por teléfono

Hay que crearla en Meta (categoría **Utilidad**, idioma es) con el nombre que se ponga en `FICHA_PLANTILLA`
(sugerido: `confirmar_ficha`). Dos variables en el cuerpo:

    Hola {{1}}, tras tu llamada te hemos abierto ficha en Selfie Beauty. Tus datos: {{2}}.
    Si todo está bien, contesta SÍ. Si hay algo que corregir, escríbenos el dato correcto.

`{{2}}` va en una sola línea: `Nombre: Ana Pérez · Móvil: 611000000 · Correo: … · Nacimiento: 03/05/1990`.
Sin plantilla se manda como texto normal, que solo llega si la clienta escribió hace menos de 24 h.
`FICHA_CONFIRMAR_ACTIVO=no` apaga el envío.
