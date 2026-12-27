# OlivIA: app del equipo (fase 2)

Dirección: `https://<servidor>/equipo/`. Se puede instalar en el móvil o la tablet («Añadir a pantalla de inicio»).

## Qué hace hoy

- **Bandeja**: conversaciones de todos los canales (hoy WhatsApp y las llamadas cuando llegue la centralita), la más reciente arriba, con no leídos, tareas pendientes («devolver llamada») y la ficha de la clienta al lado.
- **Contestar por WhatsApp** desde la bandeja: solo si el servidor tiene `WA_TOKEN` y `WA_PHONE_NUMBER_ID`, y solo en las 24 h desde el último mensaje de la clienta (regla de Meta). Al contestar, el asistente se pausa en ese chat, igual que cuando recepción contesta desde el móvil. Lo que se contesta desde el móvil del salón también aparece aquí.
- **Agenda** del día por profesional, leída de la copia de Koibox. Las citas se siguen creando y cambiando en Koibox.
- **Clientas**: búsqueda por nombre, móvil o email y ficha con próximas y últimas citas, notas, llamadas y pendientes. La información clínica y el DNI no se muestran (van cifrados; se verán con permiso más adelante).
- **Equipo** (solo administración): crear cuentas, cambiar claves y dar de baja.

## Primer acceso

1. En Railway debe estar `NUCLEO_API_TOKEN` (una clave larga; vale `${{secret(48)}}`).
2. En la app: «Primera vez: entrar con la clave de administración» y pegar ese valor (copiado directamente de Railway).
3. En «Equipo», crear primero tu cuenta con rol Administración y después la de cada empleada, con «Su agenda» si tiene columna en la agenda.
4. Salir y entrar con tu usuario. La clave de administración solo hace falta para emergencias.

## Seguridad

- Claves guardadas con scrypt. Cinco intentos fallidos bloquean ese usuario 15 minutos.
- El acceso dura 30 días por dispositivo. Cambiar la clave o dar de baja a alguien cierra sus accesos al momento.
- Si se cambia `NUCLEO_API_TOKEN`, todo el equipo tiene que volver a entrar.

## Llamadas (centralita Zadarma)

1. En Zadarma: Ajustes > Integraciones y API > Claves de la API. Copia la clave secreta (Secret) a Railway como `ZADARMA_API_SECRET`.
2. En Zadarma: Ajustes > Integraciones y API > Notificaciones, en «Sobre llamadas de la centralita» pon `https://<servidor>/api/v1/zadarma/aviso` y marca los avisos de fin de llamada entrante (NOTIFY_END) y saliente (NOTIFY_OUT_END).
3. Resumen de las llamadas: pon también `ZADARMA_API_KEY` (la clave pública de la misma pantalla) en Railway y, en Zadarma, en cada extensión: Grabación > «Para reconocimiento manual». Cada pasada (15 min) OlivIA pide la transcripción de las llamadas atendidas con grabación (más de 12 s), Claude escribe el resumen y sale en el Chat, en la conversación de WhatsApp de esa clienta y en la del teléfono. El filtro «Llamadas» del Chat lista los números que han llamado. La transcripción completa se guarda en la llamada (`llamadas.transcripcion`).
4. Cada llamada terminada aparece en la bandeja (canal Teléfono) y en la ficha. Una entrante no contestada crea «Devolver llamada a …»; cuando se habla con ese número (entrante o saliente contestada), la tarea queda hecha.

## Información clínica y DNI

Solo las cuentas con «Datos de salud: Sí» (lo marca administración en «Equipo») ven el botón en la ficha. Cada consulta queda registrada (tabla `accesos_datos`: quién, qué ficha y cuándo).

## Consentimientos

**Montarlo (administración, pestaña Equipo):** "Nuevo consentimiento": nombre, el texto que usáis
en papel y los servicios que lo piden. Si se cambia el texto, se crea una versión nueva y las
clientas tienen que volver a firmar. Las contraindicaciones van dentro del propio consentimiento
(el apartado aparte se quitó el 17-dic-2026 a petición del centro).

**Día a día:**
- En la agenda, ✍ = cita con un consentimiento sin firmar. El detalle sale en la ficha y al pasar el ratón.
- En la ficha, cada consentimiento pendiente tiene tres botones: **Mandar por WhatsApp** (solo si la
  clienta escribió en las últimas 24 h, como cualquier mensaje libre), **Copiar enlace** y
  **Firmar aquí (tablet)**. El enlace es de un solo uso y caduca a los 14 días.
- La clienta lee el texto, marca sus casillas de salud, escribe su nombre y firma con el dedo.
  Se guarda la firma, la fecha, la IP, el navegador y una huella SHA-256; el PDF sale en la ficha.
- Las casillas de salud solo aparecen en la ficha si una próxima cita lleva un servicio cuyo consentimiento
  las pide. Si no, no se ven (ni se descifran).
- Las casillas de salud van cifradas con `NUCLEO_CLAVE_CIFRADO`. Solo las ven y cambian las cuentas
  con permiso de datos de salud, y queda registrado. Las demás solo ven el aviso de la cita.
- Todo es una comparación fija: los datos de salud **nunca** van a la IA.

**Limitación:** mientras se cobre en Koibox, el bloqueo es solo un aviso: Koibox no sabe si
el consentimiento está firmado. El bloqueo real llega con la caja propia (fase 4).

Variable opcional: `URL_PUBLICA` (p. ej. `https://selfie-asistente-whatsapp-production.up.railway.app`)
para que los enlaces salgan siempre con esa dirección.

## OlivIA en cada chat

- Al contestar desde la bandeja (o desde el WhatsApp Business del móvil), OlivIA deja de contestar
  en ese chat durante 12 horas. Las demás conversaciones siguen igual.
- Debajo del nombre de cada chat de WhatsApp se ve si OlivIA está contestando o en pausa, y hasta cuándo.
- **Pausar OlivIA**: os quedáis el chat 12 horas sin tener que escribir antes.
- **Devolver a OlivIA**: vuelve a contestar en ese chat desde el siguiente mensaje de la clienta.

## Importar todas las clientas de Koibox

La copia automática solo trae las clientas con citas entre hace 30 días y dentro de 4 meses
(la API de Koibox prohíbe descargar todas las fichas de golpe). Para tenerlas todas:

1. En Koibox, exporta el listado de clientes (Excel .xlsx o CSV).
2. En OlivIA, pestaña **Equipo** → "Importar clientas de Koibox" → elige el archivo → Importar.

- Las columnas se reconocen por su nombre (Nombre, Apellidos, Móvil, Email, DNI, Fecha de nacimiento…).
- Cruza por código de Koibox, si no por móvil y si no por email: repetirlo no duplica.
- Una ficha ya leída de la API de Koibox no se pisa: solo se rellenan sus huecos.
- El DNI se guarda cifrado. La respuesta da solo cifras; el archivo no se guarda en el servidor.
- Un .xls antiguo hay que guardarlo antes como .xlsx o CSV.

## Importar el historial de citas

En Koibox: **Agenda → Exportar** (con el rango de fechas). En OlivIA: Equipo → "Importar historial de citas".

- Columnas de Koibox: Código, Cliente, Teléfono, Empleado, Fecha, Hora, Título, Estado, Observaciones, Servicios (uno por línea).
- Solo entran las citas de hace más de 31 días: las recientes y futuras ya las copia la API.
- Clienta por teléfono, si no por nombre completo, y si no se crea. Antiguas empleadas se crean como inactivas.
- Servicios que ya no están en el catálogo quedan en el título de la cita.
- No trae precios: los importes vendrán de Caja → Buscar venta → Exportar ventas.
- No duplica (clienta + fecha + hora + profesional). Con muchos años, mejor de año en año.

## Importar ventas

En Koibox: **Caja → Buscar venta → Exportar ventas** (con fechas). En OlivIA: Equipo → "Importar ventas de Koibox".

- Se lee la hoja «General»: por ticket, una fila por concepto (Empleado = quien lo hizo) y una fila
  «Total Ticket» (Empleado = quien cobró, forma de pago). Así se separan venta y producción.
- Los tickets «R-…» son devoluciones (importes negativos). Las filas sueltas de pagos mixtos y la
  fila final «Totales» se ignoran (el importe importado cuadra con ese total).
- Clienta por email; si no, por nombre completo. Si no se reconoce, se guarda el nombre del ticket.
- No duplica tickets. Las últimas ventas salen en la ficha.

## Cabinas y equipos (recursos)

Como en Koibox: cada servicio lleva la cabina o el equipo que necesita y cada cita ocupa los suyos.
«Capacidad» = cuántas citas admite a la vez.

- Se copian solos de Koibox (recursos, los de cada servicio y los de cada cita). Mientras sigamos con
  Koibox, esos se cambian allí. En «Equipo → Cabinas y equipos» se pueden crear otros propios y
  decir qué servicios los usan.
- La importación del historial de citas lee también la columna «Recursos» de la exportación de la
  Agenda. Los que no existían se crean desactivados y la copia de Koibox los adopta por nombre.
- En la agenda, «Por cabina y equipo» pone una columna por recurso. ⛔ = a esa hora hay más citas
  en la cabina o equipo de las que admite (se mira todo el día, aunque la vista esté filtrada).

## ¿De quién es cada chat? (número compartido)

Cada conversación de WhatsApp (y cada llamada) se une sola a la ficha que tiene ese móvil. Si el número
está en varias fichas (madre e hija, pareja…), no se adivina:

- OlivIA le pregunta quién es, diciendo solo esos nombres, antes de mirar o reservar citas, y guarda la
  respuesta. El chat queda unido a esa ficha también en la bandeja.
- En la bandeja sale «Este número está en N fichas. ¿Quién es?» para elegirla a mano. Si el número no
  está en ninguna ficha (escribe desde otro móvil), se puede buscar su ficha y unirla.
- Lo elegido a mano no lo cambian los mensajes siguientes. «Quitar» vuelve al enlace automático.

## Marcas de la bandeja

- Asterisco **azul**: el chat está unido a la ficha de una clienta del centro. **Rojo**: no lo está
  (número sin ficha, o número compartido sin saber aún quién es).
- Chat **parpadeando**: OlivIA lo ha pasado al equipo y ninguna compañera lo ha abierto. Al abrirlo deja de
  parpadear; si en 30 minutos nadie contesta, vuelve a parpadear. Contestar (desde la bandeja o el móvil)
  o cerrar el chat lo apaga del todo.

## Botones de OlivIA en WhatsApp

Si la clienta pide cita sin decir qué, OlivIA le ofrece repetir los servicios de su última visita
(botones «Sí, lo mismo / Otros servicios»). Con un número compartido, antes pregunta quién es.

Para dar horas, OlivIA primero pregunta con botones «Mañana / Mediodía / Tarde» (mañana: antes de las
13:00; mediodía: 13:00-16:00; tarde: desde las 16:00) y después manda las horas libres de esa franja
(hasta 8, «10:30 Marga») en una lista que la clienta toca. Antes pregunta todos los servicios, porque la
duración total decide las horas, y ofrece solo las horas que dejan la cita pegada a otra cita, a un
descanso o al principio o final del turno de la profesional, para no dejar huecos. Una hora suelta solo
si no hay ninguna pegada o si la clienta insiste en una hora concreta que está libre.
Además descarta las horas en que la cabina o el equipo que usa el servicio ya está lleno (según su
capacidad y las citas copiadas de Koibox). Recursos que solo cambian en el número («Cabina 1», «Cabina 2»)
cuentan como alternativas: basta una libre. Uno distinto («Láser diodo») hace falta además. WhatsApp admite 3 botones como mucho: con más
opciones sale el botón «Ver opciones» que despliega la lista. En la bandeja se ven como
«[Opciones: …]» debajo del mensaje.
