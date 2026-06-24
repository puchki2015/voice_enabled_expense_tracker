import AuthForm from "../components/AuthForm";
import SiteHeader from "../components/SiteHeader";

export default function SignUpPage() {
  return (
    <div className="page auth-page">
      <div className="container auth-container">
        <SiteHeader />
        <main className="auth-layout">
          <section className="auth-aside">
            <p className="eyebrow">Create your account</p>
            <h1>Start tracking expenses with a clean, calm workflow.</h1>
            <p className="muted">
              Set up access once, then move straight into the expense dashboard. Add the phone number you will use for voice calls so those expenses link to this account.
            </p>
          </section>
          <AuthForm mode="signup" />
        </main>
      </div>
    </div>
  );
}
