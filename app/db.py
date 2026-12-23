import os
from datetime import date

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

URL = os.getenv("DATABASE_URL", "postgresql+psycopg://terrasoft:terrasoft@localhost:5432/terrasoft")
engine = create_engine(URL, pool_pre_ping=True)


class Base(DeclarativeBase):
    pass


class Persona(Base):
    __tablename__ = "personas"
    cedula: Mapped[str] = mapped_column(String(12), primary_key=True)
    nombre: Mapped[str]
    # se fija al crear la persona y no se vuelve a tocar: es el punto de partida de la conciliación
    saldo_inicial: Mapped[int] = mapped_column(BigInteger, CheckConstraint("saldo_inicial >= 0"))
    saldo: Mapped[int] = mapped_column(BigInteger, CheckConstraint("saldo >= 0"))


class Terreno(Base):
    __tablename__ = "terrenos"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=False)
    ubicacion: Mapped[str]
    estrato: Mapped[int] = mapped_column(CheckConstraint("estrato BETWEEN 1 AND 6"))
    metros: Mapped[float]
    precio: Mapped[int] = mapped_column(BigInteger)
    propietario_cedula: Mapped[str] = mapped_column(ForeignKey("personas.cedula"))
    en_venta: Mapped[bool] = mapped_column(default=True)


class Transaccion(Base):
    __tablename__ = "transacciones"
    id: Mapped[int] = mapped_column(primary_key=True)
    fecha: Mapped[date]
    comprador_cedula: Mapped[str] = mapped_column(ForeignKey("personas.cedula"))
    vendedor_cedula: Mapped[str] = mapped_column(ForeignKey("personas.cedula"))
    terreno_id: Mapped[int] = mapped_column(ForeignKey("terrenos.id"))
    monto: Mapped[int] = mapped_column(BigInteger)


def get_db():
    with Session(engine) as db:
        yield db
