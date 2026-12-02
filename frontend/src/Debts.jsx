import React, { useEffect, useState, useCallback } from "react";
import "./Debts.css";

const money = (value) =>
  new Intl.NumberFormat("en-KE", {
    style: "currency",
    currency: "KES",
    maximumFractionDigits: 2,
  }).format(Number(value || 0));

const today = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
};

const emptyDebt = {
  direction: "owed_by_me",
  counterparty: "",
  description: "",
  principal_amount: "",
  interest_rate: "",
  start_date: today(),
  due_date: "",
  notes: "",
};

export default function Debts({ apiBase, token, onSaved }) {
  const [debts, setDebts] = useState([]);
  const [summary, setSummary] = useState({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState(emptyDebt);
  const [saving, setSaving] = useState(false);
  const [repaying, setRepaying] = useState(null);
  const [repayment, setRepayment] = useState({
    amount: "",
    interest_amount: "0",
    repayment_date: today(),
    payment_method: "M-Pesa",
    transaction_code: "",
    notes: "",
  });
  const [historyDebt, setHistoryDebt] = useState(null);
  const [history, setHistory] = useState([]);
  const [filter, setFilter] = useState("all");

  const headers = {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [debtResponse, summaryResponse] = await Promise.all([
        fetch(`${apiBase}/debts`, { headers }),
        fetch(`${apiBase}/debts/summary`, { headers }),
      ]);

      if (!debtResponse.ok || !summaryResponse.ok) {
        throw new Error("Could not load debt records.");
      }

      const [debtData, summaryData] = await Promise.all([
        debtResponse.json(),
        summaryResponse.json(),
      ]);

      setDebts(debtData);
      setSummary(summaryData);
    } catch (err) {
      setError(err.message || "Unable to load debts.");
    } finally {
      setLoading(false);
    }
  }, [apiBase, token]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const notifySaved = () => {
    loadData();
    if (onSaved) onSaved();
  };

  const submitDebt = async (event) => {
    event.preventDefault();
    setSaving(true);
    setError("");
    setMessage("");

    try {
      const response = await fetch(`${apiBase}/debts`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          ...form,
          principal_amount: Number(form.principal_amount),
          interest_rate: form.interest_rate === "" ? null : Number(form.interest_rate),
          due_date: form.due_date || null,
        }),
      });

      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not save debt.");

      setForm(emptyDebt);
      setShowForm(false);
      setMessage("Debt record added successfully.");
      notifySaved();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const submitRepayment = async (event) => {
    event.preventDefault();
    if (!repaying) return;

    setSaving(true);
    setError("");
    setMessage("");

    try {
      const response = await fetch(
        `${apiBase}/debts/${repaying.id}/repayments`,
        {
          method: "POST",
          headers,
          body: JSON.stringify({
            ...repayment,
            amount: Number(repayment.amount),
            interest_amount: Number(repayment.interest_amount || 0),
            transaction_code: repayment.transaction_code.trim() || null,
          }),
        }
      );

      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not record repayment.");

      setRepaying(null);
      setRepayment({
        amount: "",
        interest_amount: "0",
        repayment_date: today(),
        payment_method: "M-Pesa",
        transaction_code: "",
        notes: "",
      });
      setMessage("Repayment recorded successfully.");
      notifySaved();
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const showHistory = async (debt) => {
    setHistoryDebt(debt);
    setHistory([]);
    try {
      const response = await fetch(
        `${apiBase}/debts/${debt.id}/repayments`,
        { headers }
      );
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not load history.");
      setHistory(data);
    } catch (err) {
      setError(err.message);
    }
  };

  const deleteDebt = async (debt) => {
    if (!window.confirm(`Delete the debt record for ${debt.counterparty}?`)) return;

    try {
      const response = await fetch(`${apiBase}/debts/${debt.id}`, {
        method: "DELETE",
        headers,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not delete debt.");
      setMessage("Debt record deleted.");
      notifySaved();
    } catch (err) {
      setError(err.message);
    }
  };

  const visibleDebts = debts.filter((debt) => {
    if (filter === "borrowed") return debt.direction === "owed_by_me";
    if (filter === "lent") return debt.direction === "owed_to_me";
    if (filter === "overdue") return debt.status === "overdue";
    if (filter === "settled") return debt.status === "settled";
    return true;
  });

  return (
    <div className="debts-page">
      <div className="debts-heading">
        <div>
          <span className="debts-eyebrow">FINANCIAL MANAGEMENT</span>
          <h2>Debt Management</h2>
          <p>Keep track of money borrowed, money lent and repayments.</p>
        </div>
        <button className="debts-primary-btn" onClick={() => {
          setError("");
          setShowForm(!showForm);
          setRepaying(null);
        }}>
          {showForm ? "Close form" : "+ Add debt"}
        </button>
      </div>

      {error && <div className="debts-alert debts-alert-error">{error}</div>}
      {message && <div className="debts-alert debts-alert-success">{message}</div>}

      <div className="debts-summary-grid">
        <div className="debts-summary-card">
          <span>Total borrowed</span>
          <strong>{money(summary.total_owed)}</strong>
          <small>Outstanding liabilities</small>
        </div>
        <div className="debts-summary-card">
          <span>Total lent</span>
          <strong>{money(summary.total_receivable)}</strong>
          <small>Money owed to you</small>
        </div>
        <div className="debts-summary-card">
          <span>Net debt position</span>
          <strong className={Number(summary.net_position || 0) >= 0 ? "debts-positive" : "debts-negative"}>
            {money(summary.net_position)}
          </strong>
          <small>Receivables less liabilities</small>
        </div>
        <div className="debts-summary-card">
          <span>Overdue records</span>
          <strong>{summary.overdue_count || 0}</strong>
          <small>Outstanding past due date</small>
        </div>
        <div className="debts-summary-card">
          <span>Overdue liabilities</span>
          <strong className="debts-negative">{money(summary.overdue_liability_amount)}</strong>
          <small>Money you owe past its due date</small>
        </div>
        <div className="debts-summary-card">
          <span>Due within 30 days</span>
          <strong>{money(summary.due_30_days_amount)}</strong>
          <small>Outstanding borrowed debt due soon</small>
        </div>
        <div className="debts-summary-card">
          <span>Upcoming obligations</span>
          <strong>{summary.due_30_days_count || 0}</strong>
          <small>Debts due within the next 30 days</small>
        </div>
      </div>

      {showForm && (
        <form className="debts-form" onSubmit={submitDebt}>
          <h3>Add a debt record</h3>
          <div className="debts-form-grid">
            <label>
              Record type
              <select value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value })}>
                <option value="owed_by_me">Money I borrowed</option>
                <option value="owed_to_me">Money I lent</option>
              </select>
            </label>
            <label>
              {form.direction === "owed_by_me" ? "Creditor's name" : "Debtor's name"}
              <input required maxLength="150" value={form.counterparty} onChange={(e) => setForm({ ...form, counterparty: e.target.value })} placeholder="Enter person's or institution's name" />
            </label>
            <label>
              Amount (KES)
              <input required type="number" min="0.01" step="0.01" value={form.principal_amount} onChange={(e) => setForm({ ...form, principal_amount: e.target.value })} placeholder="e.g. 25000" />
            </label>
            <label>
              Interest rate (% per year)
              <input type="number" min="0" max="100" step="0.01" value={form.interest_rate} onChange={(e) => setForm({ ...form, interest_rate: e.target.value })} placeholder="Optional" />
            </label>
            <label>
              Date recorded
              <input type="date" required value={form.start_date} onChange={(e) => setForm({ ...form, start_date: e.target.value })} />
            </label>
            <label>
              Due date
              <input type="date" min={form.start_date} value={form.due_date} onChange={(e) => setForm({ ...form, due_date: e.target.value })} />
            </label>
            <label className="debts-full-width">
              Description
              <input value={form.description} onChange={(e) => setForm({ ...form, description: e.target.value })} placeholder="Purpose or reason for the debt" />
            </label>
            <label className="debts-full-width">
              Notes
              <textarea rows="2" value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} placeholder="Additional details (optional)" />
            </label>
          </div>
          <div className="debts-form-actions">
            <button type="button" className="debts-secondary-btn" onClick={() => setShowForm(false)}>Cancel</button>
            <button type="submit" className="debts-primary-btn" disabled={saving}>{saving ? "Saving..." : "Save debt"}</button>
          </div>
        </form>
      )}

      {repaying && (
        <form className="debts-form" onSubmit={submitRepayment}>
          <h3>Record repayment — {repaying.counterparty}</h3>
          <p className="debts-form-hint">Outstanding principal: {money(repaying.outstanding_balance)}</p>
          <div className="debts-form-grid">
            <label>
              Total payment (KES)
              <input required type="number" min="0.01" step="0.01" value={repayment.amount} onChange={(e) => setRepayment({ ...repayment, amount: e.target.value })} />
            </label>
            <label>
              Interest component (KES)
              <input type="number" min="0" step="0.01" value={repayment.interest_amount} onChange={(e) => setRepayment({ ...repayment, interest_amount: e.target.value })} />
            </label>
            <label>
              Payment date
              <input required type="date" value={repayment.repayment_date} onChange={(e) => setRepayment({ ...repayment, repayment_date: e.target.value })} />
            </label>
            <label>
              Payment method
              <select value={repayment.payment_method} onChange={(e) => setRepayment({ ...repayment, payment_method: e.target.value })}>
                <option>M-Pesa</option>
                <option>Bank transfer</option>
                <option>Cash</option>
                <option>Other</option>
              </select>
            </label>
            <label>
              M-Pesa / bank reference
              <input value={repayment.transaction_code} onChange={(e) => setRepayment({ ...repayment, transaction_code: e.target.value })} placeholder="Optional transaction code" />
            </label>
            <label>
              Notes
              <input value={repayment.notes} onChange={(e) => setRepayment({ ...repayment, notes: e.target.value })} placeholder="Optional" />
            </label>
          </div>
          <div className="debts-form-actions">
            <button type="button" className="debts-secondary-btn" onClick={() => setRepaying(null)}>Cancel</button>
            <button type="submit" className="debts-primary-btn" disabled={saving}>{saving ? "Saving..." : "Record repayment"}</button>
          </div>
        </form>
      )}

      <div className="debts-list-panel">
        <div className="debts-list-heading">
          <div>
            <h3>Your debt records</h3>
            <p>Monitor balances and repayment progress.</p>
          </div>
          <select value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Filter debt records">
            <option value="all">All records</option>
            <option value="borrowed">Money borrowed</option>
            <option value="lent">Money lent</option>
            <option value="overdue">Overdue</option>
            <option value="settled">Settled</option>
          </select>
        </div>

        {loading ? (
          <p className="debts-empty">Loading debt records...</p>
        ) : visibleDebts.length === 0 ? (
          <div className="debts-empty">
            <strong>No debt records found</strong>
            <p>Add money borrowed or lent to start tracking your balances.</p>
          </div>
        ) : (
          <div className="debts-table-wrap">
            <table className="debts-table">
              <thead>
                <tr>
                  <th>Person / Institution</th>
                  <th>Type</th>
                  <th>Original amount</th>
                  <th>Outstanding</th>
                  <th>Due date</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {visibleDebts.map((debt) => (
                  <tr key={debt.id}>
                    <td>
                      <strong>{debt.counterparty}</strong>
                      <small>{debt.description || "—"}</small>
                    </td>
                    <td>{debt.direction === "owed_by_me" ? "Borrowed" : "Lent"}</td>
                    <td>{money(debt.principal_amount)}</td>
                    <td><strong>{money(debt.outstanding_balance)}</strong></td>
                    <td>{debt.due_date || "Not set"}</td>
                    <td><span className={`debts-status debts-status-${debt.status}`}>{debt.status}</span></td>
                    <td>
                      <div className="debts-actions">
                        {debt.status !== "settled" && (
                          <button onClick={() => {
                            setRepaying(debt);
                            setShowForm(false);
                            setError("");
                          }}>Repay</button>
                        )}
                        <button onClick={() => showHistory(debt)}>History</button>
                        <button className="debts-delete-btn" onClick={() => deleteDebt(debt)}>Delete</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {historyDebt && (
        <div className="debts-modal-backdrop" onClick={() => setHistoryDebt(null)}>
          <div className="debts-history-modal" onClick={(e) => e.stopPropagation()}>
            <div className="debts-list-heading">
              <div>
                <h3>Repayment history</h3>
                <p>{historyDebt.counterparty} · {money(historyDebt.principal_amount)} original</p>
              </div>
              <button className="debts-secondary-btn" onClick={() => setHistoryDebt(null)}>Close</button>
            </div>
            {history.length === 0 ? (
              <p className="debts-empty">No repayments recorded yet.</p>
            ) : (
              <div className="debts-history-list">
                {history.map((item) => (
                  <div className="debts-history-row" key={item.id}>
                    <div>
                      <strong>{money(item.amount)}</strong>
                      <small>{item.repayment_date} · {item.payment_method || "Not specified"}</small>
                      {item.transaction_code && <small>Reference: {item.transaction_code}</small>}
                    </div>
                    <div>
                      <span>Principal: {money(item.principal_amount)}</span>
                      <span>Interest: {money(item.interest_amount)}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
