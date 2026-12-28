const BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

export type LoginResponse = {
  token: string;
  roles: string[];
  user_id: number;
  full_name: string;
  hospital_id: number | null;
  hospital_name: string | null;
};

export function getToken(): string | null {
  return sessionStorage.getItem("ebcn_token");
}

export function setAuth(data: LoginResponse) {
  sessionStorage.setItem("ebcn_token", data.token);
  sessionStorage.setItem("ebcn_user", JSON.stringify(data));
}

export function clearAuth() {
  sessionStorage.removeItem("ebcn_token");
  sessionStorage.removeItem("ebcn_user");
}

export function getUser(): LoginResponse | null {
  const raw = sessionStorage.getItem("ebcn_user");
  return raw ? (JSON.parse(raw) as LoginResponse) : null;
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

/** FastAPI validation errors arrive as a list of {msg}; show the messages, not raw JSON. */
function readableDetail(detail: unknown): string {
  if (!Array.isArray(detail)) return "";
  return detail
    .map((d) => (typeof d?.msg === "string" ? d.msg.replace(/^Value error, /, "") : ""))
    .filter(Boolean)
    .join(" ");
}

export async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!res.ok) {
    let message = res.statusText;
    try {
      const body = await res.json();
      message = typeof body.detail === "string" ? body.detail : readableDetail(body.detail) || JSON.stringify(body);
    } catch {
      /* ignore */
    }
    if (res.status === 401 && token && token === getToken() && path !== "/api/v1/auth/login") {
      clearAuth();
      window.location.assign("/login");
    }
    throw new ApiError(res.status, message);
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}
