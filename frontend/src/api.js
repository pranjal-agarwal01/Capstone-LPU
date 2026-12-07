export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

// Part 19: the sign-in token lives in localStorage so a refresh keeps you signed in.
const TOKEN_KEY = "rms.session";

export const session = {
  get token() {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null; // storage blocked (private mode): sign-in lasts until the tab closes
    }
  },
  set(token) {
    try {
      localStorage.setItem(TOKEN_KEY, token);
    } catch {
      /* see above */
    }
    memoryToken = token;
  },
  clear() {
    try {
      localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* see above */
    }
    memoryToken = null;
  },
};
let memoryToken = null;
const currentToken = () => session.token || memoryToken;

export const SIGNED_OUT = "rms:signed-out";

export async function api(path, { body, signal, method } = {}) {
  const token = currentToken();
  const headers = {};
  if (body) headers["Content-Type"] = "application/json";
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(`/api${path}`, {
    method: method || (body ? "POST" : "GET"),
    headers,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && token) {
      // The session expired or the demo server restarted: back to the sign-in page.
      session.clear();
      window.dispatchEvent(new Event(SIGNED_OUT));
    }
    const detail = Array.isArray(data.detail) ? data.detail.map((d) => d.msg).join("; ") : data.detail;
    throw new ApiError(detail || `The server answered ${res.status}`, res.status);
  }
  return data;
}

export const pct = (x) => `${Math.round(x * 100)}%`;

export const placeLabel = {
  hostel: "hostel",
  library: "library",
  sector: "security sector",
  block: "building block",
};

const relative = new Intl.RelativeTimeFormat(undefined, { numeric: "auto", style: "short" });
export const timeAgo = (iso) => {
  const mins = Math.round((new Date(iso).getTime() - Date.now()) / 60000);
  if (Math.abs(mins) < 60) return relative.format(mins, "minute");
  const hours = Math.round(mins / 60);
  return Math.abs(hours) < 24 ? relative.format(hours, "hour") : relative.format(Math.round(hours / 24), "day");
};

export const formatWhen = (iso) =>
  new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
