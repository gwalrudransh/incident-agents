import { useState, type FormEvent, type KeyboardEvent } from "react";
import { ApiError, guest, login, signup } from "../authApi";
import { setSession } from "../session";
import { AerialMap } from "./AerialMap";
import { Stoop, Wordmark } from "./Logo";
import "./login.css";

const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

export function Login() {
  const [mode, setMode] = useState<"in" | "up">("in");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [show, setShow] = useState(false);
  const [caps, setCaps] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const up = mode === "up";

  const run = async (go: () => Promise<Parameters<typeof setSession>[0]>) => {
    setBusy(true); setError(null);
    try { setSession(await go()); }
    catch (e) { setError(e instanceof ApiError ? e.detail : "Something went wrong. Try again."); }
    finally { setBusy(false); }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (up && !name.trim()) return setError("Tell us what to call you");
    if (!EMAIL.test(email.trim())) return setError("That doesn't look like an email address");
    if (up && password.length < 8) return setError("Use at least 8 characters for the password");
    if (!password) return setError("Enter your password");
    void run(() => (up ? signup(email.trim(), name.trim(), password) : login(email.trim(), password)));
  };
  const switchMode = () => { setMode(up ? "in" : "up"); setError(null); };
  const keys = (e: KeyboardEvent) => setCaps(e.getModifierState("CapsLock"));

  return (
    <div className="login-page">
      <AerialMap />
      <header className="login-brand"><Stoop size={42} /><div><Wordmark /><small>agents investigate. you approve.</small></div></header>
      <main className="login-slot">
        <section className="login-card" aria-labelledby="login-title">
          <div className="login-logo"><Stoop ink="#111c26" shade="#ffffff" size={30} /><Wordmark /></div>
          <h1 id="login-title">{up ? "Create your account" : "Welcome back"}</h1>
          <p className="login-sub">{up ? "Takes 20 seconds. Guests can watch, only people can approve." : "Sign in to review the fix that is waiting for you."}</p>
          <form onSubmit={submit} noValidate>
            {up && (
              <label className="fld">Name
                <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" />
              </label>
            )}
            <label className="fld">Email
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@company.com" />
            </label>
            <div className="fld pw">
              <label htmlFor="login-password">Password</label>
              <button type="button" className="eye" onClick={() => setShow(!show)} aria-pressed={show}>{show ? "hide" : "show"}</button>
              <input id="login-password" type={show ? "text" : "password"} value={password} onChange={(e) => setPassword(e.target.value)}
                onKeyUp={keys} autoComplete={up ? "new-password" : "current-password"} />
            </div>
            <p className="login-hint" role="alert">{error ?? (caps ? "Caps Lock is on" : "")}</p>
            <button className="login-go" disabled={busy}>{busy ? "One moment…" : up ? "Create account" : "Sign in"}</button>
          </form>
          <div className="login-or"><span>or</span></div>
          <button type="button" className="login-guest" disabled={busy} onClick={() => void run(guest)}>Continue as guest, read only</button>
          <p className="login-foot">{up ? "Already have an account?" : "New to Pagerhawk?"}{" "}
            <button type="button" className="link" onClick={switchMode}>{up ? "Sign in" : "Create an account"}</button>
          </p>
        </section>
      </main>
    </div>
  );
}
