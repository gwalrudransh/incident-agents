// Who is signed in. The token lives in localStorage so a reload keeps you signed in.
import { createContext, useContext } from "react";

export const API = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const KEY = "pagerhawk.session";

export interface User { name: string; email: string | null; role: "approver" | "viewer" }
export interface Session { token: string; user: User }

export function getSession(): Session | null {
  try {
    const raw = localStorage.getItem(KEY);
    return raw ? (JSON.parse(raw) as Session) : null;
  } catch {
    return null;
  }
}
export function setSession(s: Session): void {
  try { localStorage.setItem(KEY, JSON.stringify(s)); } catch { /* private mode: stay signed in for this tab only */ }
  window.dispatchEvent(new Event("pagerhawk:session"));
}
export function clearSession(): void {
  try { localStorage.removeItem(KEY); } catch { /* nothing stored */ }
  window.dispatchEvent(new Event("pagerhawk:session"));
}
export const authHeader = (): Record<string, string> => {
  const s = getSession();
  return s ? { Authorization: `Bearer ${s.token}` } : {};
};

export const SessionContext = createContext<Session | null>(null);
export const useSession = () => useContext(SessionContext);
export const canApprove = (s: Session | null) => s?.user.role === "approver";
