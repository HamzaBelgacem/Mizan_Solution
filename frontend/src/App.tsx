import { useCallback, useEffect, useMemo, useState } from "react";
import { api, UNAUTHORIZED_EVENT, type AuthStatus } from "./api";
import { AppContext } from "./context";
import { navigate, safeStorage, useFetch, useRoute } from "./hooks";
import { LoginPage } from "./LoginPage";
import { RunDialog } from "./RunDialog";
import { ComparePage } from "./pages/ComparePage";
import { RunPage } from "./pages/RunPage";
import { RunsPage } from "./pages/RunsPage";
import { ErrorNote, Icon } from "./ui";

type Theme = "light" | "dark";

function initialTheme(): Theme {
  const saved = safeStorage("mizan-theme");
  if (saved === "light" || saved === "dark") return saved;
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

/** Asks the server who we are, shows the login when needed, and otherwise the dashboard. */
export default function App() {
  const [theme, setTheme] = useState<Theme>(initialTheme);
  const [auth, setAuth] = useState<AuthStatus | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const [expired, setExpired] = useState(false);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
    safeStorage("mizan-theme", theme);
  }, [theme]);

  useEffect(() => {
    api.me().then(setAuth, (e: Error) => setFailure(e.message));
    const onExpired = () => {
      setExpired(true);
      setAuth((a) => (a ? { ...a, authenticated: false } : a));
    };
    window.addEventListener(UNAUTHORIZED_EVENT, onExpired);
    return () => window.removeEventListener(UNAUTHORIZED_EVENT, onExpired);
  }, []);

  const signOut = useCallback(() => {
    api.logout().finally(() => {
      setExpired(false);
      setAuth((a) => (a ? { ...a, authenticated: false, username: null } : a));
    });
  }, []);

  if (failure) return <div className="login-wrap"><ErrorNote message={`Cannot reach the Mizan API: ${failure}`} /></div>;
  if (!auth) return <div className="login-wrap"><p className="muted">Loading</p></div>;
  if (!auth.authenticated) {
    return <LoginPage expired={expired} onSignedIn={(s) => { setExpired(false); setAuth(s); }} />;
  }
  return (
    <Dashboard
      theme={theme}
      setTheme={setTheme}
      signOut={auth.auth_required ? signOut : undefined}
      username={auth.username}
    />
  );
}

function Dashboard({
  theme,
  setTheme,
  signOut,
  username,
}: {
  theme: Theme;
  setTheme: (t: Theme) => void;
  signOut?: () => void;
  username: string | null;
}) {
  const route = useRoute();
  const cfg = useFetch(() => api.config(), []);
  const [suite, setSuiteState] = useState<string>("");
  const [dialog, setDialog] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const bump = useCallback(() => setRefreshKey((k) => k + 1), []);

  // Choose the suite once the config arrives: the remembered one if it still exists.
  useEffect(() => {
    if (!cfg.data || suite) return;
    const saved = safeStorage("mizan-suite");
    const names = cfg.data.suites.map((s) => s.name);
    setSuiteState(saved && names.includes(saved) ? saved : names[0] ?? "");
  }, [cfg.data, suite]);

  const setSuite = useCallback((s: string) => {
    setSuiteState(s);
    safeStorage("mizan-suite", s);
  }, []);

  const ctx = useMemo(
    () => ({ config: cfg.data, suite, setSuite, openRun: () => setDialog(true), refreshKey, bump }),
    [cfg.data, suite, setSuite, refreshKey, bump],
  );

  let page: JSX.Element;
  if (cfg.error) page = <ErrorNote message={`Cannot reach the Mizan API: ${cfg.error}`} />;
  else if (!suite) page = <p className="muted">Loading</p>;
  else if (route.name === "run" && route.id) page = <RunPage id={route.id} openCase={route.query.get("case") ?? undefined} />;
  else if (route.name === "compare")
    page = (
      <ComparePage
        head={route.query.get("head") ?? "latest"}
        base={route.query.get("base") ?? "baseline"}
        suiteParam={route.query.get("suite") ?? undefined}
      />
    );
  else page = <RunsPage />;

  const suites = cfg.data?.suites ?? [];
  const current = suites.find((s) => s.name === suite);
  const readOnly = cfg.data?.read_only ?? false;

  return (
    <AppContext.Provider value={ctx}>
      <div className="shell">
        <header className="topbar">
          <a className="brand" href="#/" onClick={() => navigate("/")}>
            <span className="brand-mark"><Icon name="scale" size={22} /></span>
            Mizan <span className="brand-ar" lang="ar" dir="rtl">ميزان</span>
          </a>
          <nav className="nav" aria-label="Main">
            <a href="#/" aria-current={route.name === "runs" || route.name === "run" ? "page" : undefined}>Runs</a>
            <a href="#/compare" aria-current={route.name === "compare" ? "page" : undefined}>Gate result</a>
          </nav>
          <div className="spacer" />
          <button
            type="button"
            className="icon-btn"
            aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            <Icon name={theme === "dark" ? "sun" : "moon"} />
          </button>
          {signOut ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={signOut} title={username ? `Signed in as ${username}` : undefined}>
              <Icon name="logout" size={14} /> Sign out
            </button>
          ) : null}
        </header>

        <div className="filters">
          <label className="field">
            Suite
            <select className="select" value={suite} onChange={(e) => { setSuite(e.target.value); if (route.name !== "runs") navigate("/"); }} aria-label="Suite">
              {suites.map((s) => <option key={s.name} value={s.name}>{s.name}</option>)}
            </select>
          </label>
          {current ? (
            <span className="muted">
              {current.description || current.dataset} &middot; {current.repeats} repeats &middot; {current.scorers.length} scorers
            </span>
          ) : null}
          <div className="spacer" />
          {readOnly ? null : (
            <button type="button" className="btn btn-primary" onClick={() => setDialog(true)} disabled={!suite}>
              <Icon name="play" size={14} /> Run suite
            </button>
          )}
        </div>
        {readOnly ? (
          <p className="demo-note" role="note">
            <strong>Read-only demo.</strong> These are recorded runs of a simulated agent (80 cases, 3 repeats each).
            Running suites, deleting runs and changing the baseline are disabled here. Install Mizan to test your own agent.
          </p>
        ) : null}

        <main className={cfg.loading ? "is-refetching" : undefined}>{page}</main>
      </div>
      {dialog ? <RunDialog onClose={() => setDialog(false)} /> : null}
    </AppContext.Provider>
  );
}
