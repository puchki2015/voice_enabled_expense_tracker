import { createContext, useContext, useEffect, useMemo, useState } from "react";
import { authService } from "../services/authService";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(null);
  const [isReady, setIsReady] = useState(false);

  useEffect(() => {
    let active = true;
    authService
      .restoreSession()
      .then((session) => {
        if (!active) return;
        if (session) {
          setUser(session.user);
          setToken(session.token);
        }
      })
      .finally(() => {
        if (active) setIsReady(true);
      });
    return () => {
      active = false;
    };
  }, []);

  const value = useMemo(
    () => ({
      user,
      token,
      isReady,
      signIn: async (credentials) => {
        const session = await authService.signIn(credentials);
        setUser(session.user);
        setToken(session.token);
        return session;
      },
      signUp: async (payload) => {
        const session = await authService.signUp(payload);
        setUser(session.user);
        setToken(session.token);
        return session;
      },
      updatePhoneNumber: async (phoneNumber) => {
        const session = await authService.updatePhoneNumber(phoneNumber);
        setUser(session.user);
        setToken(session.token);
        return session;
      },
      logout: () => {
        authService.clearSession();
        setUser(null);
        setToken(null);
      },
    }),
    [isReady, token, user],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) {
    throw new Error("useAuth must be used within AuthProvider");
  }
  return context;
}
