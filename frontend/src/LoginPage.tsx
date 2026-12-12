import { FormEvent, useState } from "react";
import { api, type AuthStatus } from "./api";
import { ErrorNote, Icon } from "./ui";

export function LoginPage({ onSignedIn, expired }: { onSignedIn: (s: AuthStatus) => void; expired: boolean }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      onSignedIn(await api.login(username, password));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login-wrap">
      <form className="login-card" onSubmit={submit} aria-labelledby="login-title">
        <div className="login-brand">
          <span className="brand-mark"><Icon name="scale" size={26} /></span>
          <div>
            <h1 id="login-title">Mizan <span className="brand-ar" lang="ar" dir="rtl">ميزان</span></h1>
            <p className="muted">Sign in to see the runs and start new ones.</p>
          </div>
        </div>

        {expired && !error ? <p className="demo-note" role="status">Your session ended. Sign in again to continue.</p> : null}
        {error ? <ErrorNote message={error} /> : null}

        <label className="login-field">
          Username
          <input
            className="input"
            name="username"
            autoComplete="username"
            autoCapitalize="none"
            spellCheck={false}
            required
            autoFocus
            value={username}
            onChange={(e) => setUsername(e.target.value)}
          />
        </label>
        <label className="login-field">
          Password
          <input
            className="input"
            name="password"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        <button type="submit" className="btn btn-primary login-submit" disabled={busy || !username || !password}>
          <Icon name="lock" size={14} /> {busy ? "Signing in" : "Sign in"}
        </button>
      </form>
    </main>
  );
}
