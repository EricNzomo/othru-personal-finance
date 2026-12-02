from datetime import date, datetime, timedelta
from calendar import monthrange
from typing import Optional
from app.auth_routes import router as auth_router
from app.auth_dependency import get_current_user

from fastapi import FastAPI, HTTPException, Depends
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from sqlalchemy import text

from .database import SessionLocal

from app.bills import router as bills_router
from app.debts import router as debts_router
from app.financial_health import router as financial_health_router
from app.subscriptions import router as subscriptions_router
from fastapi import Query
from app.subscriptions import require_feature

app = FastAPI(title="Personal Finance API")
app.include_router(auth_router)
app.include_router(bills_router)
app.include_router(debts_router)
app.include_router(financial_health_router)
app.include_router(subscriptions_router)


app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "https://othru-personal-finance.vercel.app",
        "http://localhost:5173",
        "http://127.0.0.1:5173",
        "http://localhost:5174",
        "http://127.0.0.1:5174",
        "http://localhost",
        "https://localhost",
        "capacitor://localhost",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ============================================================
# PYDANTIC MODELS
# ============================================================

class Expense(BaseModel):
    transaction_date: date
    amount: float = Field(gt=0)
    transaction_type: str = "expense"
    category_id: int
    description: Optional[str] = None
    source: str = "manual"
    notes: Optional[str] = None
    transaction_code: Optional[str] = Field(
        default=None,
        max_length=20,
    )


class Income(BaseModel):
    income_date: date
    amount: float = Field(gt=0)
    source: str
    description: Optional[str] = None
    notes: Optional[str] = None
    transaction_code: Optional[str] = Field(
        default=None,
        max_length=20,
    )


class BudgetCreate(BaseModel):
    budget_month: date
    category_id: int
    budget_amount: float = Field(ge=0)


class BudgetUpdate(BaseModel):
    budget_amount: float = Field(ge=0)

class SavingsGoalCreate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    target_amount: float = Field(gt=0)
    target_date: Optional[date] = None
    description: Optional[str] = None


class SavingsGoalUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=150)
    target_amount: float = Field(gt=0)
    target_date: Optional[date] = None
    description: Optional[str] = None


class SavingsContributionCreate(BaseModel):
    amount: float = Field(gt=0)
    contribution_date: date = Field(default_factory=date.today)
    notes: Optional[str] = None

# ============================================================
# HELPER FUNCTIONS
# ============================================================

def get_month_dates(month: str):
    try:
        year, month_number = map(int, month.split("-"))

        if month_number < 1 or month_number > 12:
            raise ValueError

        first_day = date(year, month_number, 1)
        last_day = date(
            year,
            month_number,
            monthrange(year, month_number)[1],
        )

        return first_day, last_day

    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="Month must use YYYY-MM format.",
        )


def calculate_percentage(part, whole):
    if not whole:
        return 0

    return round((float(part) / float(whole)) * 100, 2)


# ============================================================
# BASIC ROUTES
# ============================================================

@app.get("/")
def root():
    return {
        "message": "Personal Finance API is running."
    }


@app.get("/db-test")
def db_test():
    db = SessionLocal()

    try:
        result = db.execute(text("SELECT current_database()"))
        database_name = result.scalar()

        return {
            "status": "connected",
            "database": database_name,
        }

    finally:
        db.close()


# ============================================================
# CATEGORIES
# ============================================================

@app.get("/categories")
def get_categories():
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                SELECT
                    id,
                    name,
                    type,
                    created_at
                FROM categories
                ORDER BY id
                """
            )
        )

        return [dict(row._mapping) for row in result]

    finally:
        db.close()


# ============================================================
# EXPENSES
# ============================================================

@app.get("/transactions")
def get_transactions(
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                SELECT
                    id,
                    transaction_date,
                    amount,
                    transaction_type,
                    category_id,
                    description,
                    source,
                    notes,
                    created_at
                FROM transactions
                WHERE transaction_type = 'expense'
                  AND user_id = :user_id
                ORDER BY transaction_date DESC, id DESC
                """
            ),
            {
                "user_id": current_user["id"],
            },
        )

        return [dict(row._mapping) for row in result]

    finally:
        db.close()

@app.post("/expenses")
def create_expense(
    expense: Expense,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        user_id = current_user["id"]

        # Check whether this M-PESA transaction code
        # already exists in either income or expenses.
        if expense.transaction_code:
            duplicate = db.execute(
                text(
                    """
                    SELECT transaction_code
                    FROM transactions
                    WHERE user_id = :user_id
                      AND transaction_code = :transaction_code

                    UNION ALL

                    SELECT transaction_code
                    FROM income
                    WHERE user_id = :user_id
                      AND transaction_code = :transaction_code

                    LIMIT 1
                    """
                ),
                {
                    "user_id": user_id,
                    "transaction_code": expense.transaction_code,
                },
            ).first()

            if duplicate:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This M-PESA transaction has already been "
                        "recorded. Duplicate transaction codes are "
                        "not allowed."
                    ),
                )

        # Validate the expense category.
        category_check = db.execute(
            text(
                """
                SELECT id
                FROM categories
                WHERE id = :category_id
                  AND type = 'expense'
                """
            ),
            {
                "category_id": expense.category_id,
            },
        ).first()

        if not category_check:
            raise HTTPException(
                status_code=400,
                detail="Invalid expense category.",
            )

        # Save the expense, including its transaction code.
        result = db.execute(
            text(
                """
                INSERT INTO transactions (
                    user_id,
                    transaction_date,
                    amount,
                    transaction_type,
                    category_id,
                    description,
                    source,
                    notes,
                    transaction_code
                )
                VALUES (
                    :user_id,
                    :transaction_date,
                    :amount,
                    :transaction_type,
                    :category_id,
                    :description,
                    :source,
                    :notes,
                    :transaction_code
                )
                RETURNING
                    id,
                    user_id,
                    transaction_date,
                    amount,
                    transaction_type,
                    category_id,
                    description,
                    source,
                    notes,
                    transaction_code,
                    created_at
                """
            ),
            {
                "user_id": user_id,
                "transaction_date": expense.transaction_date,
                "amount": expense.amount,
                "transaction_type": expense.transaction_type,
                "category_id": expense.category_id,
                "description": expense.description,
                "source": expense.source,
                "notes": expense.notes,
                "transaction_code": expense.transaction_code,
            },
        )

        db.commit()

        return dict(result.first()._mapping)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


@app.put("/expenses/{expense_id}")
def update_expense(
    expense_id: int,
    expense: Expense,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        category_check = db.execute(
            text(
                """
                SELECT id
                FROM categories
                WHERE id = :category_id
                  AND type = 'expense'
                """
            ),
            {
                "category_id": expense.category_id
            },
        ).first()

        if not category_check:
            raise HTTPException(
                status_code=400,
                detail="Invalid expense category.",
            )

        result = db.execute(
            text(
                """
                UPDATE transactions
                SET
                    transaction_date = :transaction_date,
                    amount = :amount,
                    transaction_type = :transaction_type,
                    category_id = :category_id,
                    description = :description,
                    source = :source,
                    notes = :notes
                WHERE id = :expense_id
                  AND transaction_type = 'expense'
                  AND user_id = :user_id
                RETURNING
                    id,
                    user_id,
                    transaction_date,
                    amount,
                    transaction_type,
                    category_id,
                    description,
                    source,
                    notes,
                    created_at
                """
            ),
            {
                "expense_id": expense_id,
                "user_id": current_user["id"],
                "transaction_date": expense.transaction_date,
                "amount": expense.amount,
                "transaction_type": expense.transaction_type,
                "category_id": expense.category_id,
                "description": expense.description,
                "source": expense.source,
                "notes": expense.notes,
            },
        )

        updated = result.first()

        if not updated:
            raise HTTPException(
                status_code=404,
                detail="Expense not found.",
            )

        db.commit()

        return dict(updated._mapping)

    finally:
        db.close()


@app.delete("/expenses/{expense_id}")
def delete_expense(
    expense_id: int,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                DELETE FROM transactions
                WHERE id = :expense_id
                  AND transaction_type = 'expense'
                  AND user_id = :user_id
                RETURNING id
                """
            ),
            {
                "expense_id": expense_id,
                "user_id": current_user["id"],
            },
        )

        deleted = result.first()

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Expense not found.",
            )

        db.commit()

        return {
            "message": "Expense deleted successfully.",
            "id": deleted.id,
        }

    finally:
        db.close()


# ============================================================
# INCOME
# ============================================================

@app.get("/income")
def get_income(
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                SELECT
                    id,
                    user_id,
                    income_date,
                    amount,
                    source,
                    description,
                    notes,
                    created_at
                FROM income
                WHERE user_id = :user_id
                ORDER BY income_date DESC, id DESC
                """
            ),
            {
                "user_id": current_user["id"],
            },
        )

        return [dict(row._mapping) for row in result]

    finally:
        db.close()

@app.post("/income")
def create_income(
    income: Income,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        user_id = current_user["id"]

        # Check whether this M-PESA transaction code
        # already exists in either income or expenses.
        if income.transaction_code:
            duplicate = db.execute(
                text(
                    """
                    SELECT transaction_code
                    FROM transactions
                    WHERE user_id = :user_id
                      AND transaction_code = :transaction_code

                    UNION ALL

                    SELECT transaction_code
                    FROM income
                    WHERE user_id = :user_id
                      AND transaction_code = :transaction_code

                    LIMIT 1
                    """
                ),
                {
                    "user_id": user_id,
                    "transaction_code": income.transaction_code,
                },
            ).first()

            if duplicate:
                raise HTTPException(
                    status_code=409,
                    detail=(
                        "This M-PESA transaction has already been "
                        "recorded. Duplicate transaction codes are "
                        "not allowed."
                    ),
                )

        # Save the income, including its transaction code.
        result = db.execute(
            text(
                """
                INSERT INTO income (
                    user_id,
                    income_date,
                    amount,
                    source,
                    description,
                    notes,
                    transaction_code
                )
                VALUES (
                    :user_id,
                    :income_date,
                    :amount,
                    :source,
                    :description,
                    :notes,
                    :transaction_code
                )
                RETURNING
                    id,
                    user_id,
                    income_date,
                    amount,
                    source,
                    description,
                    notes,
                    transaction_code,
                    created_at
                """
            ),
            {
                "user_id": user_id,
                "income_date": income.income_date,
                "amount": income.amount,
                "source": income.source,
                "description": income.description,
                "notes": income.notes,
                "transaction_code": income.transaction_code,
            },
        )

        db.commit()

        return dict(result.first()._mapping)

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


@app.put("/income/{income_id}")
def update_income(
    income_id: int,
    income: Income,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                UPDATE income
                SET
                    income_date = :income_date,
                    amount = :amount,
                    source = :source,
                    description = :description,
                    notes = :notes
                WHERE id = :income_id
                  AND user_id = :user_id
                RETURNING
                    id,
                    user_id,
                    income_date,
                    amount,
                    source,
                    description,
                    notes,
                    created_at
                """
            ),
            {
                "income_id": income_id,
                "user_id": current_user["id"],
                "income_date": income.income_date,
                "amount": income.amount,
                "source": income.source,
                "description": income.description,
                "notes": income.notes,
            },
        )

        updated = result.first()

        if not updated:
            raise HTTPException(
                status_code=404,
                detail="Income record not found.",
            )

        db.commit()

        return dict(updated._mapping)

    finally:
        db.close()

@app.delete("/income/{income_id}")
def delete_income(
    income_id: int,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                DELETE FROM income
                WHERE id = :income_id
                  AND user_id = :user_id
                RETURNING id
                """
            ),
            {
                "income_id": income_id,
                "user_id": current_user["id"],
            },
        )

        deleted = result.first()

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Income record not found.",
            )

        db.commit()

        return {
            "message": "Income deleted successfully.",
            "id": deleted.id,
        }

    finally:
        db.close()


# ============================================================
# BUDGETS
# ============================================================

@app.get("/budgets")
def get_budgets(
    month: Optional[str] = None,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        if month:
            first_day, last_day = get_month_dates(month)

            result = db.execute(
                text(
                    """
                    SELECT
                        b.id,
                        b.budget_month,
                        b.category_id,
                        c.name AS category,
                        c.type AS category_type,
                        b.budget_amount,
                        b.created_at
                    FROM budgets b
                    JOIN categories c
                        ON c.id = b.category_id
                    WHERE b.budget_month = :budget_month
                      AND b.user_id = :user_id
                    ORDER BY c.id
                    """
                ),
                {
                    "budget_month": first_day,
                    "user_id": current_user["id"],
                },
            )
        else:
            result = db.execute(
                text(
                    """
                    SELECT
                        b.id,
                        b.budget_month,
                        b.category_id,
                        c.name AS category,
                        c.type AS category_type,
                        b.budget_amount,
                        b.created_at
                    FROM budgets b
                    JOIN categories c
                        ON c.id = b.category_id
                    WHERE b.user_id = :user_id
                    ORDER BY
                        b.budget_month DESC,
                        c.id
                    """
                ),
                {
                    "user_id": current_user["id"],
                },
            )

        return [dict(row._mapping) for row in result]

    finally:
        db.close()


@app.post("/budgets")
def create_or_update_budget(
    budget: BudgetCreate,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        if budget.budget_month.day != 1:
            raise HTTPException(
                status_code=400,
                detail="budget_month must be the first day of the month.",
            )

        category_check = db.execute(
            text(
                """
                SELECT id
                FROM categories
                WHERE id = :category_id
                  AND type = 'expense'
                """
            ),
            {
                "category_id": budget.category_id
            },
        ).first()

        if not category_check:
            raise HTTPException(
                status_code=400,
                detail="Budget category must be an expense category.",
            )

        existing = db.execute(
            text(
                """
                SELECT id
                FROM budgets
                WHERE budget_month = :budget_month
                  AND category_id = :category_id
                  AND user_id = :user_id
                """
            ),
            {
                "budget_month": budget.budget_month,
                "category_id": budget.category_id,
                "user_id": current_user["id"],
            },
        ).first()

        if existing:
            result = db.execute(
                text(
                    """
                    UPDATE budgets
                    SET budget_amount = :budget_amount
                    WHERE id = :budget_id
                      AND user_id = :user_id
                    RETURNING
                        id,
                        budget_month,
                        category_id,
                        budget_amount,
                        created_at
                    """
                ),
                {
                    "budget_id": existing.id,
                    "user_id": current_user["id"],
                    "budget_amount": budget.budget_amount,
                },
            )
        else:
            result = db.execute(
                text(
                    """
                    INSERT INTO budgets (
                        budget_month,
                        category_id,
                        budget_amount,
                        user_id
                    )
                    VALUES (
                        :budget_month,
                        :category_id,
                        :budget_amount,
                        :user_id
                    )
                    RETURNING
                        id,
                        budget_month,
                        category_id,
                        budget_amount,
                        created_at
                    """
                ),
                {
                    "budget_month": budget.budget_month,
                    "category_id": budget.category_id,
                    "budget_amount": budget.budget_amount,
                    "user_id": current_user["id"],
                },
            )

        db.commit()

        return dict(result.first()._mapping)

    finally:
        db.close()


@app.put("/budgets/{budget_id}")
def update_budget(
    budget_id: int,
    budget: BudgetUpdate,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                UPDATE budgets
                SET budget_amount = :budget_amount
                WHERE id = :budget_id
                  AND user_id = :user_id
                RETURNING
                    id,
                    budget_month,
                    category_id,
                    budget_amount,
                    created_at
                """
            ),
            {
                "budget_id": budget_id,
                "user_id": current_user["id"],
                "budget_amount": budget.budget_amount,
            },
        )

        updated = result.first()

        if not updated:
            raise HTTPException(
                status_code=404,
                detail="Budget not found.",
            )

        db.commit()

        return dict(updated._mapping)

    finally:
        db.close()


@app.delete("/budgets/{budget_id}")
def delete_budget(
    budget_id: int,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                DELETE FROM budgets
                WHERE id = :budget_id
                  AND user_id = :user_id
                RETURNING id
                """
            ),
            {
                "budget_id": budget_id,
                "user_id": current_user["id"],
            },
        )

        deleted = result.first()

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Budget not found.",
            )

        db.commit()

        return {
            "message": "Budget deleted successfully.",
            "id": deleted.id,
        }

    finally:
        db.close()


# ============================================================
# DASHBOARD
# ============================================================

@app.get("/dashboard")
def get_dashboard(
    month: str,
    current_user=Depends(get_current_user),
):
    first_day, last_day = get_month_dates(month)

    db = SessionLocal()

    try:
        user_id = current_user["id"]

        income_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM income
                WHERE income_date BETWEEN :first_day AND :last_day
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": current_user["id"],
            },
        )

        expense_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM transactions
                WHERE transaction_type = 'expense'
                  AND transaction_date BETWEEN :first_day AND :last_day
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": current_user["id"],
            },
        )

        budget_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(budget_amount), 0)
                FROM budgets
                WHERE budget_month = :budget_month
                  AND user_id = :user_id
                """
            ),
            {
                "budget_month": first_day,
                "user_id": current_user["id"],
            },
        )

        total_income = float(income_result.scalar() or 0)
        total_expenses = float(expense_result.scalar() or 0)

        debt_movement_result = db.execute(
            text("""
                SELECT
                    COALESCE(SUM(CASE
                        WHEN movement_type = 'cash_inflow'
                        THEN total_amount ELSE 0 END), 0) AS debt_cash_inflows,
                    COALESCE(SUM(CASE
                        WHEN movement_type = 'cash_outflow'
                        THEN total_amount ELSE 0 END), 0) AS debt_cash_outflows,
                    COALESCE(SUM(principal_amount), 0) AS debt_principal_movement,
                    COALESCE(SUM(interest_amount), 0) AS debt_interest_movement
                FROM debt_cash_movements
                WHERE user_id = :user_id
                  AND movement_date BETWEEN :first_day AND :last_day
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().first()

        debt_cash_inflows = float(debt_movement_result["debt_cash_inflows"] or 0)
        debt_cash_outflows = float(debt_movement_result["debt_cash_outflows"] or 0)
        debt_principal_movement = float(debt_movement_result["debt_principal_movement"] or 0)
        debt_interest_movement = float(debt_movement_result["debt_interest_movement"] or 0)
        debt_net_cash_flow = debt_cash_inflows - debt_cash_outflows

        total_budget = float(budget_result.scalar() or 0)

        return {
            "month": month,
            "income": total_income,
            "expenses": total_expenses,
            "cash_remaining": total_income - total_expenses,
            "debt_cash_inflows": debt_cash_inflows,
            "debt_cash_outflows": debt_cash_outflows,
            "debt_net_cash_flow": debt_net_cash_flow,
            "adjusted_cash_remaining": total_income - total_expenses + debt_net_cash_flow,
            "budget": total_budget,
            "budget_remaining": total_budget - total_expenses,
        }

    finally:
        db.close()

# ============================================================
# ANALYTICS
# ============================================================

@app.get("/analytics")
def get_analytics(
    month: str,
    current_user=Depends(get_current_user),
):
    first_day, last_day = get_month_dates(month)

    db = SessionLocal()

    try:
        user_id = current_user["id"]

        # ----------------------------------------------------
        # INCOME
        # ----------------------------------------------------

        income_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM income
                WHERE income_date BETWEEN :first_day AND :last_day
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        total_income = float(income_result.scalar() or 0)

        # ----------------------------------------------------
        # EXPENSES
        # ----------------------------------------------------

        expense_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM transactions
                WHERE transaction_type = 'expense'
                  AND transaction_date BETWEEN :first_day AND :last_day
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        total_expenses = float(expense_result.scalar() or 0)

        debt_movement_result = db.execute(
            text("""
                SELECT
                    COALESCE(SUM(CASE
                        WHEN movement_type = 'cash_inflow'
                        THEN total_amount ELSE 0 END), 0) AS debt_cash_inflows,
                    COALESCE(SUM(CASE
                        WHEN movement_type = 'cash_outflow'
                        THEN total_amount ELSE 0 END), 0) AS debt_cash_outflows,
                    COALESCE(SUM(principal_amount), 0) AS debt_principal_movement,
                    COALESCE(SUM(interest_amount), 0) AS debt_interest_movement
                FROM debt_cash_movements
                WHERE user_id = :user_id
                  AND movement_date BETWEEN :first_day AND :last_day
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().first()

        debt_cash_inflows = float(debt_movement_result["debt_cash_inflows"] or 0)
        debt_cash_outflows = float(debt_movement_result["debt_cash_outflows"] or 0)
        debt_principal_movement = float(debt_movement_result["debt_principal_movement"] or 0)
        debt_interest_movement = float(debt_movement_result["debt_interest_movement"] or 0)
        debt_net_cash_flow = debt_cash_inflows - debt_cash_outflows


        # ----------------------------------------------------
        # BUDGET
        # ----------------------------------------------------

        budget_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(budget_amount), 0)
                FROM budgets
                WHERE budget_month = :budget_month
                  AND user_id = :user_id
                """
            ),
            {
                "budget_month": first_day,
                "user_id": user_id,
            },
        )

        total_budget = float(budget_result.scalar() or 0)

        # ----------------------------------------------------
        # TIME
        # ----------------------------------------------------

        today = date.today()

        # ----------------------------------------------------
        # ROLLING 30-DAY SPENDING AVERAGE
        # ----------------------------------------------------

        rolling_start_date = today - timedelta(days=29)

        rolling_expense_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM transactions
                WHERE transaction_type = 'expense'
                  AND transaction_date BETWEEN :rolling_start_date AND :today
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                """
            ),
            {
                "rolling_start_date": rolling_start_date,
                "today": today,
                "user_id": user_id,
            },
        )

        rolling_30_day_expenses = float(
            rolling_expense_result.scalar() or 0
        )

        rolling_30_day_average_spending = (
            rolling_30_day_expenses / 30
        )

        if today < first_day:
            days_elapsed = 0
        elif today > last_day:
            days_elapsed = (last_day - first_day).days + 1
        else:
            days_elapsed = (today - first_day).days + 1

        days_in_month = (last_day - first_day).days + 1

        # ----------------------------------------------------
        # SUMMARY
        # ----------------------------------------------------

        cash_remaining = total_income - total_expenses

        if total_income > 0:
            savings_rate = (
                (total_income - total_expenses) / total_income
            ) * 100
        else:
            savings_rate = 0

        average_daily_spending = (
            total_expenses / days_elapsed
            if days_elapsed > 0
            else 0
        )

        # ----------------------------------------------------
        # PROJECTION
        # ----------------------------------------------------

        projected_month_end_spending = (
            average_daily_spending * days_in_month
            if days_elapsed > 0
            else 0
        )

        projected_month_end_cash = (
            total_income - projected_month_end_spending
        )

        # ----------------------------------------------------
        # SPENDING PACE
        # ----------------------------------------------------

        actual_budget_used = calculate_percentage(
            total_expenses,
            total_budget,
        )

        expected_budget_used = (
            (days_elapsed / days_in_month) * 100
            if days_in_month > 0
            else 0
        )

        spending_pace_difference = (
            actual_budget_used - expected_budget_used
        )

        if total_budget <= 0:
            spending_pace_status = "No Budget"
        elif actual_budget_used >= 100:
            spending_pace_status = "Over Budget"
        elif spending_pace_difference > 10:
            spending_pace_status = "Spending Too Fast"
        elif spending_pace_difference > 0:
            spending_pace_status = "Slightly Ahead"
        elif spending_pace_difference < -10:
            spending_pace_status = "Spending Slowly"
        else:
            spending_pace_status = "On Track"

        # ----------------------------------------------------
        # FINANCIAL HEALTH
        # ----------------------------------------------------

        if total_income <= 0 and total_expenses > 0:
            financial_health = "Needs Attention"
        elif total_budget <= 0 and total_income > 0:
            financial_health = "No Budget Set"
        elif total_budget > 0 and total_expenses > total_budget:
            financial_health = "Over Budget"
        elif savings_rate < 0:
            financial_health = "Needs Attention"
        elif spending_pace_status == "Spending Too Fast":
            financial_health = "Watch Spending"
        elif savings_rate >= 20:
            financial_health = "Healthy"
        elif savings_rate >= 10:
            financial_health = "Fair"
        else:
            financial_health = "Watch Spending"

        # ----------------------------------------------------
        # LARGEST EXPENSE
        # ----------------------------------------------------

        largest_expense_result = db.execute(
            text(
                """
                SELECT
                    t.id,
                    t.transaction_date,
                    t.amount,
                    t.description,
                    c.name AS category
                FROM transactions t
                LEFT JOIN categories c
                    ON c.id = t.category_id
                WHERE t.transaction_type = 'expense'
                  AND t.transaction_date BETWEEN :first_day AND :last_day
                  AND t.user_id = :user_id
                  AND COALESCE(t.is_debt_related, FALSE) = FALSE
                ORDER BY t.amount DESC
                LIMIT 1
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        largest_expense_row = largest_expense_result.first()

        largest_expense = (
            dict(largest_expense_row._mapping)
            if largest_expense_row
            else None
        )

        # ----------------------------------------------------
        # CATEGORY SPENDING
        # ----------------------------------------------------

        category_spending_result = db.execute(
            text(
                """
                SELECT
                    c.id AS category_id,
                    c.name AS category,
                    COALESCE(SUM(t.amount), 0) AS amount
                FROM categories c
                LEFT JOIN transactions t
                    ON t.category_id = c.id
                    AND t.transaction_type = 'expense'
                    AND t.transaction_date BETWEEN :first_day AND :last_day
                    AND t.user_id = :user_id
                    AND COALESCE(t.is_debt_related, FALSE) = FALSE
                WHERE c.type = 'expense'
                GROUP BY c.id, c.name
                ORDER BY amount DESC
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        category_spending = [
            dict(row._mapping)
            for row in category_spending_result
        ]

        category_spending = [
            {
                **item,
                "amount": float(item["amount"] or 0),
            }
            for item in category_spending
        ]

        # ----------------------------------------------------
        # BUDGET VS ACTUAL
        # ----------------------------------------------------

        budget_vs_actual_result = db.execute(
            text(
                """
                SELECT
                    c.id AS category_id,
                    c.name AS category,
                    COALESCE(b.budget_amount, 0) AS budget,
                    COALESCE(
                        SUM(
                            CASE
                                WHEN t.transaction_type = 'expense'
                                THEN t.amount
                                ELSE 0
                            END
                        ),
                        0
                    ) AS spent
                FROM categories c
                LEFT JOIN budgets b
                    ON b.category_id = c.id
                    AND b.budget_month = :budget_month
                    AND b.user_id = :user_id
                LEFT JOIN transactions t
                    ON t.category_id = c.id
                    AND t.transaction_type = 'expense'
                    AND t.transaction_date BETWEEN :first_day AND :last_day
                    AND t.user_id = :user_id
                    AND COALESCE(t.is_debt_related, FALSE) = FALSE
                WHERE c.type = 'expense'
                GROUP BY
                    c.id,
                    c.name,
                    b.budget_amount
                ORDER BY c.id
                """
            ),
            {
                "budget_month": first_day,
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        budget_vs_actual = []

        for row in budget_vs_actual_result:
            item = dict(row._mapping)

            budget_amount = float(item["budget"] or 0)
            spent_amount = float(item["spent"] or 0)

            budget_vs_actual.append(
                {
                    "category_id": item["category_id"],
                    "category": item["category"],
                    "budget": budget_amount,
                    "spent": spent_amount,
                    "remaining": budget_amount - spent_amount,
                    "percentage_used": calculate_percentage(
                        spent_amount,
                        budget_amount,
                    ),
                }
            )

        # ----------------------------------------------------
        # CATEGORY WARNINGS
        # ----------------------------------------------------

        category_warnings = []

        for item in budget_vs_actual:
            category_budget = item["budget"]
            category_spent = item["spent"]
            category_percentage = item["percentage_used"]

            if category_budget <= 0 and category_spent > 0:
                status = "No Budget"
            elif category_percentage >= 100:
                status = "Over Budget"
            elif category_percentage >= 80:
                status = "Near Limit"
            elif category_percentage > (
                expected_budget_used + 10
            ):
                status = "Spending Fast"
            else:
                status = "On Track"

            category_warnings.append(
                {
                    "category": item["category"],
                    "budget": category_budget,
                    "spent": category_spent,
                    "percentage_used": category_percentage,
                    "status": status,
                }
            )

        # ----------------------------------------------------
        # DAILY SPENDING
        # ----------------------------------------------------

        daily_spending_result = db.execute(
            text(
                """
                SELECT
                    transaction_date AS date,
                    COALESCE(SUM(amount), 0) AS amount
                FROM transactions
                WHERE transaction_type = 'expense'
                  AND transaction_date BETWEEN :first_day AND :last_day
                  AND user_id = :user_id
                  AND COALESCE(is_debt_related, FALSE) = FALSE
                GROUP BY transaction_date
                ORDER BY transaction_date
                """
            ),
            {
                "first_day": first_day,
                "last_day": last_day,
                "user_id": user_id,
            },
        )

        daily_spending_rows = {
            row.date: float(row.amount or 0)
            for row in daily_spending_result
        }

        daily_spending = []

        current_day = first_day

        while current_day <= last_day:
            daily_spending.append(
                {
                    "date": current_day.isoformat(),
                    "amount": daily_spending_rows.get(
                        current_day,
                        0,
                    ),
                }
            )

            current_day = date.fromordinal(
                current_day.toordinal() + 1
            )

        # ----------------------------------------------------
        # FINAL RESPONSE
        # ----------------------------------------------------

        return {
            "month": month,

            "summary": {
                "income": total_income,
                "expenses": total_expenses,
                "cash_remaining": cash_remaining,
                "debt_cash_inflows": debt_cash_inflows,
                "debt_cash_outflows": debt_cash_outflows,
                "debt_net_cash_flow": debt_net_cash_flow,
                "adjusted_cash_remaining": cash_remaining + debt_net_cash_flow,
                "debt_principal_movement": debt_principal_movement,
                "debt_interest_movement": debt_interest_movement,
                "savings_rate": round(savings_rate, 2),
                "days_elapsed": days_elapsed,
                "days_in_month": days_in_month,
                "average_daily_spending": round(
                    average_daily_spending,
                    2,
                ),
                "rolling_30_day_average_spending": round(
                    rolling_30_day_average_spending,
                    2,
                ),
            },

            "budget": {
                "total": total_budget,
                "remaining": total_budget - total_expenses,
                "percentage_used": actual_budget_used,
            },

            "projection": {
                "projected_month_end_spending": round(
                    projected_month_end_spending,
                    2,
                ),
                "projected_month_end_cash": round(
                    projected_month_end_cash,
                    2,
                ),
            },

            "spending_pace": {
                "expected_budget_used": round(
                    expected_budget_used,
                    2,
                ),
                "actual_budget_used": round(
                    actual_budget_used,
                    2,
                ),
                "difference": round(
                    spending_pace_difference,
                    2,
                ),
                "status": spending_pace_status,
            },

            "financial_health": financial_health,

            "largest_expense": largest_expense,

            "category_spending": category_spending,

            "category_warnings": category_warnings,

            "daily_spending": daily_spending,

            "budget_vs_actual": budget_vs_actual,
        }

    finally:
        db.close()



# ============================================================
# ADVANCED REPORTS - OTHRU PLUS
# ============================================================

@app.get("/reports/advanced")
def get_advanced_reports(
    start_month: Optional[str] = None,
    end_month: Optional[str] = None,
    current_user=Depends(require_feature("advanced_reports")),
):
    """
    Plus-only financial reporting.
    All financial queries are scoped to the authenticated user.
    Maximum reporting period: 24 calendar months.
    """

    today = date.today()
    current_month = today.replace(day=1)

    def parse_month(value, default):
        if not value:
            return default

        try:
            year, month_number = map(int, value.split("-"))
            if month_number < 1 or month_number > 12:
                raise ValueError
            return date(year, month_number, 1)
        except (ValueError, TypeError):
            raise HTTPException(
                status_code=400,
                detail="Months must use YYYY-MM format.",
            )

    default_start_index = current_month.year * 12 + current_month.month - 1 - 5
    default_start = date(
        default_start_index // 12,
        default_start_index % 12 + 1,
        1,
    )

    first_month = parse_month(start_month, default_start)
    last_month = parse_month(end_month, current_month)

    if first_month > last_month:
        raise HTTPException(
            status_code=400,
            detail="Start month cannot be after end month.",
        )

    month_count = (
        (last_month.year - first_month.year) * 12
        + last_month.month - first_month.month + 1
    )

    if month_count > 24:
        raise HTTPException(
            status_code=400,
            detail="Advanced reports support a maximum period of 24 months.",
        )

    first_day = first_month
    last_day = date(
        last_month.year,
        last_month.month,
        monthrange(last_month.year, last_month.month)[1],
    )

    user_id = current_user["id"]
    db = SessionLocal()

    try:
        monthly_result = db.execute(
            text("""
                WITH monthly_income AS (
                    SELECT
                        date_trunc('month', income_date)::date AS month,
                        SUM(amount) AS income
                    FROM income
                    WHERE user_id = :user_id
                      AND income_date BETWEEN :first_day AND :last_day
                      AND COALESCE(is_debt_related, FALSE) = FALSE
                    GROUP BY 1
                ),
                monthly_expenses AS (
                    SELECT
                        date_trunc('month', transaction_date)::date AS month,
                        SUM(amount) AS expenses
                    FROM transactions
                    WHERE user_id = :user_id
                      AND transaction_type = 'expense'
                      AND transaction_date BETWEEN :first_day AND :last_day
                      AND COALESCE(is_debt_related, FALSE) = FALSE
                    GROUP BY 1
                )
                SELECT
                    TO_CHAR(
                        COALESCE(i.month, e.month),
                        'YYYY-MM'
                    ) AS month,
                    COALESCE(i.income, 0) AS income,
                    COALESCE(e.expenses, 0) AS expenses
                FROM monthly_income i
                FULL OUTER JOIN monthly_expenses e
                    ON i.month = e.month
                ORDER BY COALESCE(i.month, e.month)
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().all()

        monthly_lookup = {}

        for row in monthly_result:
            income_amount = float(row["income"] or 0)
            expense_amount = float(row["expenses"] or 0)

            monthly_lookup[row["month"]] = {
                "month": row["month"],
                "income": round(income_amount, 2),
                "expenses": round(expense_amount, 2),
                "net_cash_flow": round(
                    income_amount - expense_amount, 2
                ),
                "savings_rate": round(
                    ((income_amount - expense_amount) / income_amount) * 100,
                    2,
                ) if income_amount > 0 else 0,
            }

        monthly_performance = []
        cursor = first_month

        while cursor <= last_month:
            key = cursor.strftime("%Y-%m")
            monthly_performance.append(
                monthly_lookup.get(key, {
                    "month": key,
                    "income": 0,
                    "expenses": 0,
                    "net_cash_flow": 0,
                    "savings_rate": 0,
                })
            )

            next_index = cursor.year * 12 + cursor.month
            cursor = date(
                next_index // 12,
                next_index % 12 + 1,
                1,
            )

        category_result = db.execute(
            text("""
                SELECT
                    c.id AS category_id,
                    c.name AS category,
                    SUM(t.amount) AS amount
                FROM transactions t
                LEFT JOIN categories c
                    ON c.id = t.category_id
                WHERE t.user_id = :user_id
                  AND t.transaction_type = 'expense'
                  AND t.transaction_date BETWEEN :first_day AND :last_day
                  AND COALESCE(t.is_debt_related, FALSE) = FALSE
                GROUP BY c.id, c.name
                ORDER BY amount DESC
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().all()

        category_breakdown = [
            {
                "category_id": row["category_id"],
                "category": row["category"] or "Uncategorised",
                "amount": round(float(row["amount"] or 0), 2),
            }
            for row in category_result
        ]

        total_category_spending = sum(
            item["amount"] for item in category_breakdown
        )

        for item in category_breakdown:
            item["percentage"] = round(
                item["amount"] / total_category_spending * 100, 2
            ) if total_category_spending else 0

        budget_result = db.execute(
            text("""
                WITH actual_spending AS (
                    SELECT
                        date_trunc('month', t.transaction_date)::date AS month,
                        t.category_id,
                        SUM(t.amount) AS spent
                    FROM transactions t
                    WHERE t.user_id = :user_id
                      AND t.transaction_type = 'expense'
                      AND t.transaction_date BETWEEN :first_day AND :last_day
                      AND COALESCE(t.is_debt_related, FALSE) = FALSE
                    GROUP BY 1, 2
                )
                SELECT
                    TO_CHAR(b.budget_month, 'YYYY-MM') AS month,
                    b.category_id,
                    c.name AS category,
                    b.budget_amount AS budget,
                    COALESCE(a.spent, 0) AS spent
                FROM budgets b
                JOIN categories c
                    ON c.id = b.category_id
                LEFT JOIN actual_spending a
                    ON a.month = b.budget_month
                    AND a.category_id = b.category_id
                WHERE b.user_id = :user_id
                  AND b.budget_month BETWEEN :first_day AND :last_day
                ORDER BY b.budget_month, c.name
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().all()

        budget_performance = []

        for row in budget_result:
            budget_amount = float(row["budget"] or 0)
            spent_amount = float(row["spent"] or 0)

            budget_performance.append({
                "month": row["month"],
                "category_id": row["category_id"],
                "category": row["category"],
                "budget": round(budget_amount, 2),
                "spent": round(spent_amount, 2),
                "remaining": round(budget_amount - spent_amount, 2),
                "percentage_used": round(
                    spent_amount / budget_amount * 100, 2
                ) if budget_amount > 0 else 0,
                "status": (
                    "No Budget"
                    if budget_amount <= 0 and spent_amount > 0
                    else "Over Budget"
                    if spent_amount > budget_amount
                    else "On Budget"
                ),
            })

        largest_result = db.execute(
            text("""
                SELECT
                    t.id,
                    t.transaction_date,
                    t.amount,
                    t.description,
                    c.name AS category
                FROM transactions t
                LEFT JOIN categories c
                    ON c.id = t.category_id
                WHERE t.user_id = :user_id
                  AND t.transaction_type = 'expense'
                  AND t.transaction_date BETWEEN :first_day AND :last_day
                  AND COALESCE(t.is_debt_related, FALSE) = FALSE
                ORDER BY t.amount DESC, t.transaction_date DESC
                LIMIT 10
            """),
            {
                "user_id": user_id,
                "first_day": first_day,
                "last_day": last_day,
            },
        ).mappings().all()

        largest_expenses = [
            {
                "id": row["id"],
                "date": row["transaction_date"].isoformat(),
                "amount": round(float(row["amount"] or 0), 2),
                "description": row["description"],
                "category": row["category"] or "Uncategorised",
            }
            for row in largest_result
        ]

        total_income = sum(
            item["income"] for item in monthly_performance
        )
        total_expenses = sum(
            item["expenses"] for item in monthly_performance
        )

        previous_income = (
            monthly_performance[-2]["income"]
            if len(monthly_performance) > 1 else 0
        )
        previous_expenses = (
            monthly_performance[-2]["expenses"]
            if len(monthly_performance) > 1 else 0
        )

        latest_income = (
            monthly_performance[-1]["income"]
            if monthly_performance else 0
        )
        latest_expenses = (
            monthly_performance[-1]["expenses"]
            if monthly_performance else 0
        )

        def percentage_change(current, previous):
            if previous == 0:
                return None
            return round(
                ((current - previous) / abs(previous)) * 100, 2
            )

        return {
            "plan_required": "plus",
            "period": {
                "start_month": first_month.strftime("%Y-%m"),
                "end_month": last_month.strftime("%Y-%m"),
                "months": month_count,
            },
            "summary": {
                "total_income": round(total_income, 2),
                "total_expenses": round(total_expenses, 2),
                "net_cash_flow": round(
                    total_income - total_expenses, 2
                ),
                "overall_savings_rate": round(
                    ((total_income - total_expenses) / total_income) * 100,
                    2,
                ) if total_income > 0 else 0,
                "average_monthly_income": round(
                    total_income / month_count, 2
                ),
                "average_monthly_expenses": round(
                    total_expenses / month_count, 2
                ),
            },
            "comparisons": {
                "latest_month": monthly_performance[-1]["month"],
                "income_change_percentage": percentage_change(
                    latest_income, previous_income
                ),
                "expense_change_percentage": percentage_change(
                    latest_expenses, previous_expenses
                ),
            },
            "monthly_performance": monthly_performance,
            "category_breakdown": category_breakdown,
            "budget_performance": budget_performance,
            "largest_expenses": largest_expenses,
        }

    finally:
        db.close()



# ============================================================
# SAVINGS GOALS
# ============================================================

@app.get("/savings-goals")
def get_savings_goals(
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                SELECT
                    g.id,
                    g.user_id,
                    g.name,
                    g.target_amount,
                    g.target_date,
                    g.description,
                    g.created_at,
                    COALESCE(
                        SUM(sc.amount),
                        0
                    ) AS saved_amount
                FROM savings_goals g
                LEFT JOIN savings_contributions sc
                    ON sc.goal_id = g.id
                    AND sc.user_id = g.user_id
                WHERE g.user_id = :user_id
                GROUP BY
                    g.id,
                    g.user_id,
                    g.name,
                    g.target_amount,
                    g.target_date,
                    g.description,
                    g.created_at
                ORDER BY
                    g.created_at DESC,
                    g.id DESC
                """
            ),
            {
                "user_id": current_user["id"],
            },
        )

        goals = []

        for row in result:
            item = dict(row._mapping)

            target_amount = float(item["target_amount"])
            saved_amount = float(item["saved_amount"] or 0)

            item["target_amount"] = target_amount
            item["saved_amount"] = saved_amount
            item["remaining_amount"] = round(
                max(target_amount - saved_amount, 0),
                2,
            )
            item["progress_percentage"] = round(
                (saved_amount / target_amount) * 100,
                2,
            )

            goals.append(item)

        return goals

    finally:
        db.close()


@app.post("/savings-goals")
def create_savings_goal(
    goal: SavingsGoalCreate,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        goal_name = goal.name.strip()

        if not goal_name:
            raise HTTPException(
                status_code=400,
                detail="Goal name cannot be empty.",
            )

        result = db.execute(
            text(
                """
                INSERT INTO savings_goals (
                    user_id,
                    name,
                    target_amount,
                    target_date,
                    description
                )
                VALUES (
                    :user_id,
                    :name,
                    :target_amount,
                    :target_date,
                    :description
                )
                RETURNING
                    id,
                    user_id,
                    name,
                    target_amount,
                    target_date,
                    description,
                    created_at
                """
            ),
            {
                "user_id": current_user["id"],
                "name": goal_name,
                "target_amount": goal.target_amount,
                "target_date": goal.target_date,
                "description": goal.description,
            },
        )

        created = result.first()

        db.commit()

        item = dict(created._mapping)

        item["target_amount"] = float(item["target_amount"])
        item["saved_amount"] = 0.0
        item["remaining_amount"] = item["target_amount"]
        item["progress_percentage"] = 0.0

        return item

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()

    # ============================================================
# SAVINGS GOAL CONTRIBUTIONS
# ============================================================

@app.get("/savings-goals/{goal_id}/contributions")
def get_savings_contributions(
    goal_id: int,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        goal = db.execute(
            text(
                """
                SELECT id
                FROM savings_goals
                WHERE id = :goal_id
                  AND user_id = :user_id
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": current_user["id"],
            },
        ).first()

        if not goal:
            raise HTTPException(
                status_code=404,
                detail="Savings goal not found.",
            )

        result = db.execute(
            text(
                """
                SELECT
                    id,
                    goal_id,
                    user_id,
                    amount,
                    contribution_date,
                    notes,
                    created_at
                FROM savings_contributions
                WHERE goal_id = :goal_id
                  AND user_id = :user_id
                ORDER BY contribution_date DESC, id DESC
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": current_user["id"],
            },
        )

        contributions = []

        for row in result:
            item = dict(row._mapping)
            item["amount"] = float(item["amount"])
            contributions.append(item)

        return contributions

    finally:
        db.close()


@app.post("/savings-goals/{goal_id}/contributions")
def create_savings_contribution(
    goal_id: int,
    contribution: SavingsContributionCreate,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        user_id = current_user["id"]

        goal = db.execute(
            text(
                """
                SELECT id, target_amount
                FROM savings_goals
                WHERE id = :goal_id
                  AND user_id = :user_id
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": user_id,
            },
        ).first()

        if not goal:
            raise HTTPException(
                status_code=404,
                detail="Savings goal not found.",
            )

        result = db.execute(
            text(
                """
                INSERT INTO savings_contributions (
                    goal_id,
                    user_id,
                    amount,
                    contribution_date,
                    notes
                )
                VALUES (
                    :goal_id,
                    :user_id,
                    :amount,
                    :contribution_date,
                    :notes
                )
                RETURNING
                    id,
                    goal_id,
                    user_id,
                    amount,
                    contribution_date,
                    notes,
                    created_at
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": user_id,
                "amount": contribution.amount,
                "contribution_date": contribution.contribution_date,
                "notes": contribution.notes,
            },
        )

        created = result.first()

        db.commit()

        contribution_data = dict(created._mapping)
        contribution_data["amount"] = float(
            contribution_data["amount"]
        )

        total_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM savings_contributions
                WHERE goal_id = :goal_id
                  AND user_id = :user_id
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": user_id,
            },
        )

        saved_amount = float(total_result.scalar() or 0)
        target_amount = float(goal.target_amount)

        contribution_data["saved_amount"] = saved_amount
        contribution_data["remaining_amount"] = round(
            max(target_amount - saved_amount, 0),
            2,
        )
        contribution_data["progress_percentage"] = round(
            (saved_amount / target_amount) * 100,
            2,
        )

        return contribution_data

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()
    # ============================================================
# UPDATE AND DELETE SAVINGS GOALS
# ============================================================

@app.put("/savings-goals/{goal_id}")
def update_savings_goal(
    goal_id: int,
    goal: SavingsGoalUpdate,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        goal_name = goal.name.strip()

        if not goal_name:
            raise HTTPException(
                status_code=400,
                detail="Goal name cannot be empty.",
            )

        result = db.execute(
            text(
                """
                UPDATE savings_goals
                SET
                    name = :name,
                    target_amount = :target_amount,
                    target_date = :target_date,
                    description = :description
                WHERE id = :goal_id
                  AND user_id = :user_id
                RETURNING
                    id,
                    user_id,
                    name,
                    target_amount,
                    target_date,
                    description,
                    created_at
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": current_user["id"],
                "name": goal_name,
                "target_amount": goal.target_amount,
                "target_date": goal.target_date,
                "description": goal.description,
            },
        )

        updated = result.first()

        if not updated:
            raise HTTPException(
                status_code=404,
                detail="Savings goal not found.",
            )

        db.commit()

        item = dict(updated._mapping)
        item["target_amount"] = float(item["target_amount"])

        total_result = db.execute(
            text(
                """
                SELECT COALESCE(SUM(amount), 0)
                FROM savings_contributions
                WHERE goal_id = :goal_id
                  AND user_id = :user_id
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": current_user["id"],
            },
        )

        saved_amount = float(total_result.scalar() or 0)

        item["saved_amount"] = saved_amount
        item["remaining_amount"] = round(
            max(item["target_amount"] - saved_amount, 0),
            2,
        )
        item["progress_percentage"] = round(
            (saved_amount / item["target_amount"]) * 100,
            2,
        )

        return item

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


@app.delete("/savings-goals/{goal_id}")
def delete_savings_goal(
    goal_id: int,
    current_user=Depends(get_current_user),
):
    db = SessionLocal()

    try:
        result = db.execute(
            text(
                """
                DELETE FROM savings_goals
                WHERE id = :goal_id
                  AND user_id = :user_id
                RETURNING id
                """
            ),
            {
                "goal_id": goal_id,
                "user_id": current_user["id"],
            },
        )

        deleted = result.first()

        if not deleted:
            raise HTTPException(
                status_code=404,
                detail="Savings goal not found.",
            )

        db.commit()

        return {
            "message": "Savings goal and its contributions deleted successfully.",
            "id": deleted.id,
        }

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()
