import { useEffect, useState } from "react";

export default function SalaryForecast({
  availableCash,
  averageDailySpending,
  selectedMonth,
  totalLiabilities = 0,
  overdueLiabilities = 0,
  upcomingDebt = 0,
}) {
  const [payday, setPayday] = useState(
    () => localStorage.getItem("othru_next_payday") || ""
  );

  const [salary, setSalary] = useState(
    () => localStorage.getItem("othru_expected_salary") || ""
  );

  useEffect(() => {
    localStorage.setItem("othru_next_payday", payday);
  }, [payday]);

  useEffect(() => {
    localStorage.setItem("othru_expected_salary", salary);
  }, [salary]);

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  const todayString = [
    today.getFullYear(),
    String(today.getMonth() + 1).padStart(2, "0"),
    String(today.getDate()).padStart(2, "0"),
  ].join("-");

  const currentMonth = todayString.slice(0, 7);
  const isCurrentMonth = selectedMonth === currentMonth;

  const paydayDate = payday ? new Date(`${payday}T00:00:00`) : null;
  const validPayday =
    paydayDate && !Number.isNaN(paydayDate.getTime());

  const daysUntilPayday = validPayday
    ? Math.max(
        0,
        Math.ceil((paydayDate.getTime() - today.getTime()) / 86400000)
      )
    : 0;

  const dailySpending = Math.max(0, Number(averageDailySpending || 0));
  const cash = Number(availableCash || 0);
  const expectedSalary = Number(salary || 0);

  const liabilities = Math.max(0, Number(totalLiabilities || 0));
  const overdue = Math.max(0, Number(overdueLiabilities || 0));
  const upcoming = Math.max(0, Number(upcomingDebt || 0));

  const debtCommitments = overdue + upcoming;
  const debtToCashRatio =
    cash > 0 ? (liabilities / cash) * 100 : null;

  const expectedSpending = dailySpending * daysUntilPayday;
  const cashBeforeSalary = cash - expectedSpending;
  const cashAfterSalary = cashBeforeSalary + expectedSalary;

  const cashAfterDebtCommitments =
    cashAfterSalary - debtCommitments;

  const sevenDayBuffer = dailySpending * 7;

  const validSettings =
    validPayday &&
    payday >= todayString &&
    salary.trim() !== "" &&
    Number.isFinite(expectedSalary) &&
    expectedSalary >= 0;

  let affordabilityStatus = "Awaiting forecast";
  let affordabilityColor = "#64748b";
  let affordabilityBackground = "#f8fafc";

  if (isCurrentMonth && validSettings) {
    if (cashAfterDebtCommitments < 0) {
      affordabilityStatus = "High Risk";
      affordabilityColor = "#991b1b";
      affordabilityBackground = "#fef2f2";
    } else if (cashAfterDebtCommitments < sevenDayBuffer) {
      affordabilityStatus = "Caution";
      affordabilityColor = "#92400e";
      affordabilityBackground = "#fffbeb";
    } else {
      affordabilityStatus = "Comfortable";
      affordabilityColor = "#166534";
      affordabilityBackground = "#f0fdf4";
    }
  }

  const formatMoney = (value) =>
    new Intl.NumberFormat("en-KE", {
      style: "currency",
      currency: "KES",
      maximumFractionDigits: 0,
    }).format(value);

  const cardStyle = {
    padding: "16px",
    border: "1px solid #e2e8f0",
    borderRadius: "10px",
    background: "#fff",
  };

  return (
    <div
      style={{
        marginTop: "24px",
        padding: "22px",
        border: "1px solid #e2e8f0",
        borderRadius: "14px",
        background: "#fff",
      }}
    >
      <div style={{ marginBottom: "18px" }}>
        <h2 style={{ margin: "0 0 6px" }}>Salary-to-Salary Forecast</h2>
        <p style={{ margin: 0, color: "#64748b" }}>
          Estimate how your money will last until your next payday.
        </p>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))",
          gap: "16px",
          marginBottom: "20px",
        }}
      >
        <label style={{ display: "grid", gap: "7px" }}>
          <span style={{ fontWeight: 600 }}>Expected net salary (KES)</span>
          <input
            type="number"
            min="0"
            step="0.01"
            value={salary}
            onChange={(event) => setSalary(event.target.value)}
            placeholder="e.g. 80000"
            style={{
              width: "100%",
              padding: "12px",
              border: "1px solid #cbd5e1",
              borderRadius: "8px",
            }}
          />
        </label>

        <label style={{ display: "grid", gap: "7px" }}>
          <span style={{ fontWeight: 600 }}>Next payday</span>
          <input
            type="date"
            min={todayString}
            value={payday}
            onChange={(event) => setPayday(event.target.value)}
            style={{
              width: "100%",
              padding: "12px",
              border: "1px solid #cbd5e1",
              borderRadius: "8px",
            }}
          />
        </label>
      </div>

      <div style={{ marginBottom: "22px" }}>
        <h3 style={{ marginBottom: "12px" }}>Debt Affordability Analysis</h3>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
            gap: "12px",
          }}
        >
          <div className="summary-card">
            <span>Total Outstanding Debt</span>
            <strong>{formatMoney(liabilities)}</strong>
          </div>

          <div className="summary-card">
            <span>Debt as % of Current Cash</span>
            <strong>
              {debtToCashRatio === null
                ? "Unavailable"
                : `${debtToCashRatio.toFixed(1)}%`}
            </strong>
          </div>

          <div className="summary-card">
            <span>Immediate Debt Commitments</span>
            <strong>{formatMoney(debtCommitments)}</strong>
            <small>Overdue plus debt due within 30 days.</small>
          </div>

          <div className="summary-card">
            <span>Overdue Debt</span>
            <strong>{formatMoney(overdue)}</strong>
          </div>
        </div>
      </div>

      {!isCurrentMonth ? (
        <div style={{ ...cardStyle, background: "#fff7ed", color: "#9a3412" }}>
          Select the current month in Financial Intelligence to use its
          cash-flow figures for this forecast.
        </div>
      ) : !validSettings ? (
        <div style={{ ...cardStyle, background: "#f8fafc", color: "#64748b" }}>
          Enter your expected net salary and next payday to generate your
          affordability forecast.
        </div>
      ) : (
        <>
          <div style={{ ...cardStyle, background: "#f1f5f9", marginBottom: 16 }}>
            <span style={{ color: "#64748b", fontSize: 13 }}>
              Time until payday
            </span>
            <div style={{ fontSize: 25, fontWeight: 700 }}>
              {daysUntilPayday === 0
                ? "Payday is today"
                : `${daysUntilPayday} days`}
            </div>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))",
              gap: "12px",
            }}
          >
            <div className="summary-card">
              <span>Current Adjusted Cash</span>
              <strong>{formatMoney(cash)}</strong>
            </div>

            <div className="summary-card">
              <span>Estimated Spending Before Payday</span>
              <strong>{formatMoney(expectedSpending)}</strong>
            </div>

            <div className="summary-card">
              <span>Projected Cash Before Salary</span>
              <strong>{formatMoney(cashBeforeSalary)}</strong>
            </div>

            <div className="summary-card">
              <span>Projected Cash After Salary</span>
              <strong>{formatMoney(cashAfterSalary)}</strong>
            </div>

            <div className="summary-card">
              <span>Projected Cash After Debt Commitments</span>
              <strong>{formatMoney(cashAfterDebtCommitments)}</strong>
            </div>
          </div>

          <div
            style={{
              marginTop: 18,
              padding: 16,
              borderRadius: 10,
              background: affordabilityBackground,
              color: affordabilityColor,
              border: `1px solid ${affordabilityColor}40`,
            }}
          >
            <strong>Affordability: {affordabilityStatus}</strong>
            <p style={{ margin: "6px 0 0" }}>
              {cashAfterDebtCommitments < 0
                ? `Your projected cash could fall short by ${formatMoney(Math.abs(cashAfterDebtCommitments))} after accounting for identified debt commitments.`
                : cashAfterDebtCommitments < sevenDayBuffer
                  ? "Your projected cash remains positive, but may not provide a seven-day spending buffer after identified debt commitments."
                  : "Your projected cash covers identified debt commitments and retains at least a seven-day average-spending buffer."}
            </p>
          </div>

          <p style={{ marginTop: 14, color: "#64748b", fontSize: 12 }}>
            This is a conservative scenario assuming all overdue debt and
            outstanding debt due within 30 days are paid. It uses your
            expected salary, not confirmed income. It does not include
            unrecorded expenses, future bills or repayment instalment schedules.
          </p>
        </>
      )}
    </div>
  );
}