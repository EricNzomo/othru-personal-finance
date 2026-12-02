import { useEffect, useMemo, useState } from "react";

const money = (value) =>
  new Intl.NumberFormat("en-KE", {
    style: "currency",
    currency: "KES",
    maximumFractionDigits: 0,
  }).format(Number(value || 0));

const currentMonth = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};

const sixMonthsAgo = () => {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 5);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
};

function MetricCard({ label, value, detail, negative }) {
  return (
    <div className="ar-metric">
      <span>{label}</span>
      <strong className={negative ? "ar-negative" : ""}>{value}</strong>
      {detail && <small>{detail}</small>}
    </div>
  );
}

export default function AdvancedReports({ apiBase, token, onUpgrade }) {
  const [startMonth, setStartMonth] = useState(sixMonthsAgo);
  const [endMonth, setEndMonth] = useState(currentMonth);
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(false);

  useEffect(() => {
    if (!token) return;

    const controller = new AbortController();

    async function loadReport() {
      setLoading(true);
      setError("");
      setLocked(false);
      setReport(null);

      try {
        const params = new URLSearchParams({
          start_month: startMonth,
          end_month: endMonth,
        });

        const response = await fetch(
          `${apiBase}/reports/advanced?${params.toString()}`,
          {
            headers: { Authorization: `Bearer ${token}` },
            signal: controller.signal,
          }
        );

        if (response.status === 403) {
          setLocked(true);
          return;
        }

        const data = await response.json().catch(() => ({}));

        if (!response.ok) {
          throw new Error(
            data.detail || "Unable to load advanced reports."
          );
        }

        setReport(data);
      } catch (err) {
        if (err.name !== "AbortError") {
          setError(err.message || "Unable to load reports.");
        }
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }

    loadReport();
    return () => controller.abort();
  }, [apiBase, token, startMonth, endMonth]);

  const chartMaximum = useMemo(() => {
    if (!report?.monthly_performance?.length) return 1;

    return Math.max(
      1,
      ...report.monthly_performance.flatMap((item) => [
        Number(item.income || 0),
        Number(item.expenses || 0),
      ])
    );
  }, [report]);

  function exportCsv() {
    if (!report) return;

    const rows = [
      ["MONTH", "INCOME", "EXPENSES", "NET CASH FLOW", "SAVINGS RATE"],
      ...report.monthly_performance.map((item) => [
        item.month,
        item.income,
        item.expenses,
        item.net_cash_flow,
        item.savings_rate,
      ]),
      [],
      ["CATEGORY", "SPENDING", "PERCENTAGE"],
      ...report.category_breakdown.map((item) => [
        item.category,
        item.amount,
        item.percentage,
      ]),
      [],
      ["BUDGET PERFORMANCE"],
      ["MONTH", "CATEGORY", "BUDGET", "SPENT", "REMAINING", "STATUS"],
      ...report.budget_performance.map((item) => [
        item.month,
        item.category,
        item.budget,
        item.spent,
        item.remaining,
        item.status,
      ]),
    ];

    const csv = rows
      .map((row) =>
        row
          .map((cell) => {
            const value = String(cell ?? "");
            return `"${value.replace(/"/g, '""')}"`;
          })
          .join(",")
      )
      .join("\r\n");

    const blob = new Blob([csv], {
      type: "text/csv;charset=utf-8;",
    });

    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `othru-advanced-report-${startMonth}-to-${endMonth}.csv`;
    document.body.appendChild(link);
    link.click();
    link.remove();
    URL.revokeObjectURL(url);
  }

  if (locked) {
    return (
      <div className="ar-lock">
        <div className="ar-lock-icon">✦</div>
        <span className="ar-eyebrow">OTHRU PLUS</span>
        <h2>Advanced Reports</h2>
        <p>
          Unlock detailed financial reporting, monthly comparisons,
          spending breakdowns, budget performance and transaction analysis.
        </p>

        <div className="ar-lock-features">
          <span>✓ Up to 24 months of financial history</span>
          <span>✓ Income and expenditure comparisons</span>
          <span>✓ Category spending analysis</span>
          <span>✓ Budget performance reports</span>
          <span>✓ Downloadable CSV reports</span>
        </div>

        <button
          type="button"
          className="ar-primary-button"
          onClick={onUpgrade}
        >
          Explore OTHRU Plus
        </button>

        <small>Your existing Free features remain available.</small>
      </div>
    );
  }

  return (
    <div className="advanced-reports">
      <div className="ar-heading">
        <div>
          <span className="ar-eyebrow">OTHRU PLUS</span>
          <h2>Advanced Reports</h2>
          <p>Understand your financial performance over time.</p>
        </div>

        <button
          type="button"
          className="ar-export-button"
          onClick={exportCsv}
          disabled={!report}
        >
          Export CSV
        </button>
      </div>

      <div className="ar-filters">
        <label>
          Start month
          <input
            type="month"
            value={startMonth}
            max={endMonth}
            onChange={(e) => setStartMonth(e.target.value)}
          />
        </label>

        <label>
          End month
          <input
            type="month"
            value={endMonth}
            min={startMonth}
            max={currentMonth()}
            onChange={(e) => setEndMonth(e.target.value)}
          />
        </label>
      </div>

      {loading && (
        <div className="ar-message">Preparing your financial report...</div>
      )}

      {error && (
        <div className="ar-message ar-error" role="alert">
          {error}
        </div>
      )}

      {report && (
        <>
          <div className="ar-section-heading">
            <div>
              <h3>Financial summary</h3>
              <p>
                {report.period.start_month} to {report.period.end_month}
              </p>
            </div>
            <span>{report.period.months} months</span>
          </div>

          <div className="ar-metrics">
            <MetricCard
              label="Total income"
              value={money(report.summary.total_income)}
            />
            <MetricCard
              label="Total expenses"
              value={money(report.summary.total_expenses)}
            />
            <MetricCard
              label="Net cash flow"
              value={money(report.summary.net_cash_flow)}
              negative={report.summary.net_cash_flow < 0}
            />
            <MetricCard
              label="Savings rate"
              value={`${report.summary.overall_savings_rate}%`}
            />
            <MetricCard
              label="Average monthly income"
              value={money(report.summary.average_monthly_income)}
            />
            <MetricCard
              label="Average monthly expenses"
              value={money(report.summary.average_monthly_expenses)}
            />
          </div>

          <section className="ar-panel">
            <div className="ar-section-heading">
              <div>
                <h3>Monthly financial performance</h3>
                <p>Income compared with expenditure.</p>
              </div>
            </div>

            <div className="ar-chart-legend">
              <span><i className="ar-income-dot" /> Income</span>
              <span><i className="ar-expense-dot" /> Expenses</span>
            </div>

            <div className="ar-chart">
              {report.monthly_performance.map((item) => (
                <div className="ar-chart-row" key={item.month}>
                  <span className="ar-chart-month">{item.month}</span>
                  <div className="ar-chart-bars">
                    <div
                      className="ar-bar ar-income-bar"
                      style={{
                        width: `${Math.max(0, item.income / chartMaximum * 100)}%`,
                      }}
                      title={`Income: ${money(item.income)}`}
                    />
                    <div
                      className="ar-bar ar-expense-bar"
                      style={{
                        width: `${Math.max(0, item.expenses / chartMaximum * 100)}%`,
                      }}
                      title={`Expenses: ${money(item.expenses)}`}
                    />
                  </div>
                  <strong className={item.net_cash_flow < 0 ? "ar-negative" : ""}>
                    {money(item.net_cash_flow)}
                  </strong>
                </div>
              ))}
            </div>

            <div className="ar-table-wrap">
              <table className="ar-table">
                <thead>
                  <tr>
                    <th>Month</th>
                    <th>Income</th>
                    <th>Expenses</th>
                    <th>Net cash flow</th>
                    <th>Savings rate</th>
                  </tr>
                </thead>
                <tbody>
                  {report.monthly_performance.map((item) => (
                    <tr key={item.month}>
                      <td>{item.month}</td>
                      <td>{money(item.income)}</td>
                      <td>{money(item.expenses)}</td>
                      <td className={item.net_cash_flow < 0 ? "ar-negative" : ""}>
                        {money(item.net_cash_flow)}
                      </td>
                      <td>{item.savings_rate}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>

          <div className="ar-two-column">
            <section className="ar-panel">
              <h3>Spending by category</h3>
              <p className="ar-muted">
                Distribution of recorded expenditure.
              </p>

              {report.category_breakdown.length === 0 ? (
                <p className="ar-empty">No expense records in this period.</p>
              ) : (
                report.category_breakdown.map((item) => (
                  <div className="ar-category-row" key={`${item.category_id}-${item.category}`}>
                    <div>
                      <strong>{item.category}</strong>
                      <span>{money(item.amount)} · {item.percentage}%</span>
                    </div>
                    <div className="ar-progress-track">
                      <div
                        className="ar-progress-fill"
                        style={{ width: `${Math.min(100, item.percentage)}%` }}
                      />
                    </div>
                  </div>
                ))
              )}
            </section>

            <section className="ar-panel">
              <h3>Largest expenses</h3>
              <p className="ar-muted">Your ten largest recorded expenses.</p>

              {report.largest_expenses.length === 0 ? (
                <p className="ar-empty">No expense records in this period.</p>
              ) : (
                <div className="ar-largest-list">
                  {report.largest_expenses.map((item) => (
                    <div className="ar-largest-row" key={item.id}>
                      <div>
                        <strong>{item.description || item.category}</strong>
                        <span>{item.date} · {item.category}</span>
                      </div>
                      <b>{money(item.amount)}</b>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>

          <section className="ar-panel">
            <h3>Budget performance</h3>
            <p className="ar-muted">
              Actual expenditure compared with your recorded budgets.
            </p>

            {report.budget_performance.length === 0 ? (
              <p className="ar-empty">
                No budgets were found for the selected period.
              </p>
            ) : (
              <div className="ar-table-wrap">
                <table className="ar-table">
                  <thead>
                    <tr>
                      <th>Month</th>
                      <th>Category</th>
                      <th>Budget</th>
                      <th>Spent</th>
                      <th>Remaining</th>
                      <th>Used</th>
                      <th>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.budget_performance.map((item, index) => (
                      <tr key={`${item.month}-${item.category_id}-${index}`}>
                        <td>{item.month}</td>
                        <td>{item.category}</td>
                        <td>{money(item.budget)}</td>
                        <td>{money(item.spent)}</td>
                        <td className={item.remaining < 0 ? "ar-negative" : ""}>
                          {money(item.remaining)}
                        </td>
                        <td>{item.percentage_used}%</td>
                        <td>
                          <span className={`ar-status ${item.status === "Over Budget" ? "over" : ""}`}>
                            {item.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <p className="ar-disclaimer">
            Reports are calculated from transactions, income and budgets
            recorded in OTHRU. Unrecorded financial activity is not included.
            Debt-related movements are excluded from ordinary income and
            expenditure totals.
          </p>
        </>
      )}
    </div>
  );
}
