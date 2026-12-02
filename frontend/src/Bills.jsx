import { useEffect, useState } from "react";
import { syncBillNotifications } from "./billNotifications";

export default function Bills({
  apiBase,
  token,
  categories,
  onSaved,
  showMessage,
  showError,
}) {
  const emptyForm = {
    name: "",
    amount: "",
    category_id: "",
    frequency: "monthly",
    next_due_date: new Date().toLocaleDateString("en-CA"),
    notes: "",
    email_reminders_enabled: true,
    phone_reminders_enabled: true,
  };

  const [bills, setBills] = useState([]);
  const [history, setHistory] = useState([]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [editingId, setEditingId] = useState(null);
  const [historyLoading, setHistoryLoading] = useState(false);
  const [form, setForm] = useState(emptyForm);

  const headers = {
    Authorization: `Bearer ${token}`,
    "Content-Type": "application/json",
  };

  const expenseCategories = categories.filter(
    (category) => category.type === "expense"
  );

  async function loadBills() {
    try {
      setLoading(true);

      const response = await fetch(`${apiBase}/bills`, { headers });
      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to load bills.");
      }

      const activeBills = data.filter((bill) => bill.is_active);
      setBills(activeBills);

      try {
        const result = await syncBillNotifications(activeBills);

        if (result.permissionDenied) {
          console.warn("OTHRU notification permission was not granted.");
        }
      } catch (notificationError) {
        console.error("Bill notification scheduling failed:", notificationError);
      }
    } catch (error) {
      showError(error.message);
    } finally {
      setLoading(false);
    }
  }

  async function loadHistory() {
    try {
      setHistoryLoading(true);

      const response = await fetch(
        `${apiBase}/bills/payments/history`,
        { headers }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to load payment history.");
      }

      setHistory(data);
    } catch (error) {
      showError(error.message);
    } finally {
      setHistoryLoading(false);
    }
  }

  useEffect(() => {
    if (token) {
      loadBills();
      loadHistory();
    }
  }, [token]);

  function updateField(event) {
    const { name, value, type, checked } = event.target;

    setForm((previous) => ({
      ...previous,
      [name]: type === "checkbox" ? checked : value,
    }));
  }

  function startEditing(bill) {
    setEditingId(bill.id);

    setForm({
      name: bill.name,
      amount: bill.amount,
      category_id: String(bill.category_id),
      frequency: bill.frequency,
      next_due_date: String(bill.next_due_date).slice(0, 10),
      notes: bill.notes || "",
      email_reminders_enabled: bill.email_reminders_enabled !== false,
      phone_reminders_enabled: bill.phone_reminders_enabled !== false,
    });

    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function cancelEditing() {
    setEditingId(null);
    setForm(emptyForm);
  }

  async function saveBill(event) {
    event.preventDefault();
    setSaving(true);

    try {
      const payload = {
        ...form,
        amount: Number(form.amount),
        category_id: Number(form.category_id),
      };

      const url = editingId
        ? `${apiBase}/bills/${editingId}`
        : `${apiBase}/bills`;

      const response = await fetch(url, {
        method: editingId ? "PUT" : "POST",
        headers,
        body: JSON.stringify(payload),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to save bill.");
      }

      showMessage(editingId ? "Bill updated." : "Bill created.");

      cancelEditing();
      await loadBills();
    } catch (error) {
      showError(error.message);
    } finally {
      setSaving(false);
    }
  }

  async function payBill(bill) {
    if (!window.confirm(
      `Record KES ${Number(bill.amount).toLocaleString()} as paid for ${bill.name}? This creates an expense transaction.`
    )) return;

    try {
      const response = await fetch(
        `${apiBase}/bills/${bill.id}/pay`,
        {
          method: "POST",
          headers,
          body: JSON.stringify({
            payment_date: new Date().toLocaleDateString("en-CA"),
          }),
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to record payment.");
      }

      showMessage("Payment recorded and expense transaction created.");

      await Promise.all([
        loadBills(),
        loadHistory(),
        onSaved(),
      ]);
    } catch (error) {
      showError(error.message);
    }
  }

  async function deleteBill(bill) {
    if (!window.confirm(
      `Archive "${bill.name}"? Its payment history will be preserved.`
    )) return;

    try {
      const response = await fetch(`${apiBase}/bills/${bill.id}`, {
        method: "DELETE",
        headers,
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to archive bill.");
      }

      showMessage("Bill archived. Payment history preserved.");

      if (editingId === bill.id) cancelEditing();

      await loadBills();
    } catch (error) {
      showError(error.message);
    }
  }

  async function updateReminderPreference(bill, field, value) {
    try {
      const updated = {
        email_reminders_enabled: bill.email_reminders_enabled !== false,
        phone_reminders_enabled: bill.phone_reminders_enabled !== false,
        [field]: value,
      };

      const response = await fetch(
        `${apiBase}/bills/${bill.id}/reminders`,
        {
          method: "PATCH",
          headers,
          body: JSON.stringify(updated),
        }
      );

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Unable to update reminder settings.");
      }

      showMessage("Reminder preferences updated.");
      await loadBills();
    } catch (error) {
      showError(error.message);
    }
  }

  const activeBills = bills.filter((bill) => bill.is_active);
  const overdueBills = activeBills.filter((bill) => bill.status === "overdue");
  const upcomingBills = activeBills.filter((bill) => bill.status === "upcoming");

  const totalMonthly = activeBills.reduce((total, bill) => {
    const amount = Number(bill.amount);

    const monthly = {
      weekly: amount * 52 / 12,
      monthly: amount,
      quarterly: amount / 3,
      annually: amount / 12,
    };

    return total + (monthly[bill.frequency] || 0);
  }, 0);

  function categoryName(id) {
    return categories.find((category) => category.id === id)?.name || "Expense";
  }

  function formatDate(value) {
    if (!value) return "—";

    return new Date(`${String(value).slice(0, 10)}T00:00:00`).toLocaleDateString(
      "en-KE",
      { day: "numeric", month: "short", year: "numeric" }
    );
  }

  function money(value) {
    return Number(value || 0).toLocaleString("en-KE", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  return (
    <div className="bills-page">
      <div className="panel-header">
        <div>
          <h2>Recurring Bills</h2>
          <p>Manage regular payments, reminders and payment history.</p>
        </div>
      </div>

      <div className="bills-summary">
        <div className="summary-card">
          <span>Estimated monthly bills</span>
          <strong>KES {money(totalMonthly)}</strong>
        </div>

        <div className="summary-card">
          <span>Upcoming</span>
          <strong>{upcomingBills.length}</strong>
        </div>

        <div className="summary-card">
          <span>Overdue</span>
          <strong>{overdueBills.length}</strong>
        </div>
      </div>

      <div className="panel bills-form-panel">
        <h3>{editingId ? "Edit bill" : "Add a recurring bill"}</h3>

        <form onSubmit={saveBill} className="bills-form">
          <label>
            Bill name
            <input
              name="name"
              value={form.name}
              onChange={updateField}
              placeholder="e.g. Rent, Internet, Electricity"
              maxLength="150"
              required
            />
          </label>

          <label>
            Amount (KES)
            <input
              name="amount"
              type="number"
              min="0.01"
              step="0.01"
              value={form.amount}
              onChange={updateField}
              required
            />
          </label>

          <label>
            Expense category
            <select
              name="category_id"
              value={form.category_id}
              onChange={updateField}
              required
            >
              <option value="">Select category</option>
              {expenseCategories.map((category) => (
                <option key={category.id} value={category.id}>
                  {category.name}
                </option>
              ))}
            </select>
          </label>

          <label>
            Frequency
            <select
              name="frequency"
              value={form.frequency}
              onChange={updateField}
            >
              <option value="weekly">Weekly</option>
              <option value="monthly">Monthly</option>
              <option value="quarterly">Quarterly</option>
              <option value="annually">Annually</option>
            </select>
          </label>

          <label>
            Next due date
            <input
              name="next_due_date"
              type="date"
              value={form.next_due_date}
              onChange={updateField}
              required
            />
          </label>

          <label>
            Notes (optional)
            <input
              name="notes"
              value={form.notes}
              onChange={updateField}
              placeholder="Additional details"
            />
          </label>

          <div className="bills-reminder-settings">
            <h4>Reminder preferences</h4>

            <label className="bills-reminder-option">
              <input
                type="checkbox"
                name="email_reminders_enabled"
                checked={form.email_reminders_enabled}
                onChange={updateField}
              />
              Email reminders
            </label>

            <label className="bills-reminder-option">
              <input
                type="checkbox"
                name="phone_reminders_enabled"
                checked={form.phone_reminders_enabled}
                onChange={updateField}
              />
              Phone notifications
            </label>
          </div>

          <div className="bills-form-actions">
            <button type="submit" disabled={saving}>
              {saving ? "Saving..." : editingId ? "Update bill" : "Add bill"}
            </button>

            {editingId && (
              <button
                type="button"
                className="secondary-button"
                onClick={cancelEditing}
              >
                Cancel
              </button>
            )}
          </div>
        </form>
      </div>

      <div className="panel bills-list-panel">
        <div className="panel-header">
          <div>
            <h3>Your bills</h3>
            <p>Payments are recorded as expenses when marked paid.</p>
          </div>
        </div>

        {loading ? (
          <p>Loading bills...</p>
        ) : activeBills.length === 0 ? (
          <p>You haven't added any recurring bills yet.</p>
        ) : (
          <div className="bills-list">
            {activeBills.map((bill) => (
              <article className="bill-card" key={bill.id}>
                <div className="bill-card-main">
                  <div>
                    <h4>{bill.name}</h4>
                    <p>{categoryName(bill.category_id)} · {bill.frequency}</p>
                    <p>Due: {formatDate(bill.next_due_date)}</p>
                    {bill.notes && <p>{bill.notes}</p>}
                  </div>

                  <div className="bill-card-amount">
                    <strong>KES {money(bill.amount)}</strong>
                    <span className={`bill-status ${bill.status}`}>
                      {bill.status}
                    </span>
                  </div>
                </div>

                <div className="bills-card-reminders">
                  <label className="bills-reminder-option">
                    <input
                      type="checkbox"
                      checked={bill.email_reminders_enabled !== false}
                      onChange={(event) => updateReminderPreference(
                        bill,
                        "email_reminders_enabled",
                        event.target.checked
                      )}
                    />
                    Email
                  </label>

                  <label className="bills-reminder-option">
                    <input
                      type="checkbox"
                      checked={bill.phone_reminders_enabled !== false}
                      onChange={(event) => updateReminderPreference(
                        bill,
                        "phone_reminders_enabled",
                        event.target.checked
                      )}
                    />
                    Phone
                  </label>
                </div>

                <div className="bill-actions">
                  <button type="button" onClick={() => payBill(bill)}>
                    Mark as paid
                  </button>

                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() => startEditing(bill)}
                  >
                    Edit
                  </button>

                  <button
                    type="button"
                    className="danger-button"
                    onClick={() => deleteBill(bill)}
                  >
                    Archive
                  </button>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>

      <div className="panel bills-history-panel">
        <div className="panel-header">
          <div>
            <h3>Payment history</h3>
            <p>Previously recorded recurring bill payments.</p>
          </div>
        </div>

        {historyLoading ? (
          <p>Loading payment history...</p>
        ) : history.length === 0 ? (
          <p>No recurring bill payments have been recorded yet.</p>
        ) : (
          <div className="bills-history-list">
            {history.map((payment) => (
              <article className="bill-history-card" key={payment.id}>
                <div>
                  <h4>{payment.bill_name}</h4>
                  <p>Due: {formatDate(payment.due_date)}</p>
                  <p>Paid: {formatDate(payment.payment_date)}</p>
                </div>

                <div>
                  <strong>KES {money(payment.amount)}</strong>
                  <p>Transaction #{payment.transaction_id}</p>
                </div>
              </article>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
