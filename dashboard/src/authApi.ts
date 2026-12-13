import { API, authHeader, type Session } from "./session";

export class ApiError extends Error {
  constructor(public status: number, public detail: string) { super(detail); }
}

async function call<T>(path: string, init: RequestInit): Promise<T> {
  let r: Response;
  try {
    r = await fetch(`${API}${path}`, init);
  } catch {
    throw new ApiError(0, "Can't reach the server. Is it running?");
  }
  if (!r.ok) {
    let detail = `Something went wrong (${r.status})`;
    try {
      const body = (await r.json()) as { detail?: unknown };
      if (typeof body.detail === "string") detail = body.detail;
      else if (r.status === 422) detail = "Check the email and password and try again";
    } catch { /* keep the generic message */ }
    throw new ApiError(r.status, detail);
  }
  return r.status === 204 ? (undefined as T) : ((await r.json()) as T);
}

const post = (body?: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: body === undefined ? undefined : JSON.stringify(body),
});

export const signup = (email: string, name: string, password: string) =>
  call<Session>("/auth/signup", post({ email, name, password }));
export const login = (email: string, password: string) =>
  call<Session>("/auth/login", post({ email, password }));
export const guest = () => call<Session>("/auth/guest", post());
export const logout = () =>
  call<void>("/auth/logout", { method: "POST", headers: authHeader() }).catch(() => undefined);
