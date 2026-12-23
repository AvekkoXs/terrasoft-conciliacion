import os
import secrets
from contextlib import asynccontextmanager
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import extract, func, select
from sqlalchemy.orm import Session

from app.db import Base, Persona, Terreno, Transaccion, engine, get_db

PRECIO_M2 = {1: 1_000_000, 2: 1_800_000, 3: 3_250_000, 4: 4_250_000, 5: 5_000_000, 6: 7_000_000}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]

Texto = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Cedula = Annotated[str, StringConstraints(pattern=r"^[0-9]{6,12}$")]
DB = Annotated[Session, Depends(get_db)]


class PersonaIn(BaseModel):
    cedula: Cedula
    nombre: Texto
    saldo: int = Field(ge=0, le=10**15)


class TerrenoIn(BaseModel):
    id: int = Field(gt=0, le=2_000_000_000)
    ubicacion: Texto
    estrato: int = Field(ge=1, le=6)
    metros: float = Field(gt=0, le=1_000_000)
    propietario_cedula: Cedula


class CompraIn(BaseModel):
    terreno_id: int
    comprador_cedula: Cedula
    tarjeta: str = Field(pattern=r"^[0-9]{16,20}$")  # solo se valida, no se guarda
    cvv: str = Field(pattern=r"^[0-9]{3}$")
    fecha: date
    oferta: int | None = Field(None, gt=0)
    retirar_de_venta: bool = False


def exigir(condicion, mensaje, codigo=400):
    if not condicion:
        raise HTTPException(codigo, mensaje)


def fila(obj):
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def admin(cred: Annotated[HTTPBasicCredentials, Depends(HTTPBasic())]):
    usuario = os.getenv("ADMIN_USER", "admin")
    clave = os.getenv("ADMIN_PASSWORD", "")
    ok_usuario = secrets.compare_digest(cred.username.encode(), usuario.encode())
    ok_clave = secrets.compare_digest(cred.password.encode(), clave.encode())
    if not (clave and ok_usuario and ok_clave):
        raise HTTPException(401, "Credenciales inválidas", {"WWW-Authenticate": "Basic"})


api = APIRouter(dependencies=[Depends(admin)])


@api.post("/personas", status_code=201)
def crear_persona(datos: PersonaIn, db: DB):
    exigir(not db.get(Persona, datos.cedula), "Ya existe una persona con esa cédula.", 409)
    persona = Persona(**datos.model_dump(), saldo_inicial=datos.saldo)
    db.add(persona)
    db.commit()
    return fila(persona)


@api.get("/personas")
def listar_personas(db: DB):
    return [fila(p) for p in db.scalars(select(Persona).order_by(Persona.nombre))]


@api.post("/terrenos", status_code=201)
def crear_terreno(datos: TerrenoIn, db: DB):
    exigir(not db.get(Terreno, datos.id), "Ya existe un terreno con ese ID.", 409)
    exigir(db.get(Persona, datos.propietario_cedula), "El propietario no existe.", 404)
    terreno = Terreno(**datos.model_dump(), precio=round(PRECIO_M2[datos.estrato] * datos.metros))
    db.add(terreno)
    db.commit()
    return fila(terreno)


@api.get("/terrenos")
def listar_terrenos(db: DB):
    return [fila(t) for t in db.scalars(select(Terreno).order_by(Terreno.id))]


@api.patch("/terrenos/{terreno_id}/venta")
def alternar_venta(terreno_id: int, db: DB):
    terreno = db.get(Terreno, terreno_id, with_for_update=True)
    exigir(terreno, "El terreno no existe.", 404)
    terreno.en_venta = not terreno.en_venta
    db.commit()
    return fila(terreno)


@api.post("/compras", status_code=201)
def comprar(datos: CompraIn, db: DB):
    # FOR UPDATE evita que dos compras simultáneas vendan el mismo predio o gasten dos veces
    terreno = db.get(Terreno, datos.terreno_id, with_for_update=True)
    exigir(terreno, "El terreno no existe.", 404)
    exigir(terreno.en_venta, "El terreno no está en venta.")
    cc_comprador, cc_vendedor = datos.comprador_cedula, terreno.propietario_cedula
    exigir(cc_comprador != cc_vendedor, "El comprador ya es el propietario de este terreno.")
    personas = {cc: db.get(Persona, cc, with_for_update=True) for cc in sorted([cc_comprador, cc_vendedor])}
    comprador, vendedor = personas[cc_comprador], personas[cc_vendedor]
    exigir(comprador, "El comprador no existe.", 404)
    precio = datos.oferta or terreno.precio
    exigir(comprador.saldo >= precio, "Saldo insuficiente.")

    comprador.saldo -= precio
    vendedor.saldo += precio
    terreno.propietario_cedula = cc_comprador
    terreno.en_venta = not datos.retirar_de_venta
    tx = Transaccion(fecha=datos.fecha, comprador_cedula=cc_comprador, vendedor_cedula=cc_vendedor,
                     terreno_id=terreno.id, monto=precio)
    db.add(tx)
    db.commit()
    return fila(tx)


@api.get("/transacciones")
def historial(db: DB):
    return [fila(t) for t in db.scalars(select(Transaccion).order_by(Transaccion.id))]


@api.get("/reportes/ventas")
def reporte_ventas(db: DB, anio: Annotated[int | None, Query(ge=1900, le=2100)] = None):
    """Ventas de los 12 meses de un año (por defecto, el actual) y su % de crecimiento."""
    anio = anio or date.today().year
    # se incluye diciembre del año anterior para calcular el crecimiento de enero
    desde, hasta = date(anio - 1, 12, 1), date(anio, 12, 31)
    anio_tx, mes_tx = extract("year", Transaccion.fecha), extract("month", Transaccion.fecha)
    consulta = (select(anio_tx, mes_tx, func.count(), func.sum(Transaccion.monto))
                .where(Transaccion.fecha.between(desde, hasta)).group_by(anio_tx, mes_tx))
    ventas = {(int(a), int(m)): (n, int(total)) for a, m, n, total in db.execute(consulta)}

    filas, antes = [], ventas.get((anio - 1, 12), (0, 0))[1]
    for numero, mes in enumerate(MESES, start=1):
        cantidad, total = ventas.get((anio, numero), (0, 0))
        crecimiento = round((total - antes) / antes * 100, 2) if antes else None
        filas.append({"mes": mes, "cantidad": cantidad, "total": total, "crecimiento_pct": crecimiento})
        antes = total
    return {"anio": anio, "total": sum(f["total"] for f in filas), "meses": filas}


@api.get("/reportes/conciliacion")
def conciliacion(db: DB, solo_diferencias: bool = False):
    """Compara el saldo guardado de cada persona con el que se deduce de sus transacciones."""
    def suma(columna):
        return (select(func.coalesce(func.sum(Transaccion.monto), 0))
                .where(columna == Persona.cedula).scalar_subquery())

    # Una sola consulta: saldos y transacciones salen de la misma foto de la base. Con dos
    # consultas, una compra confirmada entre ambas aparecería como una diferencia falsa.
    consulta = select(Persona, suma(Transaccion.vendedor_cedula),
                      suma(Transaccion.comprador_cedula)).order_by(Persona.cedula)
    detalle = []
    for persona, ventas, compras in db.execute(consulta):
        ventas, compras = int(ventas), int(compras)  # PostgreSQL suma BIGINT como NUMERIC
        esperado = persona.saldo_inicial + ventas - compras
        diferencia = persona.saldo - esperado
        detalle.append({
            "cedula": persona.cedula, "nombre": persona.nombre,
            "saldo_inicial": persona.saldo_inicial, "ventas": ventas, "compras": compras,
            "saldo_esperado": esperado, "saldo_registrado": persona.saldo,
            "diferencia": diferencia, "estado": "diferencia" if diferencia else "conciliado",
        })
    diferencias = [d for d in detalle if d["diferencia"]]
    return {
        "resumen": {
            "personas": len(detalle),
            "conciliadas": len(detalle) - len(diferencias),
            "con_diferencias": len(diferencias),
            # en valor absoluto: un faltante y un sobrante iguales no se anulan
            "diferencia_total": sum(abs(d["diferencia"]) for d in diferencias),
        },
        "detalle": diferencias if solo_diferencias else detalle,
    }


@asynccontextmanager
async def lifespan(_):
    Base.metadata.create_all(engine)
    yield


app = FastAPI(title="TERRASOFT API", lifespan=lifespan)
app.include_router(api)


@app.get("/health")
def health():
    return {"status": "ok"}
