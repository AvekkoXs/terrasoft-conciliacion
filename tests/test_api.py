import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.db import Base, Persona, Transaccion, engine, get_db
from app.main import app

VENDEDOR, COMPRADOR = "900000001", "900000002"
COMPRA = {"terreno_id": 990001, "comprador_cedula": COMPRADOR, "tarjeta": "1" * 16,
          "cvv": "123", "fecha": "2026-08-20"}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("ADMIN_USER", "admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "test")
    Base.metadata.create_all(engine)
    # todo ocurre dentro de una transacción que se revierte: no ensucia la base
    with engine.connect() as conn:
        transaccion = conn.begin()
        with Session(conn, join_transaction_mode="create_savepoint") as db:
            app.dependency_overrides[get_db] = lambda: db
            cliente = TestClient(app)
            cliente.auth = ("admin", "test")
            cliente.db = db  # permite simular errores directamente en la base
            yield cliente
        transaccion.rollback()
    app.dependency_overrides.clear()


def preparar(client):
    for cedula, saldo in ((VENDEDOR, 0), (COMPRADOR, 500_000_000)):
        r = client.post("/personas", json={"cedula": cedula, "nombre": "Prueba", "saldo": saldo})
        assert r.status_code == 201
    r = client.post("/terrenos", json={"id": 990001, "ubicacion": "Manga", "estrato": 4,
                                       "metros": 76, "propietario_cedula": VENDEDOR})
    assert r.json()["precio"] == 323_000_000


def saldos(client):
    return {p["cedula"]: p["saldo"] for p in client.get("/personas").json()}


def test_compra_transfiere_saldo(client):
    preparar(client)
    assert client.post("/compras", json=COMPRA).status_code == 201
    assert saldos(client)[VENDEDOR] == 323_000_000
    assert saldos(client)[COMPRADOR] == 177_000_000


def test_saldo_insuficiente_no_mueve_dinero(client):
    preparar(client)
    r = client.post("/compras", json={**COMPRA, "oferta": 600_000_000})
    assert r.status_code == 400
    assert saldos(client)[COMPRADOR] == 500_000_000


def test_cedula_invalida(client):
    r = client.post("/personas", json={"cedula": "12", "nombre": "X", "saldo": 0})
    assert r.status_code == 422


def test_requiere_credenciales():
    assert TestClient(app).get("/personas").status_code == 401


def test_saldo_inicial_no_cambia_con_las_compras(client):
    preparar(client)
    assert client.post("/compras", json=COMPRA).status_code == 201
    iniciales = {p["cedula"]: p["saldo_inicial"] for p in client.get("/personas").json()}
    assert iniciales[VENDEDOR] == 0
    assert iniciales[COMPRADOR] == 500_000_000


def conciliar(client, **params):
    r = client.get("/reportes/conciliacion", params=params)
    assert r.status_code == 200
    return r.json(), {d["cedula"]: d for d in r.json()["detalle"]}


def test_conciliacion_cuadra_despues_de_una_compra(client):
    preparar(client)
    client.post("/compras", json=COMPRA)
    _, filas = conciliar(client)
    assert filas[VENDEDOR]["ventas"] == 323_000_000
    assert filas[COMPRADOR]["compras"] == 323_000_000
    assert filas[COMPRADOR]["saldo_esperado"] == 177_000_000
    assert filas[VENDEDOR]["estado"] == filas[COMPRADOR]["estado"] == "conciliado"


def test_conciliacion_detecta_saldo_alterado(client):
    preparar(client)
    client.post("/compras", json=COMPRA)
    antes, _ = conciliar(client)
    client.db.get(Persona, COMPRADOR).saldo += 1_000_000
    client.db.commit()
    despues, filas = conciliar(client, solo_diferencias=True)
    assert filas[COMPRADOR]["diferencia"] == 1_000_000
    assert filas[COMPRADOR]["estado"] == "diferencia"
    assert VENDEDOR not in filas
    assert despues["resumen"]["con_diferencias"] == antes["resumen"]["con_diferencias"] + 1


def test_conciliacion_detecta_transaccion_borrada(client):
    preparar(client)
    tx = client.post("/compras", json=COMPRA).json()
    client.db.delete(client.db.get(Transaccion, tx["id"]))
    client.db.commit()
    datos, filas = conciliar(client, solo_diferencias=True)
    assert filas[VENDEDOR]["diferencia"] == 323_000_000
    assert filas[COMPRADOR]["diferencia"] == -323_000_000
    assert datos["resumen"]["diferencia_total"] >= 646_000_000  # no se anulan entre sí


def test_reporte_ventas_separa_anios_y_cubre_todos_los_meses(client):
    preparar(client)
    # el mismo terreno cambia de dueño tres veces; 1901-1902 no choca con datos reales
    for comprador, fecha, oferta in ((COMPRADOR, "1901-12-15", 100), (VENDEDOR, "1902-01-10", 50),
                                     (COMPRADOR, "1902-03-10", 80)):
        r = client.post("/compras", json={**COMPRA, "comprador_cedula": comprador,
                                          "fecha": fecha, "oferta": oferta})
        assert r.status_code == 201
    reporte = client.get("/reportes/ventas", params={"anio": 1902}).json()
    meses = {m["mes"]: m for m in reporte["meses"]}
    assert len(meses) == 12
    assert reporte["total"] == 130  # diciembre de 1901 no se suma
    assert meses["enero"]["crecimiento_pct"] == -50.0  # pero sí es la base de enero
    assert meses["febrero"]["crecimiento_pct"] == -100.0
    assert meses["marzo"]["crecimiento_pct"] is None  # febrero fue 0: no hay base
    assert meses["marzo"]["cantidad"] == 1
