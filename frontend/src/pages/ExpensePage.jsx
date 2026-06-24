import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { expenseService } from "../services/expenseService";
import { Badge, Button, Card, EmptyState, LoadingState, Modal } from "../components/ui";

const EMPTY_FORM = {
  amount: "",
  category: "",
  description: "",
  expense_date: new Date().toISOString().slice(0, 10),
  currency: "INR",
};

export default function ExpensePage() {
  const { user, logout, updatePhoneNumber } = useAuth();
  const navigate = useNavigate();
  const [expenses, setExpenses] = useState([]);
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState("");
  const [summaryWarning, setSummaryWarning] = useState("");
  const [editorOpen, setEditorOpen] = useState(false);
  const [editingExpense, setEditingExpense] = useState(null);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [formError, setFormError] = useState("");
  const [phoneDraft, setPhoneDraft] = useState(user.phone_number || "");
  const [phoneSaving, setPhoneSaving] = useState(false);
  const [phoneError, setPhoneError] = useState("");
  const [phoneSuccess, setPhoneSuccess] = useState("");

  useEffect(() => {
    setPhoneDraft(user.phone_number || "");
  }, [user.phone_number]);

  useEffect(() => {
    loadDashboard();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function loadDashboard({ background = false } = {}) {
    if (background) {
      setRefreshing(true);
    } else {
      setLoading(true);
    }
    setError("");
    setSummaryWarning("");
    try {
      const [expensesResult, summaryResult] = await Promise.allSettled([
        expenseService.list(),
        expenseService.summary(),
      ]);

      if (expensesResult.status === "rejected") {
        throw expensesResult.reason;
      }

      setExpenses(expensesResult.value);
      if (summaryResult.status === "fulfilled") {
        setSummary(summaryResult.value);
      } else {
        setSummary(null);
        setSummaryWarning("Monthly summary is temporarily unavailable. Showing derived values.");
      }
    } catch (err) {
      setError(err.message || "Failed to load expense data.");
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  }

  const stats = useMemo(() => {
    const total = expenses.reduce((sum, expense) => sum + expense.amount, 0);
    const categories = new Map();
    for (const expense of expenses) {
      categories.set(expense.category, (categories.get(expense.category) || 0) + expense.amount);
    }
    const topCategory = [...categories.entries()].sort((a, b) => b[1] - a[1])[0];
    const recentCount = expenses.filter((expense) => {
      const date = new Date(expense.date);
      const cutoff = new Date();
      cutoff.setDate(cutoff.getDate() - 7);
      return date >= cutoff;
    }).length;
    return {
      total,
      topCategory,
      recentCount,
      categories,
    };
  }, [expenses]);

  const categoryData = useMemo(() => {
    const source = summary?.by_category
      ? Object.entries(summary.by_category).map(([name, amount]) => ({ name, amount: Number(amount) }))
      : [...stats.categories.entries()].map(([name, amount]) => ({ name, amount }));
    const total = source.reduce((sum, item) => sum + item.amount, 0) || 1;
    return source
      .map((item) => ({
        name: item.name,
        amount: item.amount,
        share: Math.max(8, Math.round((item.amount / total) * 100)),
      }))
      .sort((a, b) => b.amount - a.amount);
  }, [stats.categories, summary]);

  const dashboardSummary = [
    {
      label: "Total spend",
      value: summary ? formatCurrency(summary.total_amount, summary.currency) : formatCurrency(stats.total),
      caption: "Current dataset total",
      delta: `${expenses.length} items`,
    },
    {
      label: "Top category",
      value: categoryData[0]?.name || stats.topCategory?.[0] || "N/A",
      caption: categoryData[0]
        ? `${formatCurrency(categoryData[0].amount, summary?.currency || "INR")} this month`
        : "No data yet",
    },
    {
      label: "Last 7 days",
      value: String(stats.recentCount),
      caption: "Expenses recorded recently",
      deltaTone: "success",
    },
  ];

  async function openCreateExpense() {
    setEditingExpense(null);
    setForm(EMPTY_FORM);
    setFormError("");
    setEditorOpen(true);
  }

  async function openEditExpense(expense) {
    setEditingExpense(expense);
    setForm({
      amount: String(expense.amount ?? ""),
      category: expense.category ?? "",
      description: expense.note ?? "",
      expense_date: expense.date ?? new Date().toISOString().slice(0, 10),
      currency: expense.currency || "INR",
    });
    setFormError("");
    setEditorOpen(true);
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setFormError("");
    setSaving(true);
    try {
      const payload = {
        amount: form.amount,
        category: form.category.trim(),
        description: form.description.trim(),
        expense_date: form.expense_date,
        currency: form.currency,
      };
      if (editingExpense) {
        await expenseService.update(editingExpense.id, payload);
      } else {
        await expenseService.create(payload);
      }
      setEditorOpen(false);
      setEditingExpense(null);
      setForm(EMPTY_FORM);
      await loadDashboard({ background: true });
    } catch (err) {
      setFormError(err.message || "Unable to save expense.");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete(expense) {
    const confirmed = window.confirm(`Delete ${expense.category} expense for ${formatCurrency(expense.amount, expense.currency)}?`);
    if (!confirmed) {
      return;
    }
    setDeletingId(expense.id);
    try {
      await expenseService.remove(expense.id);
      await loadDashboard({ background: true });
    } catch (err) {
      setError(err.message || "Failed to delete expense.");
    } finally {
      setDeletingId(null);
    }
  }

  async function handleLogout() {
    logout();
    navigate("/", { replace: true });
  }

  async function handlePhoneSave(event) {
    event.preventDefault();
    setPhoneError("");
    setPhoneSuccess("");
    setPhoneSaving(true);
    try {
      const session = await updatePhoneNumber(phoneDraft);
      setPhoneDraft(session.user.phone_number || "");
      setPhoneSuccess("Phone number linked to this account.");
    } catch (err) {
      setPhoneError(err.message || "Unable to update phone number.");
    } finally {
      setPhoneSaving(false);
    }
  }

  return (
    <div className="page dashboard-page">
      <div className="container dashboard-container">
        <header className="dashboard-header">
          <div>
            <p className="eyebrow">Protected workspace</p>
            <h1>Expense dashboard</h1>
            <p className="muted">Signed in as {user.email}</p>
            <p className="muted">
              Linked phone: {user.phone_number || "Not set"}
            </p>
            <form className="dashboard-phone-link" onSubmit={handlePhoneSave}>
              <input
                className="input dashboard-phone-link__input"
                type="tel"
                placeholder="+12367889883"
                autoComplete="tel"
                value={phoneDraft}
                onChange={(event) => setPhoneDraft(event.target.value)}
              />
              <Button type="submit" variant="secondary" disabled={phoneSaving}>
                {phoneSaving ? "Saving..." : "Update phone"}
              </Button>
            </form>
          </div>
          <div className="dashboard-actions">
            <Badge tone="success">Session active</Badge>
            <Button variant="secondary" onClick={loadDashboard.bind(null, { background: true })} disabled={refreshing}>
              {refreshing ? "Refreshing..." : "Refresh"}
            </Button>
            <Button onClick={openCreateExpense}>Add expense</Button>
            <Button variant="ghost" onClick={handleLogout}>
              Logout
            </Button>
          </div>
        </header>

        {loading ? <LoadingState label="Loading your expenses..." /> : null}
        {error ? <div className="inline-feedback" role="alert">{error}</div> : null}
        {summaryWarning ? <div className="inline-feedback">{summaryWarning}</div> : null}
        {!loading && !error && !user.phone_number ? (
          <div className="inline-feedback" role="alert">
            Add a phone number to your account if you want voice call expenses to appear here.
          </div>
        ) : null}
        {phoneError ? <div className="inline-feedback" role="alert">{phoneError}</div> : null}
        {phoneSuccess ? <div className="inline-feedback">{phoneSuccess}</div> : null}

        {!loading && !error && expenses.length === 0 ? (
          <EmptyState
            title="No expenses yet"
            body="Add your first expense to start seeing totals and category trends."
            action={<Button onClick={openCreateExpense}>Create expense</Button>}
          />
        ) : null}

        {!loading && expenses.length > 0 ? (
          <>
            <SummaryGrid stats={dashboardSummary} />
            <div className="dashboard-grid">
              <ExpenseList
                expenses={expenses}
                onEdit={openEditExpense}
                onDelete={handleDelete}
                deletingId={deletingId}
              />
              <CategoryBreakdown categories={categoryData} />
            </div>
          </>
        ) : null}
      </div>

      {editorOpen ? (
        <Modal title={editingExpense ? "Edit expense" : "Add expense"} onClose={() => setEditorOpen(false)}>
          <form className="expense-form" onSubmit={handleSubmit}>
            <div className="expense-form__grid">
              <Field label="Amount">
                <input
                  className="input"
                  type="number"
                  min="0.01"
                  step="0.01"
                  required
                  value={form.amount}
                  onChange={(event) => setForm({ ...form, amount: event.target.value })}
                />
              </Field>
              <Field label="Currency">
                <input
                  className="input"
                  type="text"
                  maxLength="3"
                  required
                  value={form.currency}
                  onChange={(event) => setForm({ ...form, currency: event.target.value.toUpperCase() })}
                />
              </Field>
              <Field label="Category">
                <input
                  className="input"
                  type="text"
                  required
                  value={form.category}
                  onChange={(event) => setForm({ ...form, category: event.target.value })}
                />
              </Field>
              <Field label="Date">
                <input
                  className="input"
                  type="date"
                  required
                  value={form.expense_date}
                  onChange={(event) => setForm({ ...form, expense_date: event.target.value })}
                />
              </Field>
              <Field label="Description" fullWidth>
                <textarea
                  className="input expense-textarea"
                  rows="4"
                  value={form.description}
                  onChange={(event) => setForm({ ...form, description: event.target.value })}
                />
              </Field>
            </div>

            {formError ? <div className="inline-feedback" role="alert">{formError}</div> : null}

            <div className="modal__actions">
              <Button type="button" variant="ghost" onClick={() => setEditorOpen(false)} disabled={saving}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? "Saving..." : editingExpense ? "Update expense" : "Create expense"}
              </Button>
            </div>
          </form>
        </Modal>
      ) : null}
    </div>
  );
}

function Field({ label, fullWidth = false, children }) {
  return (
    <label className={`field ${fullWidth ? "field--full" : ""}`.trim()}>
      <span className="field-label">{label}</span>
      {children}
    </label>
  );
}

function ExpenseList({ expenses, onEdit, onDelete, deletingId }) {
  return (
    <Card>
      <div className="section-heading">
        <div>
          <p className="eyebrow">Recent activity</p>
          <h2>Latest expenses</h2>
        </div>
        <Badge tone="neutral">{expenses.length} entries</Badge>
      </div>
      <div className="expense-list">
        {expenses.map((expense) => (
          <article className="expense-row" key={expense.id}>
            <div>
              <strong>{expense.category}</strong>
              <p>{expense.note || "No description"}</p>
            </div>
            <div className="expense-row__meta">
              <span>{formatDate(expense.date)}</span>
              <strong>{formatCurrency(expense.amount, expense.currency)}</strong>
            </div>
            <p className="expense-row__note">{expense.description || expense.note || "No additional details"}</p>
            <div className="expense-row__actions">
              <Button variant="secondary" onClick={() => onEdit(expense)}>
                Edit
              </Button>
              <Button variant="ghost" onClick={() => onDelete(expense)} disabled={deletingId === expense.id}>
                {deletingId === expense.id ? "Deleting..." : "Delete"}
              </Button>
            </div>
          </article>
        ))}
      </div>
    </Card>
  );
}

function CategoryBreakdown({ categories }) {
  return (
    <Card>
      <div className="section-heading">
        <div>
          <p className="eyebrow">Breakdown</p>
          <h2>Spending by category</h2>
        </div>
      </div>
      <div className="category-list">
        {categories.map((category) => (
          <div key={category.name} className="category-item">
            <div className="category-item__top">
              <span>{category.name}</span>
              <strong>{formatCurrency(category.amount)}</strong>
            </div>
            <div className="meter">
              <span style={{ width: `${category.share}%` }} />
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function SummaryGrid({ stats }) {
  return (
    <div className="summary-grid">
      {stats.map((item) => (
        <Card key={item.label} className="summary-card">
          <p className="summary-label">{item.label}</p>
          <div className="summary-value-row">
            <strong className="summary-value">{item.value}</strong>
            {item.delta ? <Badge tone={item.deltaTone || "neutral"}>{item.delta}</Badge> : null}
          </div>
          <p className="summary-caption">{item.caption}</p>
        </Card>
      ))}
    </div>
  );
}

function formatDate(value) {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(new Date(value));
}

function formatCurrency(value, currency = "INR") {
  const amount = Number(value);
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: 2,
  }).format(Number.isNaN(amount) ? 0 : amount);
}
