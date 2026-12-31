import { appPath, appRoute } from "../appPath";
import { useEffect, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router";
import { api, friendly } from "../api";
import { Button } from "../components/ui/button";
import { useApp } from "../context";
import { signInDestination } from "../sharedView";
import { readPreference, writePreference } from "../preferences";
import { workspaceBase } from "../workspace";

export default function Login() {
  const { setToken, me } = useApp();
  const location = useLocation();
  const navigate = useNavigate();
  const destination = signInDestination(location.state?.from ?? readPreference("return_to", "/intel", "session"));
  useEffect(() => { if (location.state?.from) writePreference("return_to", workspaceBase() + destination, "session"); }, [location.state?.from, destination]);
  const [accessToken, setAccessToken] = useState("");
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [challenge, setChallenge] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState({ email: false, google: false, demo: false });
  useEffect(() => { api.get<typeof options>("/auth/options").then(setOptions).catch(() => {}); }, []);
  useEffect(() => { if (location.pathname === "/auth/callback") { setToken("session"); writePreference("return_to", null, "session"); appRoute(destination).startsWith("/w/") ? window.location.assign(appPath(destination)) : navigate(appRoute(destination), { replace: true }); } }, [location.pathname, setToken, navigate, destination]);
  const goBack = () => { if (appRoute(destination).startsWith("/w/")) window.location.assign(appPath(destination)); else navigate(appRoute(destination), { replace: true }); };
  async function submit(kind: "email" | "code") {
    setBusy(true); setError("");
    try {
      if (kind === "email") { const r = await api.post<{ challenge_id: string }>("/auth/otp", { email }); setChallenge(r.challenge_id); return; }
      await api.post("/auth/otp/verify", { challenge_id: challenge, code });
      setToken("session"); writePreference("return_to", null, "session"); goBack();
    } catch (e) { setError(friendly(e)); } finally { setBusy(false); }
  }
  return <div className="login-screen h-dvh overflow-auto flex flex-col items-center justify-center p-6 bg-background text-foreground"><div className="w-full max-w-sm stack gap-6">
    <Link to="/intel" className="text-xl font-semibold tracking-tight text-center">Fundthesia</Link>
    <div className="panel stack gap-4"><h1 className="text-xl font-semibold">{me ? "Your account" : "Sign in"}</h1>
      {me && <div className="small muted">Signed in as {me.user_id} · {me.role}{me.read_only ? " · read-only" : ""}<div className="row mt-3"><Link to="/intel">Back to app</Link><Button variant="outline" onClick={async () => { try { await api.post("/auth/logout"); } finally { setToken("signed-out"); } }}>Sign out</Button></div></div>}

      {options.demo && <div className="stack gap-3"><p className="small muted">This local demonstration uses retained public research.</p><Button variant="outline" onClick={() => { setToken("demo"); goBack(); }}>Open demo workspace</Button><Button variant="outline" onClick={() => { setToken("reviewer"); goBack(); }}>Open read-only reviewer view</Button></div>}
      {!options.email && !options.google && !options.demo && <p className="small muted">Use the access token provided by your workspace administrator.</p>}
      {options.email && <form className="stack gap-3" onSubmit={(e) => { e.preventDefault(); submit(challenge ? "code" : "email"); }}><label htmlFor="email" className="small">Email address</label><input id="email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} required disabled={Boolean(challenge)} />{challenge && <><p className="small muted">If your account exists, a code has been sent to your email.</p><input aria-label="Sign-in code" autoComplete="one-time-code" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={code} onChange={(e) => setCode(e.target.value)} required /></>}<Button variant="outline" type="submit" disabled={busy}>{challenge ? "Verify code" : "Email a sign-in code"}</Button></form>}
      <form className="stack gap-3" onSubmit={async (e) => { e.preventDefault(); setBusy(true); setError(""); try { await api.post("/auth/token", { token: accessToken }); setAccessToken(""); setToken("session"); goBack(); } catch (err) { setError(friendly(err)); } finally { setBusy(false); } }}>
        <label htmlFor="access-token" className="small">Access token</label><input id="access-token" type="password" autoComplete="off" value={accessToken} onChange={(e) => setAccessToken(e.target.value)} required />
        <Button variant="outline" type="submit" disabled={busy}>Sign in with access token</Button>
      </form>
      {options.google && <a className="btn justify-center" href={appPath("/api/auth/google")}>Continue with Google</a>}
      {error && <div className="error-box" role="alert">{error}</div>}
    </div><p className="small muted text-center">Use an account provisioned by your workspace administrator.</p>
  </div></div>;
}
