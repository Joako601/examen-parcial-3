from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .auth import require_permission
from .errors import ValidationError
from .models import (
    Account,
    FinancialPoint,
    FinancialSeries,
    Session,
    Transaction,
    TransactionType,
)
from .store import Store


def get_account_for_session(
    store: Store,
    session: Session,
    account_id: str,
) -> Account:
    require_permission(session, "accounts.read")
    account = store.get_account(account_id)

    # Aislamiento: inexistente, inactiva o de otra empresa producen el mismo
    # error, para que el cliente no pueda averiguar cuál de los tres casos es.
    # La empresa sale siempre de la sesión, nunca de la petición.
    if (
        account is None
        or not account.is_active
        or account.company_id != session.company_id
    ):
        raise ValidationError("Cuenta no disponible")
    return account


def build_financial_series(
    store: Store,
    session: Session,
    account_id: str,
    from_date: date,
    to_date: date,
) -> FinancialSeries:
    require_permission(session, "transactions.read")
    if from_date > to_date:
        raise ValidationError("El período no es válido")

    account = get_account_for_session(store, session, account_id)
    transactions = store.list_transactions(account.id)

    # Una sola pasada: los movimientos inactivos se descartan, los anteriores
    # a from_date ajustan el saldo inicial, los del período (ambos extremos
    # incluidos) se agrupan por día y los posteriores a to_date se ignoran.
    opening_balance = account.opening_balance
    by_day: dict[date, dict[str, Decimal]] = defaultdict(
        lambda: {"income": Decimal("0.00"), "expense": Decimal("0.00")}
    )

    for transaction in transactions:
        if not transaction.is_active or transaction.transaction_date > to_date:
            continue

        is_income = transaction.transaction_type == "INCOME"
        if transaction.transaction_date < from_date:
            opening_balance += transaction.amount if is_income else -transaction.amount
        else:
            bucket = by_day[transaction.transaction_date]
            bucket["income" if is_income else "expense"] += transaction.amount

    balance = opening_balance
    points: list[FinancialPoint] = []
    # Se recorre el calendario y no las llaves de by_day, así un día sin
    # movimientos aparece en ceros y conserva el saldo del día anterior.
    for offset in range((to_date - from_date).days + 1):
        current_date = from_date + timedelta(days=offset)
        income = by_day[current_date]["income"]
        expense = by_day[current_date]["expense"]
        net = income - expense
        balance += net
        points.append(
            FinancialPoint(
                date=current_date,
                total_income=income,
                total_expense=expense,
                net=net,
                balance=balance,
            )
        )

    return FinancialSeries(
        account=account,
        from_date=from_date,
        to_date=to_date,
        opening_balance=opening_balance,
        closing_balance=balance,
        points=tuple(points),
    )


def create_transaction(
    store: Store,
    session: Session,
    *,
    account_id: str,
    transaction_date: date,
    transaction_type: str,
    amount_text: str,
    idempotency_key: str,
) -> Transaction:
    require_permission(session, "transactions.write")
    account = get_account_for_session(store, session, account_id)

    normalized_type = transaction_type.upper()
    if normalized_type not in {"INCOME", "EXPENSE"}:
        raise ValidationError("Tipo de movimiento inválido")

    try:
        amount = Decimal(amount_text)
    except InvalidOperation as error:
        raise ValidationError("Importe inválido") from error

    # NaN e Infinity son Decimal válidos, pero no son importes.
    if not amount.is_finite():
        raise ValidationError("Importe inválido")
    if amount <= 0 or amount.as_tuple().exponent < -2:
        raise ValidationError("El importe debe ser positivo y tener máximo dos decimales")
    if not idempotency_key.strip():
        raise ValidationError("La llave de idempotencia es obligatoria")

    return store.create_transaction(
        account_id=account.id,
        transaction_date=transaction_date,
        transaction_type=normalized_type,  # type: ignore[arg-type]
        amount=amount,
        idempotency_key=idempotency_key.strip(),
    )
