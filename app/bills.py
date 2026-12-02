import asyncio
import logging
from datetime import date, datetime, timedelta
from calendar import monthrange
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.database import SessionLocal
from app.auth_dependency import get_current_user
from app.email_service import send_bill_reminder_email


router = APIRouter(prefix="/bills", tags=["Recurring Bills"])

logger = logging.getLogger(__name__)

NAIROBI = ZoneInfo("Africa/Nairobi")

_reminder_task = None


class BillCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    amount: float = Field(gt=0)
    category_id: int
    frequency: str
    next_due_date: date
    notes: str | None = None
    email_reminders_enabled: bool = True
    phone_reminders_enabled: bool = True


class BillPayment(BaseModel):
    payment_date: date = Field(default_factory=date.today)


class BillReminderPreferences(BaseModel):
    email_reminders_enabled: bool
    phone_reminders_enabled: bool


VALID_FREQUENCIES = {
    "weekly",
    "monthly",
    "quarterly",
    "annually",
}


def advance_due_date(due_date, frequency):

    if frequency == "weekly":
        return due_date + timedelta(days=7)

    months = {
        "monthly": 1,
        "quarterly": 3,
        "annually": 12,
    }[frequency]

    month_index = due_date.month - 1 + months
    year = due_date.year + month_index // 12
    month = month_index % 12 + 1
    day = min(due_date.day, monthrange(year, month)[1])

    return date(year, month, day)


# ============================================================
# DATABASE INITIALIZATION
# ============================================================

@router.on_event("startup")
def create_bills_tables():

    global _reminder_task

    db = SessionLocal()

    try:

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS recurring_bills (
                id BIGSERIAL PRIMARY KEY,
                user_id BIGINT NOT NULL,
                name VARCHAR(150) NOT NULL,
                amount NUMERIC(14, 2) NOT NULL CHECK (amount > 0),
                category_id INTEGER NOT NULL,
                frequency VARCHAR(20) NOT NULL,
                next_due_date DATE NOT NULL,
                notes TEXT,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                email_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                phone_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """))

        db.execute(text("""
            ALTER TABLE recurring_bills
            ADD COLUMN IF NOT EXISTS
            email_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE
        """))

        db.execute(text("""
            ALTER TABLE recurring_bills
            ADD COLUMN IF NOT EXISTS
            phone_reminders_enabled BOOLEAN NOT NULL DEFAULT TRUE
        """))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS recurring_bill_payments (
                id BIGSERIAL PRIMARY KEY,
                bill_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                due_date DATE NOT NULL,
                payment_date DATE NOT NULL,
                transaction_id BIGINT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (bill_id, due_date)
            )
        """))

        db.execute(text("""
            CREATE TABLE IF NOT EXISTS bill_reminder_logs (
                id BIGSERIAL PRIMARY KEY,
                bill_id BIGINT NOT NULL,
                user_id BIGINT NOT NULL,
                due_date DATE NOT NULL,
                reminder_type VARCHAR(30) NOT NULL,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE (bill_id, due_date, reminder_type)
            )
        """))

        db.execute(text("""
            CREATE INDEX IF NOT EXISTS
            idx_recurring_bills_active_due
            ON recurring_bills (is_active, next_due_date)
        """))

        db.execute(text("""
            CREATE INDEX IF NOT EXISTS
            idx_bill_payments_user_date
            ON recurring_bill_payments (user_id, payment_date DESC)
        """))

        db.commit()

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()

    if _reminder_task is None or _reminder_task.done():
        _reminder_task = asyncio.create_task(
            bill_reminder_loop()
        )


@router.on_event("shutdown")
async def stop_bill_reminder_loop():

    global _reminder_task

    if _reminder_task and not _reminder_task.done():

        _reminder_task.cancel()

        try:
            await _reminder_task
        except asyncio.CancelledError:
            pass

    _reminder_task = None


# ============================================================
# EMAIL REMINDER ENGINE
# ============================================================

def send_due_bill_reminders():

    today = datetime.now(NAIROBI).date()

    db = SessionLocal()

    sent = 0
    failed = 0

    try:

        result = db.execute(text("""
            SELECT
                b.id,
                b.user_id,
                b.name,
                b.amount,
                b.next_due_date,
                b.email_reminders_enabled,
                u.email,
                u.email_verified
            FROM recurring_bills b
            JOIN users u ON u.id = b.user_id
            WHERE b.is_active = TRUE
              AND b.email_reminders_enabled = TRUE
              AND u.email IS NOT NULL
              AND u.email_verified = TRUE
              AND (
                    b.next_due_date = :three_days
                    OR b.next_due_date = :today
                    OR b.next_due_date < :today
              )
            ORDER BY b.next_due_date
        """), {
            "today": today,
            "three_days": today + timedelta(days=3),
        })

        bills = [dict(row._mapping) for row in result]

        for bill in bills:

            due_date = bill["next_due_date"]

            if due_date == today + timedelta(days=3):
                reminder_type = "three_day"
                days_remaining = 3

            elif due_date == today:
                reminder_type = "due_today"
                days_remaining = 0

            else:
                reminder_type = "overdue"
                days_remaining = (today - due_date).days

            already_sent = db.execute(text("""
                SELECT id
                FROM bill_reminder_logs
                WHERE bill_id = :bill_id
                  AND due_date = :due_date
                  AND reminder_type = :reminder_type
            """), {
                "bill_id": bill["id"],
                "due_date": due_date,
                "reminder_type": reminder_type,
            }).first()

            if already_sent:
                continue

            try:

                send_bill_reminder_email(
                    recipient_email=bill["email"],
                    bill_name=bill["name"],
                    amount=float(bill["amount"]),
                    due_date=due_date,
                    reminder_type=reminder_type,
                    days_remaining=days_remaining,
                )

                db.execute(text("""
                    INSERT INTO bill_reminder_logs (
                        bill_id,
                        user_id,
                        due_date,
                        reminder_type
                    )
                    VALUES (
                        :bill_id,
                        :user_id,
                        :due_date,
                        :reminder_type
                    )
                    ON CONFLICT (
                        bill_id,
                        due_date,
                        reminder_type
                    ) DO NOTHING
                """), {
                    "bill_id": bill["id"],
                    "user_id": bill["user_id"],
                    "due_date": due_date,
                    "reminder_type": reminder_type,
                })

                db.commit()
                sent += 1

            except Exception:

                db.rollback()
                failed += 1

                logger.exception(
                    "Failed to send reminder for bill %s",
                    bill["id"],
                )

        logger.info(
            "Bill reminders completed. Sent=%s Failed=%s",
            sent,
            failed,
        )

    except Exception:

        db.rollback()

        logger.exception(
            "Bill reminder processing failed."
        )

    finally:
        db.close()

    return {
        "sent": sent,
        "failed": failed,
    }


async def bill_reminder_loop():

    while True:

        try:

            await asyncio.to_thread(
                send_due_bill_reminders
            )

        except asyncio.CancelledError:
            raise

        except Exception:

            logger.exception(
                "Unexpected bill reminder scheduler error."
            )

        await asyncio.sleep(3600)


# ============================================================
# GET BILLS
# ============================================================

@router.get("")
def get_bills(current_user=Depends(get_current_user)):

    db = SessionLocal()

    try:

        result = db.execute(text("""
            SELECT b.*,
                   CASE
                       WHEN b.next_due_date < CURRENT_DATE
                           THEN 'overdue'
                       WHEN b.next_due_date <= CURRENT_DATE + 7
                           THEN 'upcoming'
                       ELSE 'scheduled'
                   END AS status
            FROM recurring_bills b
            WHERE b.user_id = :user_id
            ORDER BY b.is_active DESC, b.next_due_date ASC
        """), {
            "user_id": current_user["id"],
        })

        return [
            dict(row._mapping)
            for row in result
        ]

    finally:
        db.close()


# ============================================================
# CREATE BILL
# ============================================================

@router.post("")
def create_bill(
    bill: BillCreate,
    current_user=Depends(get_current_user),
):

    if bill.frequency not in VALID_FREQUENCIES:
        raise HTTPException(400, "Invalid billing frequency.")

    if not bill.name.strip():
        raise HTTPException(400, "Bill name cannot be empty.")

    db = SessionLocal()

    try:

        category = db.execute(text("""
            SELECT id FROM categories
            WHERE id = :category_id
              AND type = 'expense'
        """), {
            "category_id": bill.category_id,
        }).first()

        if not category:
            raise HTTPException(400, "Invalid expense category.")

        result = db.execute(text("""
            INSERT INTO recurring_bills (
                user_id,
                name,
                amount,
                category_id,
                frequency,
                next_due_date,
                notes,
                email_reminders_enabled,
                phone_reminders_enabled
            )
            VALUES (
                :user_id,
                :name,
                :amount,
                :category_id,
                :frequency,
                :next_due_date,
                :notes,
                :email_enabled,
                :phone_enabled
            )
            RETURNING *
        """), {
            "user_id": current_user["id"],
            "name": bill.name.strip(),
            "amount": bill.amount,
            "category_id": bill.category_id,
            "frequency": bill.frequency,
            "next_due_date": bill.next_due_date,
            "notes": bill.notes,
            "email_enabled": bill.email_reminders_enabled,
            "phone_enabled": bill.phone_reminders_enabled,
        })

        created = dict(result.first()._mapping)

        db.commit()

        return created

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ============================================================
# UPDATE BILL
# ============================================================

@router.put("/{bill_id}")
def update_bill(
    bill_id: int,
    bill: BillCreate,
    current_user=Depends(get_current_user),
):

    if bill.frequency not in VALID_FREQUENCIES:
        raise HTTPException(400, "Invalid billing frequency.")

    if not bill.name.strip():
        raise HTTPException(400, "Bill name cannot be empty.")

    db = SessionLocal()

    try:

        category = db.execute(text("""
            SELECT id FROM categories
            WHERE id = :category_id
              AND type = 'expense'
        """), {
            "category_id": bill.category_id,
        }).first()

        if not category:
            raise HTTPException(400, "Invalid expense category.")

        result = db.execute(text("""
            UPDATE recurring_bills
            SET
                name = :name,
                amount = :amount,
                category_id = :category_id,
                frequency = :frequency,
                next_due_date = :next_due_date,
                notes = :notes,
                email_reminders_enabled = :email_enabled,
                phone_reminders_enabled = :phone_enabled,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :bill_id
              AND user_id = :user_id
              AND is_active = TRUE
            RETURNING *
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
            "name": bill.name.strip(),
            "amount": bill.amount,
            "category_id": bill.category_id,
            "frequency": bill.frequency,
            "next_due_date": bill.next_due_date,
            "notes": bill.notes,
            "email_enabled": bill.email_reminders_enabled,
            "phone_enabled": bill.phone_reminders_enabled,
        })

        row = result.first()

        if not row:
            raise HTTPException(404, "Active bill not found.")

        updated = dict(row._mapping)

        db.commit()

        return updated

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ============================================================
# REMINDER PREFERENCES
# ============================================================

@router.patch("/{bill_id}/reminders")
def update_bill_reminders(
    bill_id: int,
    preferences: BillReminderPreferences,
    current_user=Depends(get_current_user),
):

    db = SessionLocal()

    try:

        result = db.execute(text("""
            UPDATE recurring_bills
            SET
                email_reminders_enabled = :email_enabled,
                phone_reminders_enabled = :phone_enabled,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :bill_id
              AND user_id = :user_id
              AND is_active = TRUE
            RETURNING
                id,
                email_reminders_enabled,
                phone_reminders_enabled
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
            "email_enabled": preferences.email_reminders_enabled,
            "phone_enabled": preferences.phone_reminders_enabled,
        })

        row = result.first()

        if not row:
            raise HTTPException(404, "Active bill not found.")

        db.commit()

        return dict(row._mapping)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ============================================================
# ARCHIVE BILL
# ============================================================

@router.delete("/{bill_id}")
def delete_bill(
    bill_id: int,
    current_user=Depends(get_current_user),
):

    db = SessionLocal()

    try:

        result = db.execute(text("""
            UPDATE recurring_bills
            SET
                is_active = FALSE,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :bill_id
              AND user_id = :user_id
              AND is_active = TRUE
            RETURNING id
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
        })

        deleted = result.first()

        if not deleted:
            raise HTTPException(404, "Active bill not found.")

        db.commit()

        return {
            "message": "Bill archived. Payment history preserved.",
            "id": deleted.id,
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ============================================================
# PAYMENT HISTORY
# ============================================================

@router.get("/payments/history")
def get_bill_payment_history(
    current_user=Depends(get_current_user),
):

    db = SessionLocal()

    try:

        result = db.execute(text("""
            SELECT
                p.id,
                p.bill_id,
                p.due_date,
                p.payment_date,
                p.transaction_id,
                t.amount,
                t.description,
                b.name AS bill_name
            FROM recurring_bill_payments p
            LEFT JOIN transactions t
                ON t.id = p.transaction_id
               AND t.user_id = p.user_id
            LEFT JOIN recurring_bills b
                ON b.id = p.bill_id
               AND b.user_id = p.user_id
            WHERE p.user_id = :user_id
            ORDER BY p.payment_date DESC, p.id DESC
        """), {
            "user_id": current_user["id"],
        })

        history = []

        for row in result:

            item = dict(row._mapping)

            item["amount"] = (
                float(item["amount"])
                if item["amount"] is not None
                else 0
            )

            item["bill_name"] = (
                item["bill_name"]
                or item["description"]
                or "Archived bill"
            )

            history.append(item)

        return history

    finally:
        db.close()


# ============================================================
# MARK BILL AS PAID
# ============================================================

@router.post("/{bill_id}/pay")
def pay_bill(
    bill_id: int,
    payment: BillPayment,
    current_user=Depends(get_current_user),
):

    db = SessionLocal()

    try:

        bill = db.execute(text("""
            SELECT *
            FROM recurring_bills
            WHERE id = :bill_id
              AND user_id = :user_id
              AND is_active = TRUE
            FOR UPDATE
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
        }).first()

        if not bill:
            raise HTTPException(404, "Active bill not found.")

        bill = dict(bill._mapping)

        due_date = bill["next_due_date"]

        if payment.payment_date < due_date:
            raise HTTPException(
                400,
                "Payment date cannot be before the bill's due date."
            )

        previous_payment = db.execute(text("""
            SELECT id
            FROM recurring_bill_payments
            WHERE bill_id = :bill_id
              AND user_id = :user_id
              AND due_date = :due_date
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
            "due_date": due_date,
        }).first()

        if previous_payment:
            raise HTTPException(
                409,
                "This bill has already been paid for this due date."
            )

        transaction = db.execute(text("""
            INSERT INTO transactions (
                user_id,
                transaction_date,
                amount,
                transaction_type,
                category_id,
                description,
                source,
                notes
            )
            VALUES (
                :user_id,
                :transaction_date,
                :amount,
                'expense',
                :category_id,
                :description,
                'bill',
                :notes
            )
            RETURNING id
        """), {
            "user_id": current_user["id"],
            "transaction_date": payment.payment_date,
            "amount": bill["amount"],
            "category_id": bill["category_id"],
            "description": bill["name"],
            "notes": bill["notes"],
        }).first()

        db.execute(text("""
            INSERT INTO recurring_bill_payments (
                bill_id,
                user_id,
                due_date,
                payment_date,
                transaction_id
            )
            VALUES (
                :bill_id,
                :user_id,
                :due_date,
                :payment_date,
                :transaction_id
            )
        """), {
            "bill_id": bill_id,
            "user_id": current_user["id"],
            "due_date": due_date,
            "payment_date": payment.payment_date,
            "transaction_id": transaction.id,
        })

        next_due_date = advance_due_date(
            due_date,
            bill["frequency"],
        )

        db.execute(text("""
            UPDATE recurring_bills
            SET
                next_due_date = :next_due_date,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = :bill_id
              AND user_id = :user_id
        """), {
            "next_due_date": next_due_date,
            "bill_id": bill_id,
            "user_id": current_user["id"],
        })

        db.commit()

        return {
            "message": "Bill payment recorded.",
            "transaction_id": transaction.id,
            "next_due_date": next_due_date,
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()
