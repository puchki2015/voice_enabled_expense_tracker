const DEFAULT_API_BASE_URL = "/api/v1";

function getBaseUrl() {
  return import.meta.env.VITE_API_BASE_URL || DEFAULT_API_BASE_URL;
}

export async function apiRequest(path, options = {}) {
  const { headers, ...rest } = options;
  const response = await fetch(`${getBaseUrl()}${path}`, {
    ...rest,
    headers: {
      "Content-Type": "application/json",
      ...(headers || {}),
    },
  });

  if (!response.ok) {
    throw await createError(response);
  }

  if (response.status === 204) {
    return null;
  }

  return response.json();
}

async function createError(response) {
  let message = `Request failed with status ${response.status}`;
  try {
    const payload = await response.json();
    if (typeof payload?.detail === "string") {
      message = payload.detail;
    } else if (Array.isArray(payload?.detail)) {
      message = payload.detail.map((item) => item.msg || item.message || "Validation error").join(", ");
    } else if (typeof payload?.message === "string") {
      message = payload.message;
    }
  } catch {
    try {
      const text = await response.text();
      if (text) {
        message = text;
      }
    } catch {
      // Keep the default message.
    }
  }

  const error = new Error(message);
  error.status = response.status;
  return error;
}
