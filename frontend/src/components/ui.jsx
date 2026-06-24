export function Button({ as: Component = "button", variant = "primary", className = "", ...props }) {
  return <Component className={`button button-${variant} ${className}`.trim()} {...props} />;
}

export function Input({ label, error, hint, id, ...props }) {
  return (
    <label className="field" htmlFor={id}>
      <span className="field-label">{label}</span>
      <input id={id} className={`input ${error ? "input-error" : ""}`} {...props} />
      {hint ? <span className="field-hint">{hint}</span> : null}
      {error ? (
        <span className="field-error" role="alert">
          {error}
        </span>
      ) : null}
    </label>
  );
}

export function Card({ className = "", children }) {
  return <section className={`card ${className}`.trim()}>{children}</section>;
}

export function Badge({ children, tone = "neutral" }) {
  return <span className={`badge badge-${tone}`}>{children}</span>;
}

export function LoadingState({ label = "Loading..." }) {
  return <div className="state state-loading">{label}</div>;
}

export function EmptyState({ title, body, action }) {
  return (
    <div className="state state-empty">
      <h3>{title}</h3>
      <p>{body}</p>
      {action}
    </div>
  );
}

export function Modal({ title, children, onClose }) {
  return (
    <div className="modal-backdrop" role="presentation" onClick={onClose}>
      <div className="modal" role="dialog" aria-modal="true" aria-label={title} onClick={(event) => event.stopPropagation()}>
        <div className="modal__header">
          <div>
            <p className="eyebrow">Expense editor</p>
            <h2>{title}</h2>
          </div>
          <button type="button" className="modal__close" onClick={onClose} aria-label="Close dialog">
            Close
          </button>
        </div>
        {children}
      </div>
    </div>
  );
}
