import { Link } from "react-router-dom";
import SiteHeader from "../components/SiteHeader";
import { Button, Card } from "../components/ui";

const features = [
  {
    title: "Voice-first capture",
    body: "Move faster by capturing expenses through spoken interaction and quick review flows.",
  },
  {
    title: "Clear spending view",
    body: "See totals, categories, and recent activity without wading through a crowded dashboard.",
  },
  {
    title: "Built for momentum",
    body: "A minimal experience that stays focused on the first useful action after login.",
  },
];

export default function LandingPage() {
  return (
    <div className="page page-public">
      <div className="aurora" />
      <div className="container">
        <SiteHeader
          authAction={
            <>
              <Link to="/signin" className="text-link">
                Sign in
              </Link>
              <Link to="/signup" className="button button-ghost">
                Create account
              </Link>
            </>
          }
        />
        <main className="hero-layout">
          <section className="hero-copy">
            <p className="eyebrow">Voice-enabled expense tracking</p>
            <h1>Keep spending visible without losing the flow of your day.</h1>
            <p className="hero-text">
              PulseLedger combines voice-driven capture, crisp summaries, and a clean dashboard so
              you can review expenses fast and stay organized.
            </p>
            <div className="hero-actions">
              <Link to="/signin" className="button button-primary">
                Sign in
              </Link>
              <Link to="/signup" className="button button-secondary">
                Get started
              </Link>
            </div>
            <div className="trust-strip">
              <span>Secure session persistence</span>
              <span>Fast review flow</span>
              <span>Mobile-friendly layout</span>
            </div>
          </section>
          <aside className="hero-panel">
            <Card className="preview-card">
              <p className="eyebrow">Dashboard preview</p>
              <div className="preview-total">
                <span>Monthly spend</span>
                <strong>$1,284.90</strong>
              </div>
              <div className="preview-bars">
                <span style={{ width: "78%" }} />
                <span style={{ width: "46%" }} />
                <span style={{ width: "90%" }} />
              </div>
              <div className="preview-list">
                <div>
                  <strong>Dining</strong>
                  <span>$246.40</span>
                </div>
                <div>
                  <strong>Transport</strong>
                  <span>$94.00</span>
                </div>
                <div>
                  <strong>Software</strong>
                  <span>$138.00</span>
                </div>
              </div>
            </Card>
          </aside>
        </main>
        <section className="feature-grid">
          {features.map((feature) => (
            <Card key={feature.title} className="feature-card">
              <h2>{feature.title}</h2>
              <p>{feature.body}</p>
            </Card>
          ))}
        </section>
        <footer className="footer">
          <span>PulseLedger</span>
          <span>Focused on the landing to login to expense flow.</span>
        </footer>
      </div>
    </div>
  );
}
