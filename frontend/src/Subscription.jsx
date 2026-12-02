import { useEffect, useState } from "react";

export default function Subscription({ apiBase, token }) {
  const [plans, setPlans] = useState([]);
  const [subscription, setSubscription] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;

    async function loadSubscription() {
      setLoading(true);
      setError("");

      try {
        const headers = {
          Authorization: `Bearer ${token}`,
        };

        const [plansResponse, subscriptionResponse] = await Promise.all([
          fetch(`${apiBase}/subscriptions/plans`),
          fetch(`${apiBase}/subscriptions/me`, { headers }),
        ]);

        if (!plansResponse.ok) {
          throw new Error("Unable to load subscription plans.");
        }

        if (!subscriptionResponse.ok) {
          throw new Error("Unable to load your subscription details.");
        }

        const plansData = await plansResponse.json();
        const subscriptionData = await subscriptionResponse.json();

        if (!cancelled) {
          setPlans(plansData.plans || []);
          setSubscription(subscriptionData);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err.message || "Unable to load subscription information.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    if (token) {
      loadSubscription();
    }

    return () => {
      cancelled = true;
    };
  }, [apiBase, token]);

  const currentPlan = subscription?.plan?.code || "free";

  const formatPrice = (amount) =>
    `KES ${Number(amount || 0).toLocaleString("en-KE")}`;

  const formatDate = (value) => {
    if (!value) return "Not applicable";

    const date = new Date(value);

    if (Number.isNaN(date.getTime())) return "Not available";

    return date.toLocaleDateString("en-KE", {
      day: "numeric",
      month: "short",
      year: "numeric",
    });
  };

  if (loading) {
    return (
      <section className="subscription-page">
        <div className="subscription-header">
          <h2>My Subscription</h2>
          <p>Loading your subscription information...</p>
        </div>
      </section>
    );
  }

  if (error) {
    return (
      <section className="subscription-page">
        <div className="subscription-header">
          <h2>My Subscription</h2>
          <div className="subscription-error" role="alert">
            {error}
          </div>
        </div>
      </section>
    );
  }

  return (
    <section className="subscription-page">
      <div className="subscription-header">
        <span className="subscription-eyebrow">OTHRU MEMBERSHIP</span>
        <h2>Choose how you manage your money.</h2>
        <p>
          Start with the essentials or unlock more powerful financial
          reporting and insights with OTHRU Plus.
        </p>
      </div>

      <div className="subscription-current">
        <div>
          <span className="subscription-label">YOUR CURRENT PLAN</span>
          <h3>{subscription?.plan?.name || "Free"}</h3>
          <p>
            Status:{" "}
            <strong className="subscription-status">
              {subscription?.status || "active"}
            </strong>
          </p>
        </div>

        <div className="subscription-current-details">
          <span>Billing cycle</span>
          <strong>
            {subscription?.billing_cycle || "No active billing cycle"}
          </strong>

          <span>Expiry date</span>
          <strong>{formatDate(subscription?.expires_at)}</strong>
        </div>
      </div>

      <div className="subscription-plan-grid">
        {plans.map((plan) => {
          const isCurrent = plan.code === currentPlan;
          const isPlus = plan.code === "plus";

          return (
            <article
              key={plan.code}
              className={`subscription-plan-card ${
                isPlus ? "subscription-plan-featured" : ""
              }`}
            >
              {isPlus && (
                <span className="subscription-popular">
                  MORE FINANCIAL INSIGHT
                </span>
              )}

              <h3>{plan.name}</h3>

              <p className="subscription-plan-description">
                {isPlus
                  ? "For users who want deeper financial understanding and reporting."
                  : "Everything you need to manage your everyday finances."}
              </p>

              <div className="subscription-price">
                <strong>{formatPrice(plan.monthly_price)}</strong>
                <span>/ month</span>
              </div>

              {isPlus && (
                <div className="subscription-annual-price">
                  {formatPrice(plan.annual_price)} / year
                  <span> — save compared with monthly billing</span>
                </div>
              )}

              {!isPlus && (
                <div className="subscription-annual-price">
                  Always free
                </div>
              )}

              <div className="subscription-divider" />

              <h4>Included features</h4>

              <ul className="subscription-feature-list">
                {(plan.features || []).map((feature) => {
                  const labels = {
                    core_finance: "Core financial dashboard",
                    transactions: "Income and expense tracking",
                    budgets: "Budget management",
                    savings: "Savings goals",
                    recurring_bills: "Recurring bills",
                    debt_management: "Debt management",
                    financial_health_score: "Financial Health Score",
                    advanced_reports: "Advanced financial reports",
                    advanced_insights: "Advanced financial insights",
                  };

                  return (
                    <li key={feature}>
                      <span aria-hidden="true">✓</span>
                      {labels[feature] || feature.replaceAll("_", " ")}
                    </li>
                  );
                })}
              </ul>

              {isCurrent ? (
                <button
                  type="button"
                  className="subscription-action subscription-current-button"
                  disabled
                >
                  Your current plan
                </button>
              ) : isPlus ? (
                <button
                  type="button"
                  className="subscription-action subscription-upgrade-button"
                  disabled
                  title="Payment integration is not yet available."
                >
                  Upgrade — coming soon
                </button>
              ) : (
                <button
                  type="button"
                  className="subscription-action subscription-current-button"
                  disabled
                >
                  Available plan
                </button>
              )}
            </article>
          );
        })}
      </div>

      <div className="subscription-note">
        <strong>Coming next: secure payments.</strong>
        <p>
          M-Pesa and Google Play payment options will be introduced after
          payment verification is implemented. No payment will be taken
          through this screen.
        </p>
      </div>
    </section>
  );
}
