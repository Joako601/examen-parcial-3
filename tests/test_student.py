"""Pruebas del estudiante: cada una verifica una condición no cubierta."""

from fastapi.testclient import TestClient

from app.store import store

from .conftest import graphql
from .test_visible import CREATE, SERIES, transaction_input


def test_single_day_period_ignores_later_and_inactive_transactions(
    client: TestClient,
) -> None:
    """Un período de un día arrastra lo anterior y excluye lo posterior."""
    payload = graphql(
        client,
        "admin-empresa-a",
        SERIES,
        {
            "accountId": "account-a-bank",
            "fromDate": "2026-11-03",
            "toDate": "2026-11-03",
        },
    )

    # El 3 de noviembre solo existe el movimiento inactivo de 9999.00 y el
    # ingreso del día 4 queda fuera del período.
    assert payload["data"]["accountFinancialSeries"] == {
        "openingBalance": "1400.00",
        "closingBalance": "1400.00",
        "points": [
            {
                "date": "2026-11-03",
                "totalIncome": "0.00",
                "totalExpense": "0.00",
                "net": "0.00",
                "balance": "1400.00",
            }
        ],
    }


def test_foreign_company_cannot_write_and_store_stays_unchanged(
    client: TestClient,
) -> None:
    """La mutación entre empresas se rechaza sin insertar ninguna fila."""
    rows_before = list(store.transactions)
    data = {**transaction_input(), "accountId": "account-b-private"}

    payload = graphql(client, "admin-empresa-a", CREATE, {"input": data})

    assert payload["data"] is None
    assert payload["errors"][0]["message"] == "Cuenta no disponible"
    assert store.transactions == rows_before


def test_equivalent_amount_text_is_a_retry_but_new_key_is_a_new_row(
    client: TestClient,
) -> None:
    """El importe se compara como Decimal y otra llave crea otro movimiento."""
    rows_before = len(store.transactions)

    def send(key: str, amount: str) -> str:
        variables = {"input": transaction_input(key=key, amount=amount)}
        payload = graphql(client, "admin-empresa-a", CREATE, variables)
        return payload["data"]["createTransaction"]["id"]

    first = send("student-key-1", "25.00")
    retry = send("student-key-1", "25")
    other = send("student-key-2", "25.00")

    assert retry == first
    assert other != first
    assert len(store.transactions) == rows_before + 2
