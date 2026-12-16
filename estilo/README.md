# Estilo del salón

`estilo.md` (en esta carpeta) es la guía con la que el asistente imita cómo habla el
equipo: rasgos medidos y ejemplos reales de conversaciones, sin nombres, teléfonos
ni correos de clientas. Si no existe, el asistente usa el tono genérico.

Generarla o actualizarla:

```
# Desde chats exportados del WhatsApp Business (Exportar chat > Sin archivos)
python -m app.estilo chats/*.txt chats/*.zip --salida estilo/estilo.md

# Desde las respuestas que el equipo da en el móvil, que el servidor va guardando
python -m app.estilo --bd data/conversaciones.sqlite3 --salida estilo/estilo.md
```

Se puede (y conviene) revisar y retocar `estilo.md` a mano antes de subirlo:
quitar ejemplos poco profesionales o con datos personales que se hayan escapado.
Los chats originales no se suben nunca al repositorio.
