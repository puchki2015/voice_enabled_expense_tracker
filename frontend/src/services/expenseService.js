import { apiRequest } from "./apiClient";
import { authService } from "./authService";

function normalizeExpense(expense) {
  return {
    ...expense,
    amount: Number(expense.amount),
    date: expense.expense_date,
    note: expense.description || "",
  };
}

export const expenseService = {
  async list() {
    const data = await apiRequest("/expenses", authHeaders());
    return data.map(normalizeExpense);
  },
  async summary() {
    return apiRequest("/summary/monthly", authHeaders());
  },
  async create(payload) {
    const data = await apiRequest("/expenses", {
      ...authHeaders(),
      method: "POST",
      body: JSON.stringify({
        amount: String(payload.amount),
        category: payload.category,
        description: payload.description || null,
        expense_date: payload.expense_date,
        currency: payload.currency || "INR",
        source: "portal",
      }),
    });
    return normalizeExpense(data);
  },
  async update(id, payload) {
    const data = await apiRequest(`/expenses/${id}`, {
      ...authHeaders(),
      method: "PATCH",
      body: JSON.stringify({
        amount: payload.amount == null ? undefined : String(payload.amount),
        category: payload.category,
        description: payload.description || null,
        expense_date: payload.expense_date,
        currency: payload.currency,
      }),
    });
    return normalizeExpense(data);
  },
  async remove(id) {
    return apiRequest(`/expenses/${id}`, {
      ...authHeaders(),
      method: "DELETE",
    });
  },
};

function authHeaders() {
  const session = authService.getSession();
  return session?.token ? { headers: { Authorization: `Bearer ${session.token}` } } : {};
}
