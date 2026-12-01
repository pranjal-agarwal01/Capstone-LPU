export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function api(path, { body, signal, method } = {}) {
  const res = await fetch(`/api${path}`, {
    method: method || (body ? "POST" : "GET"),
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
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
