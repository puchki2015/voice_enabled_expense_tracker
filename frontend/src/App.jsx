import { Navigate, Route, Routes } from "react-router-dom";
import LandingPage from "./pages/LandingPage";
import SignInPage from "./pages/SignInPage";
import SignUpPage from "./pages/SignUpPage";
import ExpensePage from "./pages/ExpensePage";
import ProtectedRoute from "./routes/ProtectedRoute";
import { useAuth } from "./context/AuthContext";

export default function App() {
  const { user, isReady } = useAuth();

  if (!isReady) {
    return <div className="app-loading">Loading PulseLedger...</div>;
  }

  return (
    <Routes>
      <Route path="/" element={user ? <Navigate to="/expense" replace /> : <LandingPage />} />
      <Route
        path="/signin"
        element={user ? <Navigate to="/expense" replace /> : <SignInPage />}
      />
      <Route
        path="/signup"
        element={user ? <Navigate to="/expense" replace /> : <SignUpPage />}
      />
      <Route
        path="/expense"
        element={
          <ProtectedRoute>
            <ExpensePage />
          </ProtectedRoute>
        }
      />
      <Route path="*" element={<Navigate to={user ? "/expense" : "/"} replace />} />
    </Routes>
  );
}
