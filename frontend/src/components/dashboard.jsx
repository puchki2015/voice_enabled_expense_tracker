import { Badge, Card } from "./ui";

export function SummaryGrid({ stats }) {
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

export function ExpenseList({ expenses }) {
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
              <strong>{expense.merchant}</strong>
              <p>{expense.category}</p>
            </div>
            <div className="expense-row__meta">
              <span>{formatDate(expense.date)}</span>
              <strong>${expense.amount.toFixed(2)}</strong>
            </div>
            <p className="expense-row__note">{expense.note}</p>
          </article>
        ))}
      </div>
    </Card>
  );
}

export function CategoryBreakdown({ categories }) {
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
              <strong>${category.amount.toFixed(2)}</strong>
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

function formatDate(value) {
  return new Intl.DateTimeFormat("en-US", { month: "short", day: "numeric" }).format(new Date(value));
}
