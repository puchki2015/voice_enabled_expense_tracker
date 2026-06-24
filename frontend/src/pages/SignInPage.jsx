import AuthForm from "../components/AuthForm";
import SiteHeader from "../components/SiteHeader";

export default function SignInPage() {
  return (
    <div className="page auth-page">
      <div className="container auth-container">
        <SiteHeader />
        <main className="auth-layout">
          <section className="auth-aside">
            <p className="eyebrow">Welcome back</p>
            <h1>Sign in to review your latest spending.</h1>
            <p className="muted">
              Your session is persisted locally so you can refresh without losing access.
            </p>
          </section>
          <AuthForm mode="signin" />
        </main>
      </div>
    </div>
  );
}
