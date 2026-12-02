from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.database import SessionLocal
from app.auth_dependency import get_current_user


router = APIRouter(prefix="/debts", tags=["Debt Management"])


@router.on_event("startup")
def create_debt_tables():
    db = SessionLocal()
    try:
        db.execute(text("""
            CREATE TABLE IF NOT EXISTS debts (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                direction VARCHAR(20) NOT NULL,
                counterparty VARCHAR(150) NOT NULL,
                description VARCHAR(255),
                principal_amount NUMERIC(14,2) NOT NULL,
                outstanding_balance NUMERIC(14,2) NOT NULL,
                interest_rate NUMERIC(7,4),
                start_date DATE NOT NULL,
                due_date DATE,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS debt_repayments (
                id BIGSERIAL PRIMARY KEY,
                debt_id BIGINT NOT NULL REFERENCES debts(id) ON DELETE CASCADE,
                user_id BIGINT NOT NULL,
                amount NUMERIC(14,2) NOT NULL,
                principal_amount NUMERIC(14,2) NOT NULL,
                interest_amount NUMERIC(14,2) NOT NULL DEFAULT 0,
                repayment_date DATE NOT NULL,
                payment_method VARCHAR(50),
                transaction_code VARCHAR(100),
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        db.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_debts_user
            ON debts(user_id)
        """))

        db.execute(text("""
            CREATE INDEX IF NOT EXISTS idx_debt_repayments_user
            ON debt_repayments(user_id, debt_id)
        """))

        db.execute(text("""
            CREATE UNIQUE INDEX IF NOT EXISTS idx_debt_repayment_code
            ON debt_repayments(user_id, transaction_code)
            WHERE transaction_code IS NOT NULL
        """))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


class DebtCreate(BaseModel):
    direction: Literal["owed_by_me", "owed_to_me"]
    counterparty: str = Field(min_length=1, max_length=150)
    description: Optional[str] = None
    principal_amount: Decimal = Field(gt=0)
    interest_rate: Optional[Decimal] = Field(default=None, ge=0, le=100)
    start_date: date = Field(default_factory=date.today)
    due_date: Optional[date] = None
    notes: Optional[str] = None


class DebtUpdate(BaseModel):
    counterparty: Optional[str] = Field(default=None, min_length=1, max_length=150)
    description: Optional[str] = None
    interest_rate: Optional[Decimal] = Field(default=None, ge=0, le=100)
    due_date: Optional[date] = None
    notes: Optional[str] = None


class RepaymentCreate(BaseModel):
    amount: Decimal = Field(gt=0)
    interest_amount: Decimal = Field(default=Decimal("0"), ge=0)
    repayment_date: date = Field(default_factory=date.today)
    payment_method: Optional[str] = None
    transaction_code: Optional[str] = Field(default=None, max_length=100)
    notes: Optional[str] = None


@router.get("")
def list_debts(current_user=Depends(get_current_user)):
    db = SessionLocal()
    try:
        rows = db.execute(text("""
            SELECT d.*,
                CASE
                    WHEN d.outstanding_balance <= 0 THEN 'settled'
                    WHEN d.due_date < CURRENT_DATE THEN 'overdue'
                    ELSE 'active'
                END AS status
            FROM debts d
            WHERE d.user_id = :user_id
            ORDER BY
                CASE WHEN d.outstanding_balance > 0 THEN 0 ELSE 1 END,
                d.due_date ASC NULLS LAST,
                d.created_at DESC
        """), {"user_id": current_user["id"]}).mappings().all()

        return [dict(row) for row in rows]
    finally:
        db.close()


@router.get("/summary")
def debt_summary(current_user=Depends(get_current_user)):
    db = SessionLocal()
    try:
        row = db.execute(text("""
            SELECT
                COALESCE(SUM(
                    CASE WHEN direction = 'owed_by_me'
                    THEN outstanding_balance ELSE 0 END
                ), 0) AS total_owed,
                COALESCE(SUM(
                    CASE WHEN direction = 'owed_to_me'
                    THEN outstanding_balance ELSE 0 END
                ), 0) AS total_receivable,
                COUNT(*) FILTER (
                    WHERE direction = 'owed_by_me'
                    AND outstanding_balance > 0
                ) AS debts_count,
                COUNT(*) FILTER (
                    WHERE direction = 'owed_to_me'
                    AND outstanding_balance > 0
                ) AS receivables_count,
                COUNT(*) FILTER (
                    WHERE due_date < CURRENT_DATE
                    AND outstanding_balance > 0
                ) AS overdue_count,
                COALESCE(SUM(
                    CASE
                        WHEN direction = 'owed_by_me'
                        AND due_date < CURRENT_DATE
                        AND outstanding_balance > 0
                        THEN outstanding_balance ELSE 0
                    END
                ), 0) AS overdue_liability_amount,
                COALESCE(SUM(
                    CASE
                        WHEN direction = 'owed_by_me'
                        AND due_date >= CURRENT_DATE
                        AND due_date <= CURRENT_DATE + 30
                        AND outstanding_balance > 0
                        THEN outstanding_balance ELSE 0
                    END
                ), 0) AS due_30_days_amount,
                COUNT(*) FILTER (
                    WHERE direction = 'owed_by_me'
                    AND due_date >= CURRENT_DATE
                    AND due_date <= CURRENT_DATE + 30
                    AND outstanding_balance > 0
                ) AS due_30_days_count
            FROM debts
            WHERE user_id = :user_id
        """), {"user_id": current_user["id"]}).mappings().one()

        result = dict(row)
        result["net_position"] = (
            float(result["total_receivable"])
            - float(result["total_owed"])
        )

        for key in (
            "total_owed",
            "total_receivable",
            "overdue_liability_amount",
            "due_30_days_amount",
        ):
            result[key] = float(result[key])

        return result
    finally:
        db.close()


@router.post("")
def create_debt(
    payload: DebtCreate,
    current_user=Depends(get_current_user)
):
    if payload.due_date and payload.due_date < payload.start_date:
        raise HTTPException(400, "Due date cannot be before the start date.")

    db = SessionLocal()

    try:
        user_id = current_user["id"]

        row = db.execute(text("""
            INSERT INTO debts (
                user_id, direction, counterparty, description,
                principal_amount, outstanding_balance, interest_rate,
                start_date, due_date, notes
            )
            VALUES (
                :user_id, :direction, :counterparty, :description,
                :principal, :principal, :interest_rate,
                :start_date, :due_date, :notes
            )
            RETURNING id
        """), {
            "user_id": user_id,
            "direction": payload.direction,
            "counterparty": payload.counterparty.strip(),
            "description": payload.description,
            "principal": payload.principal_amount,
            "interest_rate": payload.interest_rate,
            "start_date": payload.start_date,
            "due_date": payload.due_date,
            "notes": payload.notes,
        }).scalar_one()

        # Borrowing brings cash in; lending sends cash out.
        movement_type = (
            "cash_inflow"
            if payload.direction == "owed_by_me"
            else "cash_outflow"
        )

        db.execute(text("""
            INSERT INTO debt_cash_movements (
                user_id, debt_id, movement_type,
                principal_amount, interest_amount, total_amount,
                movement_date, payment_method
            )
            VALUES (
                :user_id, :debt_id, :movement_type,
                :principal, 0, :total,
                :movement_date, 'Initial balance'
            )
        """), {
            "user_id": user_id,
            "debt_id": row,
            "movement_type": movement_type,
            "principal": payload.principal_amount,
            "total": payload.principal_amount,
            "movement_date": payload.start_date,
        })

        db.commit()

        return {
            "message": "Debt recorded successfully.",
            "id": row,
            "cash_movement": movement_type,
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
@router.put("/{debt_id}")
def update_debt(
    debt_id: int,
    payload: DebtUpdate,
    current_user=Depends(get_current_user)
):
    updates = payload.model_dump(exclude_unset=True)

    if not updates:
        raise HTTPException(400, "No changes provided.")

    db = SessionLocal()
    try:
        result = db.execute(text("""
            UPDATE debts
            SET
                counterparty = COALESCE(:counterparty, counterparty),
                description = COALESCE(:description, description),
                interest_rate = CASE
                    WHEN :interest_set THEN :interest_rate
                    ELSE interest_rate
                END,
                due_date = CASE
                    WHEN :due_set THEN :due_date
                    ELSE due_date
                END,
                notes = COALESCE(:notes, notes)
            WHERE id = :debt_id AND user_id = :user_id
        """), {
            "debt_id": debt_id,
            "user_id": current_user["id"],
            "counterparty": updates.get("counterparty"),
            "description": updates.get("description"),
            "interest_set": "interest_rate" in updates,
            "interest_rate": updates.get("interest_rate"),
            "due_set": "due_date" in updates,
            "due_date": updates.get("due_date"),
            "notes": updates.get("notes"),
        })

        if result.rowcount == 0:
            raise HTTPException(404, "Debt record not found.")

        db.commit()
        return {"message": "Debt updated successfully."}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.delete("/{debt_id}")
def delete_debt(
    debt_id: int,
    current_user=Depends(get_current_user)
):
    db = SessionLocal()
    try:
        history = db.execute(text("""
            SELECT COUNT(*) FROM debt_repayments
            WHERE debt_id = :debt_id AND user_id = :user_id
        """), {
            "debt_id": debt_id,
            "user_id": current_user["id"],
        }).scalar()

        if history:
            raise HTTPException(
                400,
                "This debt has repayment history and cannot be deleted."
            )

        result = db.execute(text("""
            DELETE FROM debts
            WHERE id = :debt_id AND user_id = :user_id
        """), {
            "debt_id": debt_id,
            "user_id": current_user["id"],
        })

        if result.rowcount == 0:
            raise HTTPException(404, "Debt record not found.")

        db.commit()
        return {"message": "Debt deleted successfully."}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/{debt_id}/repayments")
def add_repayment(
    debt_id: int,
    payload: RepaymentCreate,
    current_user=Depends(get_current_user)
):
    if payload.amount <= 0:
        raise HTTPException(400, "Repayment amount must be greater than zero.")

    if payload.interest_amount < 0 or payload.interest_amount > payload.amount:
        raise HTTPException(400, "Invalid interest amount.")

    principal_paid = payload.amount - payload.interest_amount
    user_id = current_user["id"]
    transaction_code = (
        payload.transaction_code.strip().upper()
        if payload.transaction_code else None
    )

    db = SessionLocal()

    try:
        debt = db.execute(text("""
            SELECT * FROM debts
            WHERE id = :debt_id AND user_id = :user_id
            FOR UPDATE
        """), {
            "debt_id": debt_id,
            "user_id": user_id,
        }).mappings().first()

        if not debt:
            raise HTTPException(404, "Debt record not found.")

        if payload.amount > debt["outstanding_balance"] + payload.interest_amount:
            raise HTTPException(
                400,
                "Repayment exceeds the outstanding principal and interest."
            )

        if principal_paid > debt["outstanding_balance"]:
            raise HTTPException(
                400,
                "Principal repayment exceeds the outstanding balance."
            )

        # Determine the expected direction of the existing M-PESA record.
        expected_type = (
            "expense" if debt["direction"] == "owed_by_me" else "income"
        )

        # Check whether this M-PESA code has already been used.
        imported_record = None

        if transaction_code:
            imported_record = db.execute(text("""
                SELECT
                    id,
                    amount,
                    transaction_date AS movement_date,
                    'expense' AS record_type
                FROM transactions
                WHERE user_id = :user_id
                  AND transaction_code = :code

                UNION ALL

                SELECT
                    id,
                    amount,
                    income_date AS movement_date,
                    'income' AS record_type
                FROM income
                WHERE user_id = :user_id
                  AND transaction_code = :code
            """), {
                "user_id": user_id,
                "code": transaction_code,
            }).mappings().first()

            if imported_record:
                if imported_record["record_type"] != expected_type:
                    raise HTTPException(
                        409,
                        "The M-PESA transaction direction does not match this debt."
                    )

                if abs(float(imported_record["amount"]) - float(payload.amount)) > 0.01:
                    raise HTTPException(
                        409,
                        "The repayment amount does not match the imported M-PESA transaction."
                    )

                if imported_record["movement_date"] != payload.repayment_date:
                    raise HTTPException(
                        409,
                        "The repayment date does not match the imported M-PESA transaction."
                    )

            duplicate = db.execute(text("""
                SELECT id FROM debt_repayments
                WHERE user_id = :user_id
                  AND transaction_code = :code
                LIMIT 1
            """), {
                "user_id": user_id,
                "code": transaction_code,
            }).first()

            if duplicate:
                raise HTTPException(
                    409,
                    "This M-PESA transaction has already been used for a debt repayment."
                )

        # Save repayment history.
        repayment = db.execute(text("""
            INSERT INTO debt_repayments (
                debt_id, user_id, amount, principal_amount,
                interest_amount, repayment_date, payment_method,
                transaction_code, notes
            )
            VALUES (
                :debt_id, :user_id, :amount, :principal,
                :interest, :repayment_date, :method,
                :transaction_code, :notes
            )
            RETURNING id
        """), {
            "debt_id": debt_id,
            "user_id": user_id,
            "amount": payload.amount,
            "principal": principal_paid,
            "interest": payload.interest_amount,
            "repayment_date": payload.repayment_date,
            "method": payload.payment_method,
            "transaction_code": transaction_code,
            "notes": payload.notes,
        }).mappings().first()

        repayment_id = repayment["id"]

        # Update outstanding principal.
        db.execute(text("""
            UPDATE debts
            SET outstanding_balance = outstanding_balance - :principal
            WHERE id = :debt_id AND user_id = :user_id
        """), {
            "principal": principal_paid,
            "debt_id": debt_id,
            "user_id": user_id,
        })

        # Record the actual cash movement separately from ordinary income/expenses.
        movement_type = (
            "cash_outflow" if debt["direction"] == "owed_by_me"
            else "cash_inflow"
        )

        db.execute(text("""
            INSERT INTO debt_cash_movements (
                user_id, debt_id, repayment_id, movement_type,
                principal_amount, interest_amount, total_amount,
                movement_date, transaction_code, payment_method
            )
            VALUES (
                :user_id, :debt_id, :repayment_id, :movement_type,
                :principal, :interest, :total,
                :movement_date, :transaction_code, :payment_method
            )
        """), {
            "user_id": user_id,
            "debt_id": debt_id,
            "repayment_id": repayment_id,
            "movement_type": movement_type,
            "principal": principal_paid,
            "interest": payload.interest_amount,
            "total": payload.amount,
            "movement_date": payload.repayment_date,
            "transaction_code": transaction_code,
            "payment_method": payload.payment_method,
        })

        # Link an existing imported M-PESA transaction without creating
        # a second ordinary income or expense record.
        if imported_record:
            if expected_type == "expense":
                db.execute(text("""
                    UPDATE transactions
                    SET is_debt_related = TRUE,
                        debt_id = :debt_id,
                        debt_repayment_id = :repayment_id
                    WHERE id = :record_id
                      AND user_id = :user_id
                """), {
                    "debt_id": debt_id,
                    "repayment_id": repayment_id,
                    "record_id": imported_record["id"],
                    "user_id": user_id,
                })
            else:
                db.execute(text("""
                    UPDATE income
                    SET is_debt_related = TRUE,
                        debt_id = :debt_id,
                        debt_repayment_id = :repayment_id
                    WHERE id = :record_id
                      AND user_id = :user_id
                """), {
                    "debt_id": debt_id,
                    "repayment_id": repayment_id,
                    "record_id": imported_record["id"],
                    "user_id": user_id,
                })

        remaining = float(debt["outstanding_balance"]) - float(principal_paid)

        db.commit()

        return {
            "message": "Repayment recorded successfully.",
            "repayment_id": repayment_id,
            "principal_paid": float(principal_paid),
            "interest_paid_or_received": float(payload.interest_amount),
            "cash_movement": movement_type,
            "mpesa_transaction_linked": bool(imported_record),
            "remaining_balance": round(remaining, 2),
        }

    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
@router.get("/{debt_id}/repayments")
def repayment_history(
    debt_id: int,
    current_user=Depends(get_current_user)
):
    db = SessionLocal()
    try:
        exists = db.execute(text("""
            SELECT id FROM debts
            WHERE id = :debt_id AND user_id = :user_id
        """), {
            "debt_id": debt_id,
            "user_id": current_user["id"],
        }).first()

        if not exists:
            raise HTTPException(404, "Debt record not found.")

        rows = db.execute(text("""
            SELECT * FROM debt_repayments
            WHERE debt_id = :debt_id AND user_id = :user_id
            ORDER BY repayment_date DESC, id DESC
        """), {
            "debt_id": debt_id,
            "user_id": current_user["id"],
        }).mappings().all()

        return [dict(row) for row in rows]
    finally:
        db.close()
