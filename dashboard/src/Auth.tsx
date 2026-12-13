import { ArrowRight, Check, LockKeyhole, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { api, Brand, ErrorLine, root, message, val } from "./ui";

function Constellation() {
  return (
    <svg
      className="constellation"
      viewBox="0 0 560 360"
      fill="none"
      aria-hidden
    >
      <defs>
        <linearGradient id="tile" x2=".9" y2=".7">
          <stop stopColor="#627bfb" />
          <stop offset="1" stopColor="#4a5ee2" />
        </linearGradient>
        <linearGradient id="surface" x2="1" y2="1">
          <stop stopColor="#324274" />
          <stop offset="1" stopColor="#1d2954" />
        </linearGradient>
        <pattern id="dots" width="23" height="23" patternUnits="userSpaceOnUse">
          <circle cx="3" cy="3" r="1" fill="#8fa9ff" opacity=".28" />
        </pattern>
        <g id="chip">
          <path
            d="M-52 0v14q0 5 6 8l38 21q8 4 16 0l38-21q6-3 6-8V0"
            fill="#192654"
            stroke="#50669d"
          />
          <path
            d="M-46-6-8-27q8-4 16 0L46-6q12 6 0 13L8 28q-8 4-16 0L-46 7q-12-7 0-13Z"
            fill="url(#surface)"
            stroke="#667bb4"
          />
        </g>
      </defs>
      <rect width="560" height="360" fill="url(#dots)" />
      <g strokeLinejoin="round" strokeWidth="1.6" stroke="#5873b3">
        <path d="m105 95 175 100 175-100M86 244l194-112 194 112M280 32v292" />
        <path
          d="m88 95 192-70 192 70v151l-192 94-192-94Z"
          strokeDasharray="5 7"
          opacity=".6"
        />
        <path stroke="#65d5c0" d="m140 115 37 21m185 63 50 29M280 68v36" />
        <g fill="#83efce" stroke="none">
          <circle cx="177" cy="136" r="4" />
          <circle cx="412" cy="228" r="4" />
          <circle cx="280" cy="104" r="4" />
        </g>
      </g>
      {[
        [88, 80],
        [472, 80],
        [88, 236],
        [472, 236],
        [280, 298],
        [280, 34],
      ].map(([x, y], i) => (
        <g key={i} transform={"translate(" + x + "," + y + ")"}>
          <use href="#chip" />
          <g
            transform="scale(1 .6) rotate(-30)"
            stroke={i % 2 ? "#99b5ff" : "#78e2c7"}
            strokeWidth="4"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            {
              [
                <path d="M-16 17v-32h20l12 12v20Zm20-32v12h12M-6 6H7" />,
                <path d="m-10-12-12 12 12 12M10-12 22 0 10 12M4-17l-8 34" />,
                <path d="M-20-13h40v26H-20ZM-20-13 0 3l20-16" />,
                <path d="M-17-15h34v29h-34Zm0 10h34m-25-15v10m16-10v10M0 1v6m-3-3h6" />,
                <path d="m-18 10 12-12 8 8 16-16m-13 0h13V3" />,
                <path d="M-20-14H20V8H0l-12 9V8h-8Zm10 11h20" />,
              ][i]
            }
          </g>
        </g>
      ))}
      <g transform="translate(280 160)">
        {[42, 20, 0].map((y, i) => (
          <g key={y} transform={"translate(0 " + y + ") scale(1.8)"}>
            <path
              d="M-52 0v10q0 5 6 8l38 21q8 4 16 0l38-21q6-3 6-8V0"
              fill={i === 2 ? "#304acc" : "#203372"}
              stroke="#647ff5"
            />
            <path
              d="M-46-6-8-27q8-4 16 0L46-6q12 6 0 13L8 28q-8 4-16 0L-46 7q-12-7 0-13Z"
              fill={i === 2 ? "url(#tile)" : "#3752bd"}
              stroke="#a1b8ff"
            />
          </g>
        ))}
        <path d="M0-29 48 21H26L0-6l-26 27h-22Z" fill="white" />
        <path d="m0 7 13 14h-26Z" fill="#83efce" />
      </g>
    </svg>
  );
}

export function Auth({
  setup,
  prepared,
  done,
}: {
  setup: boolean;
  prepared?: { workers: number; agents: number };
  done: () => Promise<void>;
}) {
  const [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    const f = new FormData(e.currentTarget);
    try {
      await api(root + (setup ? "/setup" : "/login"), "POST", {
        name: val(f, "name"),
        password: f.get("password"),
        ...(setup ? { project: val(f, "project"), code: val(f, "code") } : {}),
      });
      await done();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="auth">
      <aside>
        <Brand />
        <div className="auth-art">
          <Constellation />
          <h1>
            Connect the AI agents
            <br />
            you already use.
          </h1>
          <p>
            Dispatch work, review decisions, and follow every run from a single
            workspace.
          </p>
        </div>
        <div className="auth-foot">
          <ShieldCheck size={16} /> Self-hosted control plane
        </div>
      </aside>
      <main>
        <Brand />
        <form className="stack" onSubmit={submit}>
          <div className="auth-header">
            <span className="kicker">
              {setup ? "Workspace setup" : "Assistant Desk Core"}
            </span>
            <h1>{setup ? "Create your workspace" : "Welcome back"}</h1>
            <p>
              {setup
                ? "Start with a local administrator and your first project."
                : "Sign in to your control plane."}
            </p>
          </div>
          {setup && prepared && (
            <div className="notice">
              <ShieldCheck size={16} />
              <span>
                Your host prepared {prepared.agents}{" "}
                {prepared.agents === 1 ? "agent" : "agents"} and{" "}
                {prepared.workers}{" "}
                {prepared.workers === 1 ? "worker" : "workers"} for this
                project. Review their status before dispatching work. Automation
                is off.
              </span>
            </div>
          )}
          {setup && (
            <label>
              One-time setup code
              <input
                name="code"
                type="password"
                autoComplete="one-time-code"
                placeholder="Enter the code from your server"
                required
                minLength={16}
              />
              <small>
                Read <code>setup-code</code> in your ADC data directory, or use
                the code set by your administrator.
              </small>
            </label>
          )}
          <label>
            {setup ? "Administrator name" : "Username"}
            <input
              autoComplete="username"
              name="name"
              required
              placeholder={setup ? "e.g. Alex" : "Your local account"}
              maxLength={96}
            />
          </label>
          <label>
            Password
            <input
              type="password"
              name="password"
              required
              minLength={setup ? 12 : 1}
              maxLength={512}
              autoComplete={setup ? "new-password" : "current-password"}
              placeholder={setup ? "At least 12 characters" : "Your password"}
            />
          </label>
          {setup && (
            <label>
              Project name
              <input
                required
                name="project"
                placeholder="e.g. Product studio"
                maxLength={96}
              />
            </label>
          )}
          <ErrorLine text={error} />
          <button className="primary" type="submit" disabled={busy}>
            {busy ? "Please wait…" : setup ? "Create workspace" : "Sign in"}
            {busy ? <Check /> : <ArrowRight />}
          </button>
          <div className="secure-caption">
            <LockKeyhole size={14} />
            {setup
              ? "No vendor account required"
              : "Local account · HTTP-only session"}
          </div>
        </form>
      </main>
    </div>
  );
}
