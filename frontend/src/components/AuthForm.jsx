import { useMemo, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { Button, Input } from "./ui";

export default function AuthForm({ mode }) {
  const { signIn, signUp } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [form, setForm] = useState({ email: "", password: "", phone_number: "" });
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const title = useMemo(() => (mode === "signup" ? "Create account" : "Sign in"), [mode]);

  async function handleSubmit(event) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const action = mode === "signup" ? signUp : signIn;
      await action(form);
      navigate(location.state?.from?.pathname || "/expense", { replace: true });
    } catch (err) {
      setError(err.message || "Unable to complete authentication.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <form className="auth-card card" onSubmit={handleSubmit}>
      <div className="auth-card__header">
        <p className="eyebrow">Secure access</p>
        <h1>{title}</h1>
        <p className="muted">
          Track spending, review categories, and keep your voice-driven workflow in one place.
        </p>
      </div>
      <div className="auth-switch">
        <Link className={`auth-switch__item ${mode === "signin" ? "is-active" : ""}`} to="/signin">
          Sign in
        </Link>
        <Link className={`auth-switch__item ${mode === "signup" ? "is-active" : ""}`} to="/signup">
          Create account
        </Link>
      </div>
      <div className="stack">
        <Input
          id="email"
          label="Email"
          type="email"
          autoComplete="email"
          required
          value={form.email}
          onChange={(event) => setForm({ ...form, email: event.target.value })}
        />
        {mode === "signup" ? (
          <Input
            id="phone_number"
            label="Phone number"
            type="tel"
            autoComplete="tel"
            placeholder="+15551234567"
            value={form.phone_number}
            onChange={(event) => setForm({ ...form, phone_number: event.target.value })}
            hint="Use the number you will call from so voice expenses link to this account."
          />
        ) : null}
        <label className="field" htmlFor="password">
          <span className="field-label">Password</span>
          <div className="password-field">
            <input
              id="password"
              className="input"
              type={showPassword ? "text" : "password"}
              autoComplete={mode === "signup" ? "new-password" : "current-password"}
              required
              minLength="8"
              value={form.password}
              onChange={(event) => setForm({ ...form, password: event.target.value })}
            />
            <button
              type="button"
              className="password-toggle"
              onClick={() => setShowPassword((value) => !value)}
            >
              {showPassword ? "Hide" : "Show"}
            </button>
          </div>
          <span className="field-hint">Use at least 8 characters.</span>
        </label>
      </div>
      {error ? (
        <div className="inline-feedback" role="alert">
          {error}
        </div>
      ) : null}
      <Button type="submit" disabled={loading} className="button-block">
        {loading ? "Working..." : title}
      </Button>
      <p className="form-footnote">
        {mode === "signup" ? "Already have an account?" : "Need an account?"}{" "}
        <Link to={mode === "signup" ? "/signin" : "/signup"}>{mode === "signup" ? "Sign in" : "Create one"}</Link>
      </p>
    </form>
  );
}
