"""Convierte los archivos de Flowww en el paquete (JSON comprimido) que se sube a OlivIA.

Uso:
  python scripts/flowww_empaquetar.py SALIDA.json.gz --tickets "info de flowww.xlsm" \
      --clientas "NUEVO LISTADOS DE CLIENTES 2022.xls" --facturaciones "FACTURACIONES ANUALES.xls"

Requiere pandas, openpyxl y xlrd (para los .xls). Solo lee: nunca modifica los originales.
En la hoja de tickets y la de pagos la última fila es un total: se descarta.
"""
from __future__ import annotations

import argparse
import gzip
import json
import re

import pandas as pd

MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
         "noviembre", "diciembre"]


def _n(v):
    return None if pd.isna(v) else v


def _txt(v) -> str:
    return "" if pd.isna(v) else str(v).strip()


def _movil(v) -> str:
    if pd.isna(v):
        return ""
    s = str(v)
    s = s[:-2] if s.endswith(".0") else s
    return re.sub(r"\D", "", s)


def _f(v):
    return None if pd.isna(v) else pd.Timestamp(v).date().isoformat()


def _anio(r):
    """El nº de ticket se repite cada año: el año forma parte de su identidad."""
    v = r["Año ticket"] if not pd.isna(r["Año ticket"]) else r["Año factura"]
    return None if pd.isna(v) else int(v)


def _h(v):
    return None if pd.isna(v) else str(v)[:8]


def tickets(ruta: str) -> tuple[list[dict], list[dict], dict]:
    t = pd.read_excel(ruta, sheet_name=0)
    p = pd.read_excel(ruta, sheet_name=1)
    # La última fila de cada hoja es un total: fuera. Las rectificativas (serie SR) no tienen nº de ticket y
    # se identifican por su nº de factura.
    t = t.assign(_id=t["Nº Ticket completo"].fillna(t["Nº Factura completo"]))
    p = p.assign(_id=p["Nº Ticket completo"].fillna(p["Nº Factura completo"]))
    t, p = t[t["_id"].notna()], p[p["_id"].notna()]
    lineas = [dict(ticket=str(r["_id"]), anio=_anio(r), fecha=_f(r["Fecha"]), hora=_h(r["Hora"]),
                   cliente=None if pd.isna(r["ID Cliente"]) else int(r["ID Cliente"]), familia=_txt(r["Familia"]),
                   producto=_txt(r["Producto"]), tipo=_txt(r["Tipo3"]), unidades=_n(r["Unidades"]),
                   total=float(r["Total"]), base=_n(r["Base Imponible"]), iva=_n(r["IVA"]),
                   vendedor=_txt(r["Vendedor"]), profesional=_txt(r["Profesional"]),
                   sesion=None if pd.isna(r["Sesión"]) else int(r["Sesión"]), rect=_txt(r["Tipo2"]) == "SR")
              for _, r in t.iterrows()]
    pagos = [dict(ticket=str(r["_id"]), anio=_anio(r), fecha=_f(r["Fecha"]),
                  cliente=None if pd.isna(r["ID Cliente"]) else int(r["ID Cliente"]),
                  forma=_txt(r["Forma de pago"]), total=float(r["Total"])) for _, r in p.iterrows()]
    base = t.dropna(subset=["ID Cliente"]).drop_duplicates("ID Cliente")
    de_tickets = {int(r["ID Cliente"]): dict(id=int(r["ID Cliente"]), nombre=_txt(r["Nombre"]),
                                             apellido1=_txt(r["Primer apellido"]), apellido2=_txt(r["Segundo apellido"]),
                                             email=_txt(r["E-mail"]).lower(), en_listado=False)
                  for _, r in base.iterrows()}
    return lineas, pagos, de_tickets


def listado(ruta: str) -> dict[int, dict]:
    c = pd.read_excel(ruta)
    c.columns = [str(x).strip() for x in c.columns]
    salida = {}
    for _, r in c.iterrows():
        if pd.isna(r["Código de cliente"]):
            continue
        i = int(r["Código de cliente"])
        salida[i] = dict(id=i, nombre=_txt(r["Nombre"]), apellido1=_txt(r["Primer apellido"]),
                         apellido2=_txt(r["Segundo apellido"]), email=_txt(r["Email"]).lower(),
                         movil=_movil(r["Teléfono móvil"]), nacimiento=_f(r["Fecha de nacimiento"]),
                         alta=_f(r["Fecha de alta"]), total=_n(r["Facturación Total"]), notas=_txt(r["Notas"]),
                         en_listado=True)
    return salida


def facturaciones(ruta: str) -> tuple[list[dict], list[dict]]:
    x = pd.read_excel(ruta, sheet_name=None, header=None)
    hojas = list(x.values())
    serie = []
    for _, fila in hojas[0].iloc[1:].iterrows():
        etiqueta = str(fila[0]).strip()
        m = re.match(r"(\d{4})(.*)", etiqueta)
        if not m:
            continue
        fiscal = "fiscal" in m.group(2).lower()
        for mes in range(12):
            v = pd.to_numeric(fila[mes + 1], errors="coerce")  # «covip» (abril 2020) queda vacío
            serie.append(dict(anio=int(m.group(1)), mes=mes + 1, importe=None if pd.isna(v) else float(v),
                              fiscal=fiscal, nota="" if not pd.isna(v) else f"sin importe en el original: {fila[mes + 1]}"))
    familias = []
    if len(hojas) > 1:
        h = hojas[1]
        nombres = [str(v).strip() for v in h.iloc[0, 1:]]
        for _, fila in h.iloc[1:].iterrows():
            if pd.isna(fila[0]):
                continue
            for nombre, v in zip(nombres, fila.iloc[1:]):
                familias.append(dict(anio=int(fila[0]), familia=nombre, importe=None if pd.isna(v) else float(v)))
    return serie, familias


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("salida")
    ap.add_argument("--tickets", required=True)
    ap.add_argument("--clientas")
    ap.add_argument("--facturaciones")
    a = ap.parse_args()
    lineas, pagos, clientas = tickets(a.tickets)
    if a.clientas:
        for i, c in listado(a.clientas).items():
            clientas[i] = {**clientas.get(i, {}), **c}
    serie, familias = facturaciones(a.facturaciones) if a.facturaciones else ([], [])
    paquete = dict(formato="flowww-1", clientas=list(clientas.values()), lineas=lineas, pagos=pagos, serie=serie,
                   familias=familias)
    with gzip.open(a.salida, "wt", encoding="utf-8", compresslevel=6) as f:
        json.dump(paquete, f, ensure_ascii=False, separators=(",", ":"), default=str)
    print({k: len(v) for k, v in paquete.items() if isinstance(v, list)})


if __name__ == "__main__":
    main()
