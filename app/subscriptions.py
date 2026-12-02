from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import text

from app.database import engine, SessionLocal
from app.auth_dependency import get_current_user


router = APIRouter(
    prefix="/subscriptions",
    tags=["Subscriptions"]
)


# Central plan catalogue. Prices can be adjusted here later.
PLANS = {
    "free": {
        "code": "free",
        "name": "Free",
        "monthly_price": 0,
        "annual_price": 0,
        "currency": "KES",
        "features": [
            "core_finance",
            "transactions",
            "budgets",
            "savings",
            "recurring_bills",
            "debt_management",
            "financial_health_score",
        ],
    },
    "plus": {
        "code": "plus",
        "name": "Plus",
        "monthly_price": 199,
        "annual_price": 1990,
        "currency": "KES",
        "features": [
            "core_finance",
            "transactions",
            "budgets",
            "savings",
            "recurring_bills",
            "debt_management",
            "financial_health_score",
            "advanced_reports",
            "advanced_insights",
        ],
    },
}


def initialize_subscription_schema():
    with engine.begin() as connection:
        connection.execute(text("""
            CREATE TABLE IF NOT EXISTS user_subscriptions (
                id BIGSERIAL PRIMARY KEY,
                user_id INTEGER NOT NULL UNIQUE
                    REFERENCES users(id) ON DELETE CASCADE,
                plan_code VARCHAR(30) NOT NULL DEFAULT 'plus',
                status VARCHAR(30) NOT NULL DEFAULT 'active',
                billing_cycle VARCHAR(20),
                started_at TIMESTAMPTZ,
                expires_at TIMESTAMPTZ,
                auto_renew BOOLEAN NOT NULL DEFAULT FALSE,
                provider VARCHAR(30),
                provider_subscription_id VARCHAR(255),
                created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
        """))

        connection.execute(text("""
            CREATE INDEX IF NOT EXISTS
            ix_user_subscriptions_user_id
            ON user_subscriptions(user_id)
        """))


@router.on_event("startup")
def subscription_startup():
    initialize_subscription_schema()


def get_effective_subscription(user_id: int):
    with SessionLocal() as db:
        row = db.execute(
            text("""
                SELECT plan_code, status, billing_cycle,
                       started_at, expires_at, auto_renew
                FROM user_subscriptions
                WHERE user_id = :user_id
                LIMIT 1
            """),
            {"user_id": user_id},
        ).mappings().first()

    if not row:
        return {
            "plan": PLANS["free"],
            "status": "active",
            "billing_cycle": None,
            "started_at": None,
            "expires_at": None,
            "auto_renew": False,
        }

    plan_code = row["plan_code"]
    status = row["status"]
    expires_at = row["expires_at"]

    expired = False

    if expires_at:
        comparison_time = expires_at

        if comparison_time.tzinfo is None:
            comparison_time = comparison_time.replace(tzinfo=timezone.utc)

        expired = comparison_time <= datetime.now(timezone.utc)

    if expired:
        status = "expired"

    if status != "active" or expired or plan_code not in PLANS:
        effective_plan = PLANS["free"]
    else:
        effective_plan = PLANS[plan_code]

    return {
        "plan": effective_plan,
        "status": status,
        "billing_cycle": row["billing_cycle"],
        "started_at": row["started_at"],
        "expires_at": expires_at,
        "auto_renew": row["auto_renew"],
    }


@router.get("/plans")
def get_subscription_plans():
    return {
        "currency": "KES",
        "plans": list(PLANS.values()),
    }


@router.get("/me")
def get_my_subscription(
    current_user=Depends(get_current_user),
):
    subscription = get_effective_subscription(current_user["id"])

    return {
        "user_id": current_user["id"],
        "plan": subscription["plan"],
        "status": subscription["status"],
        "billing_cycle": subscription["billing_cycle"],
        "started_at": subscription["started_at"],
        "expires_at": subscription["expires_at"],
        "auto_renew": subscription["auto_renew"],
    }


def require_feature(feature_code: str):
    """
    Reusable dependency for premium-only endpoints.

    Example:
        Depends(require_feature("advanced_reports"))
    """

    def feature_dependency(
        current_user=Depends(get_current_user),
    ):
        subscription = get_effective_subscription(current_user["id"])
        available_features = subscription["plan"]["features"]

        if feature_code not in available_features:
            raise HTTPException(
                status_code=403,
                detail={
                    "message": "This feature requires an OTHRU Plus subscription.",
                    "required_plan": "plus",
                    "feature": feature_code,
                    "upgrade_prices": {
                        "monthly": 199,
                        "annual": 1990,
                        "currency": "KES",
                    },
                },
            )

        return current_user

    return feature_dependency
