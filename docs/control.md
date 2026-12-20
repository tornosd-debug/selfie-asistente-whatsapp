# Control (Configuración › Control)

Pantalla de contabilidad sencilla, solo para la propietaria (la gestoría, perfil «fiscal», puede leer `GET /api/v1/control`).
Es control interno para decidir; no genera libros ni modelos fiscales.

- **Entra**: ventas de Caja sin IVA (sin las «No es ticket» de OlivIA).
- **Sale**, por categoría (las de «Gastos del negocio»): facturas confirmadas del mes; si una categoría no tiene facturas ese mes, la cifra mensual puesta a mano; más producto y comisiones como % si se han configurado y los pagos en efectivo (extracciones de caja que no son una factura + pagos desde sobres de la caja 2; los adelantos no son gasto).
- **IVA a pagar (aprox.)**: IVA de los tickets − IVA de las facturas confirmadas.
- **Para ordenar**: facturas en borrador, cargos del banco sin factura, categorías solo estimadas, adelantos sin descontar, facturas sin CIF.
- Periodo: mes, trimestre natural o año; gráfica de los 12 meses que acaban en el periodo.
- Debajo está «Lo que te queda» (día/semana/mes), que antes estaba en Caja.

## Pestañas de Control
- **Resumen**: lo anterior. **Gastos**: todas las facturas del periodo (Buzón y escáner) con categoría, IVA y pago (banco, efectivo o sin pago localizado); al pulsar una se abre en el escáner. **Banco**: subir el extracto y conciliarlo con las facturas (antes solo en Catálogo › Facturas). **Proveedores**: cada proveedor con los nombres con que sale en el banco (alias, mig. 0058).
- Alias: se aprenden al unir un cargo a mano cuando el nombre del banco no se parece al del proveedor, o se asignan desde «Cargos del banco sin proveedor» (sugiere por parecido de nombre). El emparejado automático usa el mejor parecido entre el nombre del proveedor y sus alias.
- **Pagos a proveedores en efectivo**: salen por defecto de un sobre de la caja 2 (el más antiguo con saldo); no tocan la caja del día. Si no hay sobre con saldo, salen de la caja del día como «pago a proveedor» (origen `proveedor`): no es una línea de Caja, pero el efectivo teórico del arqueo lo descuenta (una nota en el arqueo lo dice). Se ven en Control › Gastos. Mig. 0058 añade `pago_reserva_id`.
- Festivos y medias jornadas se editan en Configuración › Horarios (antes en Caja › Lo que te queda).
