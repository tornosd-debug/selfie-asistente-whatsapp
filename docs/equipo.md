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
3. Cada llamada terminada aparece en la bandeja (canal Teléfono) y en la ficha. Una entrante no contestada crea «Devolver llamada a …»; cuando se habla con ese número (entrante o saliente contestada), la tarea queda hecha.

## Información clínica y DNI

Solo las cuentas con «Datos de salud: Sí» (lo marca administración en «Equipo») ven el botón en la ficha. Cada consulta queda registrada (tabla `accesos_datos`: quién, qué ficha y cuándo).

## Consentimientos y contraindicaciones

**Montarlo (administración, pestaña Equipo):**
1. "Nuevo consentimiento": nombre, el texto que usáis en papel y los servicios que lo piden.
   Si se cambia el texto, se crea una versión nueva y las clientas tienen que volver a firmar.
2. "Contraindicaciones por servicio": para cada servicio, las casillas de salud con las que
   no se puede hacer (embarazo, isotretinoína, marcapasos…). Las listas las valida el centro.

**Día a día:**
- En la agenda, ✍ = cita con un consentimiento sin firmar; ⚠ en rojo = la clienta tiene marcada
  una casilla que choca con el servicio. El detalle sale en la ficha y al pasar el ratón.
- En la ficha, cada consentimiento pendiente tiene tres botones: **Mandar por WhatsApp** (solo si la
  clienta escribió en las últimas 24 h, como cualquier mensaje libre), **Copiar enlace** y
  **Firmar aquí (tablet)**. El enlace es de un solo uso y caduca a los 14 días.
- La clienta lee el texto, marca sus casillas de salud, escribe su nombre y firma con el dedo.
  Se guarda la firma, la fecha, la IP, el navegador y una huella SHA-256; el PDF sale en la ficha.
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
