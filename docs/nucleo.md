# Núcleo del programa de gestión (fase 1)

Base de datos propia y API dentro del mismo servidor del asistente. Es la base
que compartirán la app del equipo, la web nueva y el asistente. Diseño completo:
https://claude.ai/artifact/8JHqqpM2W2VGqSEq4YAgB1

## Qué hace ya

- **Copia de Koibox, solo lectura.** Profesionales, catálogo (servicios,
  combinados, recursos), horarios, bloqueos, citas y fichas de clientas. Nunca
  escribe en Koibox. No copia el DNI ni la información clínica.
- **Bandeja.** Guarda cada mensaje de WhatsApp (de la clienta, del asistente y
  del equipo desde el móvil) en conversaciones unidas a la ficha de la clienta
  por su móvil. Las tablas de llamadas y tareas ya están; las llenará la
  centralita en la fase 2 (una llamada perdida crea la tarea "Devolver llamada").
- **Borra los mensajes de más de 90 días** cada noche, como dice el texto de privacidad.
- **API privada** en `/api/v1` (con `Authorization: Bearer <NUCLEO_API_TOKEN>`):
  `estado`, `profesionales`, `servicios`, `citas?desde=&hasta=`, `clientas?q=`,
  `clientas/{id}` (la ficha con citas, conversaciones, llamadas y tareas),
  `bandeja`, `conversaciones/{id}/mensajes`, y `sync/{catalogo|citas|todo}`
  para lanzar una copia a mano.

## Cómo se copia de Koibox

Koibox prohíbe las descargas masivas y su API no permite pedir "lo cambiado
desde ayer". Por eso:

| Cuándo | Qué | Peticiones aprox. |
|---|---|---|
| Al momento | Avisos de Koibox de cita, clienta o servicio: se relee ese elemento por su id | 1–2 |
| Cada 15 min | Citas de hoy a +14 días | ~20 |
| Cada noche (03:30) | Catálogo, horarios (6 semanas), bloqueos y citas de −30 a +120 días | ~200 |

Las fichas completas se piden de 50 en 50, solo de las clientas que aparecen en
las citas. Las clientas sin citas cercanas se cargarán con la exportación de
Koibox (pendiente). Cada copia queda apuntada en la tabla `sincronizaciones`
(se ve en `/api/v1/estado`).

## Puesta en marcha en Railway

1. En el proyecto de Railway: **New > Database > PostgreSQL**.
2. En el servicio del asistente, variable `DATABASE_URL` = `${{Postgres.DATABASE_URL}}`.
3. Variables `NUCLEO_API_TOKEN` y `KOIBOX_WEBHOOK_SECRETO`: dos claves largas
   inventadas (por ejemplo, de un generador de contraseñas). No las pegues en el chat.
4. `SYNC_KOIBOX=si`. Al desplegar, el servidor crea las tablas y hace la primera copia larga.
5. Comprobar: abrir `https://<servidor>/diagnostico/nucleo` en el navegador (solo cifras, sin datos de clientas) o `GET /api/v1/estado` con el token.
6. Avisos de Koibox (opcional, para tener los cambios al momento): en Koibox >
   Webhooks, crear tres, cada uno con su dirección:
   - Cita creada y cita actualizada → `https://<servidor>/api/v1/koibox/aviso/<KOIBOX_WEBHOOK_SECRETO>/cita`
   - Cliente creado y cliente actualizado → `.../cliente`
   - Servicio creado y servicio actualizado → `.../servicio`

Si el núcleo falla al arrancar, el asistente sigue funcionando sin él
(`NUCLEO=no` lo apaga del todo).

## Cambiar las tablas

Editar `app/nucleo/modelos.py` y crear la migración:

```
alembic revision --autogenerate -m "qué cambia"
```

El servidor aplica las migraciones al arrancar. Las pruebas usan SQLite; para
probar en Postgres: `NUCLEO_TEST_URL=postgresql+psycopg://... pytest tests/test_nucleo.py`
(borra esa base de datos).

## Revisión de notas de las fichas

Una sola vez, al arrancar con `SYNC_KOIBOX=si`, el núcleo vuelve a leer las fichas de las clientas ya copiadas y **cuenta** cuántas tienen texto en `informacion_clinica` o `notas` y cuántas contienen palabras de salud (alergia, embarazo, medicación, contraindicación, enfermedades, cirugía...). No guarda ningún texto: el resultado sale en cifras en `/diagnostico/nucleo` → `revision_notas`. Sirve para decidir si `informacion_clinica` se puede copiar o no.

## Información clínica y DNI (cifrados)

Con `NUCLEO_CLAVE_CIFRADO` puesta (en Railway, valor `${{secret(48)}}`), cada ficha se guarda con la información clínica y el DNI **cifrados**. La clave no está en la base de datos. Al arrancar, las fichas copiadas antes se vuelven a leer una vez para completar esos datos. No salen por la API general ni se mandan a la IA; la app del equipo los mostrará solo a quien tenga permiso (fase 2). Si se cambia o se pierde la clave, lo cifrado deja de poder leerse.

## Copia de seguridad diaria a Dropbox (app/nucleo/copias.py)
Apagada por defecto. Para activarla: (1) en Dropbox, conectar una carpeta de salida con contenido «copias» (API `otra-salida` con `{"contenido":"copias"}` sobre una cuenta ya conectada, y elegir su carpeta); (2) poner `COPIAS_DROPBOX=si` en Railway. Usa `NUCLEO_CLAVE_CIFRADO`: no la cambies y guárdala fuera de Railway, o las copias no se abren. Cada noche (tras las 2:00, o si pasan 25 h sin copia buena) vuelca toda la base, la cifra y la sube; conserva 7 diarias, 5 domingos y 6 días 1. El resultado sale en `/diagnostico/nucleo` → `copia_seguridad`. Restaurar: `copias.restaurar(datos, engine_nuevo, cifrador)` en una base nueva y vacía.
