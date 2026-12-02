from datetime import date, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import text

from app.database import SessionLocal
from app.auth_dependency import get_current_user


router = APIRouter(
    prefix="/financial-health",
    tags=["Financial Health"]
)


def clamp(value, minimum=0, maximum=100):
    return max(minimum, min(maximum, value))


def assess_cash_flow(income, expenses):
    if income <= 0:
        return None

    margin = (income - expenses) / income

    if margin >= 0.30:
        return 25
    if margin >= 0.20:
        return 22
    if margin >= 0.10:
        return 19
    if margin >= 0:
        return 15
    if margin >= -0.10:
        return 8
    return 0


def assess_debt(total_liabilities, overdue_liabilities, monthly_income):
    if total_liabilities <= 0:
        return None

    if monthly_income <= 0:
        return None

    exposure = total_liabilities / monthly_income

    if exposure <= 1:
        score = 25
    elif exposure <= 3:
        score = 20
    elif exposure <= 6:
        score = 14
    elif exposure <= 12:
        score = 7
    else:
        score = 2

    overdue_ratio = overdue_liabilities / total_liabilities

    score -= min(10, overdue_ratio * 15)

    return round(clamp(score, 0, 25), 1)


def assess_savings(contributions, income):
    if income <= 0:
        return None

    savings_rate = contributions / income

    if savings_rate >= 0.20:
        return 20
    if savings_rate >= 0.15:
        return 17
    if savings_rate >= 0.10:
        return 14
    if savings_rate >= 0.05:
        return 10
    if savings_rate > 0:
        return 6
    return 0


def assess_spending_discipline(db, user_id, start_date, end_date):
    rows = db.execute(text("""
        SELECT
            b.budget_amount,
            COALESCE(SUM(t.amount), 0) AS actual_spending
        FROM budgets b
        LEFT JOIN transactions t
            ON t.user_id = b.user_id
            AND t.category_id = b.category_id
            AND DATE_TRUNC('month', t.transaction_date)
                = DATE_TRUNC('month', b.budget_month)
            AND t.transaction_date BETWEEN :start_date AND :end_date
            AND LOWER(t.transaction_type) = 'expense'
            AND COALESCE(t.is_debt_related, FALSE) = FALSE
        WHERE b.user_id = :user_id
          AND b.budget_month >= DATE_TRUNC('month', CAST(:start_date AS DATE))
          AND b.budget_month <= DATE_TRUNC('month', CAST(:end_date AS DATE))
        GROUP BY b.id, b.budget_amount
    """), {
        "user_id": user_id,
        "start_date": start_date,
        "end_date": end_date,
    }).mappings().all()

    if not rows:
        return None, 0

    points = 0

    for row in rows:
        budget = float(row["budget_amount"] or 0)
        actual = float(row["actual_spending"] or 0)

        if budget <= 0:
            continue

        if actual <= budget:
            points += 1
        elif actual <= budget * 1.10:
            points += 0.5

    valid_budgets = sum(
        1 for row in rows
        if float(row["budget_amount"] or 0) > 0
    )

    if valid_budgets == 0:
        return None, 0

    score = (points / valid_budgets) * 15

    return round(score, 1), valid_budgets


def assess_repayments(db, user_id, start_date):
    result = db.execute(text("""
        SELECT
            COUNT(*) AS repayment_count,
            COUNT(DISTINCT DATE_TRUNC('month', repayment_date)) AS active_months,
            COALESCE(SUM(principal_amount), 0) AS principal_repaid
        FROM debt_repayments
        WHERE user_id = :user_id
          AND repayment_date >= :start_date
          AND repayment_date <= CURRENT_DATE
    """), {
        "user_id": user_id,
        "start_date": start_date,
    }).mappings().one()

    repayment_count = int(result["repayment_count"] or 0)

    if repayment_count == 0:
        return None, 0

    active_months = int(result["active_months"] or 0)

    score = min(active_months / 3, 1) * 15

    return round(score, 1), repayment_count


@router.get("/score")
def financial_health_score(
    current_user=Depends(get_current_user)
):
    db = SessionLocal()

    try:
        user_id = current_user["id"]

        end_date = date.today()
        start_date = end_date - timedelta(days=89)

        params = {
            "user_id": user_id,
            "start_date": start_date,
            "end_date": end_date,
        }

        # Income recorded during the assessment period.
        income = float(db.execute(text("""
            SELECT COALESCE(SUM(amount), 0)
            FROM income
            WHERE user_id = :user_id
              AND income_date BETWEEN :start_date AND :end_date
              AND COALESCE(is_debt_related, FALSE) = FALSE
        """), params).scalar() or 0)

        # Ordinary expenditure only.
        expenses = float(db.execute(text("""
            SELECT COALESCE(SUM(amount), 0)
            FROM transactions
            WHERE user_id = :user_id
              AND transaction_date BETWEEN :start_date AND :end_date
              AND LOWER(transaction_type) = 'expense'
              AND COALESCE(is_debt_related, FALSE) = FALSE
        """), params).scalar() or 0)

        # Current liabilities and overdue liabilities.
        debt = db.execute(text("""
            SELECT
                COALESCE(SUM(
                    CASE
                        WHEN direction = 'owed_by_me'
                        THEN outstanding_balance
                        ELSE 0
                    END
                ), 0) AS liabilities,

                COALESCE(SUM(
                    CASE
                        WHEN direction = 'owed_by_me'
                         AND due_date < CURRENT_DATE
                         AND outstanding_balance > 0
                        THEN outstanding_balance
                        ELSE 0
                    END
                ), 0) AS overdue
            FROM debts
            WHERE user_id = :user_id
        """), {"user_id": user_id}).mappings().one()

        liabilities = float(debt["liabilities"] or 0)
        overdue = float(debt["overdue"] or 0)

        # Savings contributions during the assessment period.
        savings = float(db.execute(text("""
            SELECT COALESCE(SUM(amount), 0)
            FROM savings_contributions
            WHERE user_id = :user_id
              AND contribution_date BETWEEN :start_date AND :end_date
        """), params).scalar() or 0)

        goals_count = int(db.execute(text("""
            SELECT COUNT(*)
            FROM savings_goals
            WHERE user_id = :user_id
        """), {"user_id": user_id}).scalar() or 0)

        # Component assessments.
        cash_score = assess_cash_flow(income, expenses)

        monthly_income = income / 3

        debt_score = assess_debt(
            liabilities,
            overdue,
            monthly_income
        )

        savings_score = (
            assess_savings(savings, income)
            if goals_count > 0
            else None
        )

        spending_score, budget_count = assess_spending_discipline(
            db, user_id, start_date, end_date
        )

        repayment_score, repayment_count = assess_repayments(
            db, user_id, start_date
        )

        components = {
            "cash_flow": {
                "name": "Cash-flow resilience",
                "weight": 25,
                "score": cash_score,
                "income": round(income, 2),
                "expenses": round(expenses, 2),
            },
            "debt_management": {
                "name": "Debt management",
                "weight": 25,
                "score": debt_score,
                "liabilities": round(liabilities, 2),
                "overdue_liabilities": round(overdue, 2),
            },
            "savings": {
                "name": "Savings performance",
                "weight": 20,
                "score": savings_score,
                "contributions": round(savings, 2),
                "goals_count": goals_count,
            },
            "spending_discipline": {
                "name": "Spending discipline",
                "weight": 15,
                "score": spending_score,
                "budgets_assessed": budget_count,
            },
            "repayment_behaviour": {
                "name": "Repayment behaviour",
                "weight": 15,
                "score": repayment_score,
                "repayments_recorded": repayment_count,
            },
        }

        # Missing assessments do not automatically reduce the score.
        available_weight = sum(
            item["weight"]
            for item in components.values()
            if item["score"] is not None
        )

        earned_points = sum(
            item["score"]
            for item in components.values()
            if item["score"] is not None
        )

        # Require sufficient assessment coverage before assigning a rating.
        minimum_coverage = 50

        if available_weight >= minimum_coverage:
            final_score = round(
                (earned_points / available_weight) * 100
            )
        else:
            final_score = None

        if final_score is None:
            rating = "Insufficient data"
        elif final_score >= 80:
            rating = "Excellent"
        elif final_score >= 65:
            rating = "Good"
        elif final_score >= 50:
            rating = "Fair"
        elif final_score >= 35:
            rating = "Needs improvement"
        else:
            rating = "Financially vulnerable"

        recommendations = []

        if cash_score is not None and cash_score < 20:
            recommendations.append(
                "Improve cash-flow resilience by increasing income, "
                "reducing ordinary expenditure, or both."
            )

        if debt_score is not None and debt_score < 20:
            recommendations.append(
                "Reduce outstanding borrowing and prioritise overdue "
                "liabilities."
            )

        if savings_score is not None and savings_score < 14:
            recommendations.append(
                "Increase regular savings contributions relative "
                "to income."
            )

        if spending_score is not None and spending_score < 12:
            recommendations.append(
                "Review overspending against your recorded budgets."
            )

        if repayment_score is not None and repayment_score < 12:
            recommendations.append(
                "Build a more consistent debt repayment routine."
            )

        if len(recommendations) < 3:
            recommendations.append(
                "Continue recording income, expenses, savings "
                "and repayments to improve assessment coverage."
            )

        return {
            "score": final_score,
            "rating": rating,
            "assessment_period_days": 90,
            "period_start": start_date.isoformat(),
            "period_end": end_date.isoformat(),
            "available_weight": available_weight,
            "data_coverage_percent": round(
                (available_weight / 100) * 100
            ),
            "components": components,
            "recommendations": recommendations[:3],
            "disclaimer": (
                "This is a financial wellness indicator based on "
                "recorded activity. It is not a credit score or "
                "a lending decision."
            ),
        }

    finally:
        db.close()
