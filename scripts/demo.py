"""Carga datos ficticios por la API y muestra la conciliación. Uso: python scripts/demo.py"""
import os

import httpx

URL = os.getenv("API_URL", "http://127.0.0.1:8000")
AUTH = (os.getenv("ADMIN_USER", "admin"), os.environ["ADMIN_PASSWORD"])

PERSONAS = [("100000001", "Ana (demo)", 900_000_000), ("100000002", "Bruno (demo)", 600_000_000),
            ("100000003", "Carla (demo)", 0)]
TERRENOS = [(101, "Manga", 4, 76, "100000003"), (102, "Turbaco", 2, 200, "100000002")]
COMPRAS = [(101, "100000001", "2026-10-05"), (102, "100000001", "2026-11-12")]


def main():
    with httpx.Client(base_url=URL, auth=AUTH) as api:
        cedulas = {p["cedula"] for p in api.get("/personas").raise_for_status().json()}
        if PERSONAS[0][0] in cedulas:
            print("Los datos de demo ya estaban cargados.\n")
        else:
            for cedula, nombre, saldo in PERSONAS:
                api.post("/personas", json={"cedula": cedula, "nombre": nombre,
                                            "saldo": saldo}).raise_for_status()
            for id_, ubicacion, estrato, metros, dueno in TERRENOS:
                api.post("/terrenos", json={"id": id_, "ubicacion": ubicacion, "estrato": estrato,
                                            "metros": metros, "propietario_cedula": dueno}).raise_for_status()
            for terreno, comprador, fecha in COMPRAS:
                api.post("/compras", json={"terreno_id": terreno, "comprador_cedula": comprador,
                                           "tarjeta": "1" * 16, "cvv": "123", "fecha": fecha}).raise_for_status()

        datos = api.get("/reportes/conciliacion").raise_for_status().json()

    print(f"{'Nombre':<16}{'Esperado':>16}{'Registrado':>16}{'Diferencia':>16}  Estado")
    for d in datos["detalle"]:
        print(f"{d['nombre']:<16}{d['saldo_esperado']:>16,}{d['saldo_registrado']:>16,}"
              f"{d['diferencia']:>16,}  {d['estado']}")
    print("\nResumen:", datos["resumen"])


if __name__ == "__main__":
    main()
