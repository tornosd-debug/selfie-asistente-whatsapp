# BeautIA: app del equipo (fase 2)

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
