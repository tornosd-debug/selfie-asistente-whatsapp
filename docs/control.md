# Control (Configuración › Control)

Pantalla de contabilidad sencilla, solo para la propietaria (la gestoría, perfil «fiscal», puede leer `GET /api/v1/control`).
Es control interno para decidir; no genera libros ni modelos fiscales.

- **Entra**: ventas de Caja sin IVA (sin las «No es ticket» de OlivIA).
- **Sale**, por categoría (las de «Gastos del negocio»): facturas confirmadas del mes; si una categoría no tiene facturas ese mes, la cifra mensual puesta a mano; más producto y comisiones como % si se han configurado y los pagos en efectivo (extracciones de caja que no son una factura + pagos desde sobres de la caja 2; los adelantos no son gasto).
- **IVA a pagar (aprox.)**: IVA de los tickets − IVA de las facturas confirmadas.
- **Para ordenar**: facturas en borrador, cargos del banco sin factura, categorías solo estimadas, adelantos sin descontar, facturas sin CIF.
- Periodo: mes, trimestre natural o año; gráfica de los 12 meses que acaban en el periodo.
- Debajo está «Lo que te queda» (día/semana/mes), que antes estaba en Caja.
