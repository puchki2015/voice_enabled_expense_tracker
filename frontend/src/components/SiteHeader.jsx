import { Link } from "react-router-dom";
import { Button } from "./ui";

export default function SiteHeader({ authAction }) {
  return (
    <header className="site-header">
      <Link to="/" className="brand">
        <span className="brand-mark">P</span>
        <span className="brand-text">PulseLedger</span>
      </Link>
      <nav className="header-actions">{authAction}</nav>
    </header>
  );
}

export function PublicHeader() {
  return (
    <SiteHeader
      authAction={
        <>
          <Link to="/signin" className="text-link">
            Sign in
          </Link>
          <Button as="a" href="/signup" variant="ghost">
            Create account
          </Button>
        </>
      }
    />
  );
}
