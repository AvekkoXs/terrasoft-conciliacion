# Terrasoft Conciliación

API REST de compraventa de terrenos que **concilia los saldos de cada persona contra sus transacciones** y marca las diferencias. Parte de [terrasoft-api](https://github.com/AvekkoXs/terrasoft-api).

**In English:** a FastAPI + PostgreSQL service that reconciles account balances against the transaction ledger, flags discrepancies, and reports monthly sales by year.

## El problema

La API original guardaba el saldo actual, pero no el inicial. Si un saldo se alteraba o se perdía una transacción, no había forma de detectarlo.

## La solución

```text
saldo esperado = saldo inicial + ventas − compras
diferencia     = saldo registrado − saldo esperado
```

| Cambio | Detalle |
| --- | --- |
| Saldo inicial | Se registra al crear la persona y las compras no lo modifican. |
| `GET /reportes/conciliacion` | Compara el saldo registrado con el esperado. `?solo_diferencias=true` muestra solo los errores. |
| `GET /reportes/ventas?anio=2026` | Los 12 meses de un año. Antes cubría de agosto a noviembre y mezclaba años. |

Ejemplo, después de alterar un saldo a mano (`?solo_diferencias=true`):

```json
{
  "resumen": {"personas": 3, "conciliadas": 2, "con_diferencias": 1, "diferencia_total": 5000000},
  "detalle": [{
    "cedula": "100000001", "nombre": "Ana (demo)", "saldo_inicial": 900000000,
    "ventas": 0, "compras": 683000000, "saldo_esperado": 217000000,
    "saldo_registrado": 222000000, "diferencia": 5000000, "estado": "diferencia"
  }]
}
```

## Decisiones técnicas

- **Una sola consulta SQL.** Saldos y transacciones se leen de la misma foto de la base. Con dos consultas, una compra confirmada entre ambas aparecería como una diferencia falsa.
- **Diferencia total en valor absoluto.** Un faltante y un sobrante del mismo valor no se anulan.
- **Dinero en enteros (`BIGINT`).** Evita errores de redondeo.
- **Solo informa.** El reporte no corrige saldos: una diferencia debe revisarla una persona.

## Ejecutarlo

Necesitas Docker con Docker Compose y Python 3.12 o superior.

```bash
git clone https://github.com/AvekkoXs/terrasoft-conciliacion.git
cd terrasoft-conciliacion
cp .env.example .env            # cambia ADMIN_PASSWORD
docker compose up -d --build --wait
```

Documentación interactiva: <http://localhost:8000/docs>

## Demo

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
set -a; source .env; set +a

python scripts/demo.py          # carga datos ficticios: todo cuadra

# simula un error: alguien cambia un saldo sin registrar una transacción
docker compose exec db psql -U terrasoft -c \
  "UPDATE personas SET saldo = saldo + 5000000 WHERE cedula = '100000001'"

python scripts/demo.py          # Ana aparece con una diferencia de 5.000.000
```

Para empezar de cero: `docker compose down -v` (borra los datos locales).

## Pruebas

Con la base en ejecución y el entorno virtual activo:

```bash
pytest
```

Son 9 pruebas de integración contra PostgreSQL. Incluyen una compra que cuadra, un saldo alterado y una transacción borrada. GitHub Actions las ejecuta en cada pull request.

## Límites

- Es un proyecto de portafolio con datos ficticios, no un sistema contable.
- Concilia contra las transacciones internas, no contra un extracto bancario.
- No detecta un error si el saldo y la transacción se alteran de forma que coincidan.
- No migra bases de `terrasoft-api`: comienza con una base nueva.

## Uso de IA

Las funciones que este repositorio agrega a `terrasoft-api` se desarrollaron con ayuda de Claude, incluidos el código, las pruebas y esta documentación.
