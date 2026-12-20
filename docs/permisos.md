# Perfiles de usuario y permisos

La tabla manda en `app/nucleo/permisos.py`. El servidor la aplica en cada endpoint (`permiso("area")` o `solo_admin`);
la app solo oculta lo que el servidor rechazaría (`/api/v1/yo` devuelve `permisos`). Cambiar de perfil: Configuración > Equipo.

| Área | Propietaria | Encargada | Recepción | Empleada |
|---|:-:|:-:|:-:|:-:|
| Agenda, clientas, fichas básicas, su perfil, bonos y catálogo en lectura | ✔ | ✔ | ✔ | ✔ |
| Chat de WhatsApp/Instagram (`bandeja`) | ✔ | ✔ | ✔ | — |
| Cobrar, tickets, enlaces de pago (`cobrar`) | ✔ | ✔ | ✔ | — |
| Caja: movimientos y cierre (`caja`) | ✔ | ✔ | ✔ | — |
| Marketing: reseñas, cumpleaños, tarjetas, Instagram (`marketing`) | ✔ | ✔ | ✔ | — |
| Devolver tickets / anular ventas (`devolver`) | ✔ | ✔ | — | — |
| Ajustes y reglas de marketing (`marketing_gestion`) | ✔ | ✔ | — | — |
| Editar servicios, productos, stock (`catalogo_editar`) | ✔ | ✔ | — | — |
| Editar horarios y ausencias (`horarios_editar`) | ✔ | ✔ | — | — |
| Unir duplicados (`duplicados`), exportar clientas (`clientas_exportar`) | ✔ | ✔ | — | — |
| Estadísticas, beneficio, gastos, consultas IA (`cifras`) | ✔ | ✔ | — | — |
| Facturas de proveedor y buzón (`documentos`) | ✔ | ✔ | — | — |
| Cuentas, banco, importaciones, Flowww, Personal ajeno, ajustes fiscales y de tickets, consentimientos, cabinas, borrar chats | ✔ | — | — | — |

- **Información clínica y DNI**: no dependen del perfil, sino de la casilla «Puede ver información clínica» de cada cuenta (cada consulta queda registrada).
- **Mi perfil**: cada trabajadora con agenda asignada ve su propio perfil y sus documentos; solo la propietaria ve los de las demás.
- El token `NUCLEO_API_TOKEN` entra como propietaria.
- Un rol desconocido no tiene ningún área. Una cuenta nueva sin elegir perfil es «Empleada».
- La migración 0050 pasó las cuentas «empleada» que ya existían a «recepción» para no quitarles de golpe el chat ni el cobro.

## Perfiles externos o de una sola tarea
- **Fiscal (gestoría)**: solo lectura de buzón y facturas de proveedor (con descarga de sus archivos), banco, tickets (y su exportación), caja y ventas, estadísticas y beneficio, y exportaciones de caja. Sin chat, agenda, clientas, datos clínicos ni escritura.
- **Marketing**: solo la pestaña Marketing (reseñas, cumpleaños, tarjeta regalo, Instagram, ajustes y reglas) y las listas de cumpleaños y clientas perdidas. Sin cifras económicas, agenda, chat ni datos clínicos.
- Estos dos perfiles tienen además una lista blanca de rutas (`RUTAS_RESTRINGIDAS`): cualquier ruta nueva queda cerrada para ellos hasta añadirla ahí.
- Las áreas de solo lectura (`documentos_ver`, `banco_ver`, `tickets_ver`, `caja_ver`) las heredan quienes ya tenían el área de escribir; `cifras_editar` (gastos y calendario) es de propietaria y encargada.
