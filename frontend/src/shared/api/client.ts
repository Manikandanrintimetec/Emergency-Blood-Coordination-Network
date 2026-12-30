const BASE = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";

export type LoginResponse = {
  token: string;
  roles: string[];
  user_id: number;
  full_name: string;
  hospital_id: number | null;
  hospital_name: string | null;
  mfa_required?: boolean;
  mfa_token?: string | null;
  demo_mfa_code?: string | null;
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

async function throwIfFailed(res: Response, path: string, token: string | null) {
  if (res.ok) return;
  let message = res.statusText;
  try {
    const body = await res.json();
    message = typeof body.detail === "string" ? body.detail : readableDetail(body.detail) || JSON.stringify(body);
  } catch {
    /* ignore */
  }
  if (res.status === 401 && token && token === getToken() && path !== "/api/v1/auth/login" && !path.startsWith("/api/v1/auth/otp")) {
    clearAuth();
    window.location.assign("/login");
  }
  throw new ApiError(res.status, message);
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
  await throwIfFailed(res, path, token);
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

/** Multipart upload. Do not set Content-Type; the browser adds the boundary. */
export async function apiForm<T>(path: string, body: FormData, init?: RequestInit): Promise<T> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, {
    method: "POST",
    ...init,
    body,
    headers: {
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init?.headers || {}),
    },
  });
  await throwIfFailed(res, path, token);
  return res.json() as Promise<T>;
}

export async function apiBlob(path: string): Promise<{ blob: Blob; filename: string }> {
  const token = getToken();
  const res = await fetch(`${BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  await throwIfFailed(res, path, token);
  const disposition = res.headers.get("Content-Disposition") || "";
  const match = disposition.match(/filename="?([^"]+)"?/i);
  return { blob: await res.blob(), filename: match?.[1] || "document" };
}

export function openBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.target = "_blank";
  link.rel = "noreferrer";
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
