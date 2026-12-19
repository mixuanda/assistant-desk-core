import { createRoot } from "react-dom/client";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  Activity,
  Bell,
  Bot,
  Building2,
  Check,
  ChevronRight,
  ChevronsUpDown,
  CircleHelp,
  ClipboardCheck,
  Command,
  FolderKanban,
  LayoutGrid,
  Layers3,
  PanelsTopLeft,
  LogOut,
  Mail,
  Menu,
  Network,
  Plus,
  RefreshCw,
  Search,
  Server,
  Settings as Cog,
  X,
} from "lucide-react";
import { Auth } from "./Auth";
import { Alerts, useBrowserAlerts } from "./Alerts";
import { OverviewPage, Guide } from "./Overview";
import { Workboard } from "./Workboard";
import { Enterprise } from "./Enterprise";
import { TaskPage, TaskDetail } from "./Tasks";
import { Agents, Workers } from "./Registry";
import { Connections } from "./Connections";
import { Approvals, Audit, Settings, Consent, ProjectForm } from "./Ops";
import type { Account, Catalog, Overview, Project } from "./types";
import {
  api,
  root,
  message,
  Desk,
  Brand,
  Avatar,
  go,
  useDesk,
  Wait,
  ErrorLine,
  Modal,
  fullTime,
  age,
} from "./ui";

import "./style.css";

const nav = [
  {
    section: "Workspace",
    items: [
      { name: "Overview", key: "overview", icon: LayoutGrid },
      { name: "Workbench", key: "desk", icon: PanelsTopLeft },
      { name: "Tasks", key: "tasks", icon: Layers3 },
      { name: "Approvals", key: "approvals", icon: ClipboardCheck },
      { name: "Agent alerts", key: "alerts", icon: Mail },
    ],
  },
  {
    section: "Infrastructure",
    items: [
      { name: "Agents", key: "agents", icon: Bot },
      { name: "Connections", key: "connections", icon: Network },
      { name: "Workers & sessions", key: "workers", icon: Server },
    ],
  },
  {
    section: "Administration",
    items: [
      { name: "Enterprise", key: "enterprise", icon: Building2 },
      { name: "Logs & usage", key: "logs", icon: Activity },
      { name: "Settings", key: "settings", icon: Cog },
    ],
  },
];
const all = nav.flatMap((g) => g.items);
const route = () =>
  location.hash.slice(2).split("?")[0].split("/")[0] || "overview";

function App() {
  const [prepared, setPrepared] = useState<{
    workers: number;
    agents: number;
  }>();
  const [setup, setSetup] = useState<boolean>(),
    [me, setMe] = useState<Account | null>(),
    [catalog, setCatalog] = useState<Catalog>(),
    [error, setError] = useState("");
  const [pid, setPid] = useState(localStorage.getItem("adc-project") || "");
  const [health, setHealth] = useState<{ version: string; status: string }>();
  const reload = useCallback(async () => {
    const [who, spec] = await Promise.all([
      api<Account>(root + "/me"),
      api<Catalog>(root + "/catalog"),
    ]);
    setMe(who);
    setCatalog(spec);
    setSetup(false);
  }, []);
  useEffect(() => {
    const expired = () => setMe(null);
    window.addEventListener("adc:expired", expired);
    Promise.all([
      api<{
        initialized: boolean;
        prepared?: { workers: number; agents: number };
      }>(root + "/setup"),
      api<{ version: string; status: string }>("/healthz"),
    ])
      .then(async ([data, h]) => {
        setHealth(h);
        setPrepared(data.prepared);
        setSetup(!data.initialized);
        if (data.initialized) {
          try {
            await reload();
          } catch {
            setMe(null);
          }
        } else setMe(null);
      })
      .catch((e) => setError(message(e)));
    return () => window.removeEventListener("adc:expired", expired);
  }, [reload]);
  function choose(id: string) {
    localStorage.setItem("adc-project", id);
    setPid(id);
    go("overview");
  }
  async function signout() {
    await api(root + "/logout", "POST");
    setMe(null);
    go("overview");
  }
  if (error)
    return (
      <div className="center">
        <ErrorLine text={error} />
        <button onClick={() => location.reload()}>Try again</button>
      </div>
    );
  if (setup === undefined || me === undefined || !health) return <Wait />;
  if (!me || !catalog)
    return <Auth setup={setup} prepared={prepared} done={reload} />;
  const project = me.projects.find((r) => r.id === pid) || me.projects[0];
  if (!project)
    return (
      <div className="center">
        <h1>No project access</h1>
        <p>Ask an owner to add your local account.</p>
        <button onClick={signout}>Sign out</button>
      </div>
    );
  return (
    <Workspace
      key={project.id}
      {...{ project, me, catalog, choose, reload, signout, health }}
    />
  );
}

function Workspace({
  project,
  me,
  catalog,
  choose,
  reload,
  signout,
  health,
}: {
  project: Project;
  me: Account;
  catalog: Catalog;
  choose: (id: string) => void;
  reload: () => Promise<void>;
  signout: () => void;
  health: { version: string; status: string };
}) {
  const [overview, setOverview] = useState<Overview>(),
    [error, setError] = useState(""),
    [revision, refreshState] = useState(0);
  const [modal, setModal] = useState<{
    name: string;
    body: ReactNode;
    wide?: boolean;
    key: string;
  }>();
  const [notice, notify] = useState(""),
    [page, pick] = useState(route),
    [drawer, open] = useState(false);
  const [consent, setConsent] = useState(
    new URLSearchParams(location.search).get("consent"),
  );
  const [search, setSearch] = useState("");
  const p = root + "/projects/" + project.id;
  const manage = project.role === "owner";
  const showAlerts = manage && me.personal_clients.length > 0;
  const browser = useBrowserAlerts(p, showAlerts);
  const dispatch = manage || project.role === "operator";
  const approve = manage || project.role === "reviewer";
  const refresh = useCallback(() => refreshState((v) => v + 1), []);
  const close = () => setModal(undefined);
  const show = (name: string, body: ReactNode, wide = false) =>
    setModal({ name, body, wide, key: crypto.randomUUID() });
  useEffect(() => {
    const reset = () => {
      pick(route());
      refresh();
      open(false);
      close();
      setSearch("");
      window.scrollTo(0, 0);
    };
    const keyHandler = (e: KeyboardEvent) => {
      if (e.key === "Escape") open(false);
      if ((e.ctrlKey || e.metaKey) && e.key === "k") {
        e.preventDefault();
        if (document.querySelector("dialog[open]")) return;
        document.getElementById("global-search")?.focus();
      }
    };
    const timer = setInterval(() => {
      if (!document.hidden) refresh();
    }, 6000);
    window.addEventListener("hashchange", reset);
    window.addEventListener("keydown", keyHandler);
    return () => {
      window.removeEventListener("hashchange", reset);
      window.removeEventListener("keydown", keyHandler);
      clearInterval(timer);
    };
  }, [refresh]);
  useEffect(() => {
    let live = true;
    api<Overview>(p + "/overview")
      .then((data) => {
        if (live) {
          setOverview(data);
          setError("");
        }
      })
      .catch((e) => {
        if (live) setError(message(e));
      });
    return () => {
      live = false;
    };
  }, [p, revision]);
  useEffect(() => {
    if (notice) {
      const t = setTimeout(() => notify(""), 5000);
      return () => clearTimeout(t);
    }
  }, [notice]);
  const visible = (item: { key: string }) =>
    (item.key !== "alerts" || showAlerts) &&
    (item.key !== "enterprise" || manage);
  const current = all.find((i) => i.key === page && visible(i)) ?? all[0];
  useEffect(() => {
    document.title = current.name + " · " + project.name + " · ADC";
  }, [current, project]);
  if (!overview)
    return (
      <div className="center">
        <Wait error={error} />
        {error && <button onClick={refresh}>Retry</button>}
      </div>
    );
  const count = overview.counts.approvals;
  const pages: Record<string, ReactNode> = {
    overview: <OverviewPage />,
    desk: <Workboard />,
    tasks: location.hash.startsWith("#/tasks/") ? (
      <TaskDetail id={location.hash.split("/")[2]} />
    ) : (
      <TaskPage />
    ),
    agents: <Agents />,
    connections: <Connections />,
    enterprise: manage ? <Enterprise /> : null,
    workers: <Workers />,
    approvals: <Approvals />,
    alerts: showAlerts ? <Alerts browser={browser} /> : null,
    logs: <Audit />,
    settings: <Settings />,
    guide: <Guide />,
  };
  const content = pages[page] || pages.overview;
  return (
    <Desk.Provider
      value={{
        me,
        project,
        overview,
        catalog,
        p,
        revision,
        manage,
        dispatch,
        approve,
        refresh,
        reload,
        notify,
        show,
        close,
        choose,
        signout,
      }}
    >
      <div className="app">
        {drawer && (
          <button
            className="scrim"
            onClick={() => open(false)}
            aria-label="Hide navigation"
          />
        )}
        <nav className={"sidebar" + (drawer ? " open" : "")}>
          <div className="nav-header">
            <a href="#/overview">
              <Brand />
            </a>
            <button
              className="icon mobile"
              aria-label="Close navigation"
              onClick={() => open(false)}
            >
              <X />
            </button>
          </div>
          <button
            className="project"
            onClick={() => show("Switch project", <Projects />)}
          >
            <span>
              <FolderKanban size={18} />
            </span>
            <b>{project.name}</b>
            <ChevronsUpDown size={15} />
          </button>
          {nav.map((group) => (
            <section key={group.section}>
              <div className="nav-label">{group.section}</div>
              {group.items.filter(visible).map(({ name, key, icon: Icon }) => (
                <a
                  href={"#/" + key}
                  className={page === key ? "active" : ""}
                  key={key}
                  onClick={() => open(false)}
                >
                  <Icon />
                  {name}
                  {key === "approvals" && count > 0 && <em>{count}</em>}
                </a>
              ))}
            </section>
          ))}
          <div className="nav-bottom">
            {manage && (
              <a href="#/guide" className={page === "guide" ? "active" : ""}>
                <CircleHelp />
                Setup guide
              </a>
            )}
            <div className="version">
              <span>ADC {health.version}</span>
              <span>
                <i />
                {health.status === "ok" ? "Self-hosted" : "Fenced"}
              </span>
            </div>
          </div>
          <div className="user">
            <Avatar name={me.name} />
            <div>
              <strong>{me.name}</strong>
              <small>{project.role}</small>
            </div>
            <button
              className="icon"
              title="Sign out"
              aria-label="Sign out"
              onClick={signout}
            >
              <LogOut size={17} />
            </button>
          </div>
        </nav>
        <main className="main">
          <header className="top">
            <div className="row">
              <button
                className="mobile icon"
                aria-label="Open navigation"
                onClick={() => open(true)}
              >
                <Menu />
              </button>
              <span className="crumb">
                {project.name}
                <ChevronRight size={14} />
              </span>
              <b>{page === "guide" ? "Setup guide" : current.name}</b>
            </div>
            <div className="row">
              <form
                className="search"
                onSubmit={(e) => {
                  e.preventDefault();
                  go("tasks?q=" + encodeURIComponent(search.trim()));
                }}
              >
                <Search size={16} />
                <input
                  id="global-search"
                  type="search"
                  aria-label="Search tasks"
                  placeholder="Search"
                  value={search}
                  onChange={(e) => setSearch(e.target.value)}
                />
                <kbd>
                  <Command size={11} /> K
                </kbd>
              </form>
              <button
                className="icon refresh"
                title={"Updated " + fullTime(overview.as_of)}
                onClick={refresh}
              >
                <RefreshCw size={15} />
                <span>{age(overview.as_of)}</span>
              </button>
              <button
                className="icon bell"
                title="Approvals"
                onClick={() => go("approvals")}
              >
                <Bell size={19} />
                {count > 0 && <i />}
              </button>
            </div>
          </header>
          <div className="page" key={location.hash}>
            {health.status === "fenced" && (
              <div className="notice warn">
                Restored copy · Execution and writes are locked until offline
                activation.
              </div>
            )}
            {error && (
              <ErrorLine
                text={
                  "Updates paused. Last refresh " +
                  fullTime(overview.as_of) +
                  ". " +
                  error
                }
              />
            )}
            {content}
          </div>
        </main>
        {notice && (
          <div role="status" className="toast">
            <Check size={17} />
            {notice}
            <button
              className="icon"
              onClick={() => notify("")}
              aria-label="Dismiss"
            >
              <X size={16} />
            </button>
          </div>
        )}
        {modal && (
          <Modal
            key={modal.key}
            name={modal.name}
            close={close}
            wide={modal.wide}
          >
            {modal.body}
          </Modal>
        )}
        {consent && (
          <Modal
            name="Authorize MCP access"
            wide
            close={() => {
              history.replaceState(null, "", "/" + location.hash);
              setConsent(null);
            }}
          >
            <Consent pending={consent} />
          </Modal>
        )}
      </div>
    </Desk.Provider>
  );
}

function Projects() {
  const { me, project, show, choose, close } = useDesk();
  return (
    <div className="stack">
      {me.projects.map((p) => (
        <button
          className="linkrow"
          key={p.id}
          onClick={() => {
            choose(p.id);
            close();
          }}
        >
          <span>
            <b>{p.name}</b>
            <small>
              {p.role} ·{" "}
              {p.pilots_only
                ? "Pilot sandbox · Writes blocked"
                : "Standard project"}
            </small>
          </span>
          {p.id === project.id && <Check />}
        </button>
      ))}
      {me.admin && (
        <button
          className="primary"
          onClick={() => show("Create project", <ProjectForm />)}
        >
          <Plus />
          New project
        </button>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
