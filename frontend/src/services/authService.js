import { apiRequest } from "./apiClient";

const SESSION_KEY = "pulseledger_session";

function readJSON(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch {
    return fallback;
  }
}

function writeJSON(key, value) {
  localStorage.setItem(key, JSON.stringify(value));
}

function setSession(session) {
  writeJSON(SESSION_KEY, session);
  return session;
}

function clearSession() {
  localStorage.removeItem(SESSION_KEY);
}

function normalizeSession(payload) {
  return {
    token: payload.access_token,
    tokenType: payload.token_type,
    user: payload.user,
  };
}

export const authService = {
  getSession() {
    return readJSON(SESSION_KEY, null);
  },
  clearSession,
  async restoreSession() {
    const session = readJSON(SESSION_KEY, null);
    if (!session?.token) {
      return null;
    }
    try {
      const user = await apiRequest("/auth/me", {
        headers: {
          Authorization: `Bearer ${session.token}`,
        },
      });
      return setSession({ ...session, user });
    } catch {
      clearSession();
      return null;
    }
  },
  async signIn({ email, password }) {
    const payload = await apiRequest("/auth/signin", {
      method: "POST",
      body: JSON.stringify({ email: email.trim().toLowerCase(), password }),
    });
    return setSession(normalizeSession(payload));
  },
  async signUp({ email, password, phone_number }) {
    const payload = await apiRequest("/auth/signup", {
      method: "POST",
      body: JSON.stringify({
        email: email.trim().toLowerCase(),
        password,
        phone_number: phone_number?.trim() || null,
      }),
    });
    return setSession(normalizeSession(payload));
  },
  async updatePhoneNumber(phone_number) {
    const session = readJSON(SESSION_KEY, null);
    if (!session?.token) {
      throw new Error("You must be signed in to update your phone number.");
    }
    const user = await apiRequest("/auth/me/phone", {
      method: "PATCH",
      headers: {
        Authorization: `Bearer ${session.token}`,
      },
      body: JSON.stringify({
        phone_number: phone_number.trim(),
      }),
    });
    const updatedSession = setSession({ ...session, user });
    return updatedSession;
  },
};
