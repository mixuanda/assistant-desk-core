import {
  createContext,
  useContext,
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import {
  AlertCircle,
  ArrowRight,
  Check,
  ChevronLeft,
  ChevronRight,
  Copy,
  Inbox,
  LoaderCircle,
  X,
} from "lucide-react";
import type { Account, Item, Project, Overview, Catalog } from "./types";

export const root = "/api/v1";
export function requestId() {
  return crypto.randomUUID();
}
export async function api<T = unknown>(
  path: string,
  method = "GET",
  body?: unknown,
  key?: string,
): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: {
      "X-ADC-Client": "dashboard",
      ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(key ? { "Idempotency-Key": key } : {}),
    },
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const result = await response.json().catch(() => null);
  if (!response.ok) {
    if (response.status === 401 && path !== root + "/login")
      window.dispatchEvent(new Event("adc:expired"));
    throw new Error(
      result?.detail || "Request failed (HTTP " + response.status + ").",
    );
  }
  return result;
}
export const message = (err: unknown) =>
  err instanceof Error ? err.message : "Unexpected error.";
export const go = (page: string) => {
  window.location.hash = "#/" + page;
};
export const short = (id?: string) =>
  id ? (id.length > 17 ? id.slice(0, 4) + "…" + id.slice(-7) : id) : "Unknown";
export const nameOf = (rows: Item[], id?: string) =>
  rows.find((r) => r.id === id)?.name ?? short(id);
export const fullTime = (value?: number) =>
  value ? new Date(value * 1000).toLocaleString() : "Unknown";
export const age = (value?: number) => {
  if (!value) return "Unknown";
  const s = Math.max(0, Math.floor(Date.now() / 1000 - value));
  return s < 10
    ? "Just now"
    : s < 60
      ? s + "s ago"
      : s < 3600
        ? Math.floor(s / 60) + "m ago"
        : s < 86400
          ? Math.floor(s / 3600) + "h ago"
          : Math.floor(s / 86400) + "d ago";
};
export const split = (text: string) =>
  text
    .split(",")
    .map((v) => v.trim())
    .filter(Boolean);
export const val = (form: FormData, key: string) =>
  String(form.get(key) ?? "").trim();
export const list = (form: FormData, key: string) =>
  form.getAll(key).map(String);
export const pretty = (val: string) =>
  val.replaceAll("_", " ").replaceAll(".", " · ");
export const sizes = (n?: number) =>
  n != null ? (n / 1024 ** 3).toFixed(1) + " GiB" : "Unknown";
export const titleCase = (s: string) =>
  s.charAt(0).toUpperCase() + pretty(s.slice(1));
type Context = {
  me: Account;
  project: Project;
  overview: Overview;
  catalog: Catalog;
  p: string;
  revision: number;
  manage: boolean;
  dispatch: boolean;
  approve: boolean;
  refresh: () => void;
  reload: () => Promise<void>;
  notify: (text: string) => void;
  show: (name: string, body: ReactNode, wide?: boolean) => void;
  close: () => void;
  choose: (id: string) => void;
  signout: () => void;
};
export const Desk = createContext<Context>(null!);
export const useDesk = () => useContext(Desk);
export function useResource<T>(
  path: string | null,
  refreshWhen?: (value: T) => boolean,
) {
  const { revision } = useDesk();
  const [data, setData] = useState<{ key: string; value: T }>();
  const [error, setError] = useState("");
  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    function load() {
      if (!path) return;
      api<T>(path)
        .then((value) => {
          if (alive) {
            setData({ key: path, value });
            setError("");
            if (refreshWhen?.(value)) timer = window.setTimeout(load, 900);
          }
        })
        .catch((e) => {
          if (alive) setError(message(e));
        });
    }
    load();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [revision, path, refreshWhen]);
  return { data: data && data.key === path ? data.value : undefined, error };
}
export function usePaged<T>(path: string | null, size = 25) {
  const [state, set] = useState<{ path: string | null; cursors: number[] }>({
    path,
    cursors: [0],
  });
  const cursors = state.path === path ? state.cursors : [0];
  const { data: rows, error } = useResource<(T & { cursor: number })[]>(
    path
      ? path +
          (path.includes("?") ? "&" : "?") +
          "limit=" +
          (size + 1) +
          "&before=" +
          cursors.at(-1)
      : null,
  );
  const next = !!rows && rows.length > size;
  const pager = (next || cursors.length > 1) && (
    <div className="pager">
      <small>Page {cursors.length}</small>
      <button
        className="icon"
        aria-label="Previous page"
        disabled={cursors.length === 1}
        onClick={() => set({ path, cursors: cursors.slice(0, -1) })}
      >
        <ChevronLeft />
      </button>
      <button
        className="icon"
        aria-label="Next page"
        disabled={!next}
        onClick={() =>
          rows && set({ path, cursors: [...cursors, rows[size - 1].cursor] })
        }
      >
        <ChevronRight />
      </button>
    </div>
  );
  return { data: rows?.slice(0, size), error, pager };
}
export function Brand({ small = false }: { small?: boolean }) {
  return (
    <div className="brand">
      <svg viewBox="0 0 40 40" fill="none" aria-hidden>
        <path
          fill="currentColor"
          d="M17 3a3.5 3.5 0 016 0l16 29a3.4 3.4 0 01-3 5h-7l-9-17-9 17H4a3.4 3.4 0 01-3-5L17 3Z"
        />
        <path fill="#66d4be" d="m20 27 5.4 10H14.6L20 27Z" />
      </svg>
      {!small && (
        <span>
          Assistant Desk <b>Core</b>
        </span>
      )}
    </div>
  );
}
export function Avatar({
  name,
  small = false,
}: {
  name: string;
  small?: boolean;
}) {
  const tint = Array.from(name).reduce((s, v) => s + v.charCodeAt(0), 0) % 6;
  return (
    <span
      aria-hidden
      className={"avatar color" + tint + (small ? " mini" : "")}
    >
      {name.slice(0, 2).toUpperCase()}
    </span>
  );
}
export function Badge({ value }: { value?: string }) {
  return (
    <span className={"badge state-" + (value || "unknown")}>
      <i />
      {titleCase(value || "unknown")}
    </span>
  );
}
export function ErrorLine({ text }: { text?: string }) {
  return text ? (
    <div role="alert" className="notice error">
      <AlertCircle size={17} />
      <span>{text}</span>
    </div>
  ) : null;
}
export function Wait({ error }: { error?: string }) {
  return error ? (
    <ErrorLine text={error} />
  ) : (
    <div role="status" className="wait">
      <LoaderCircle className="spin" size={18} />
      Loading…
    </div>
  );
}
export function Empty({
  title,
  body,
  action,
}: {
  title: string;
  body?: string;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      <div>
        <Inbox size={23} />
      </div>
      <strong>{title}</strong>
      {body && <p>{body}</p>}
      {action}
    </div>
  );
}
export function Heading({
  title,
  detail,
  children,
}: {
  title: string;
  detail?: string;
  children?: ReactNode;
}) {
  return (
    <header className="heading">
      <div>
        <h1>{title}</h1>
        {detail && <p>{detail}</p>}
      </div>
      <div className="actions">{children}</div>
    </header>
  );
}
export function Panel({
  title,
  children,
  aside,
  className = "",
}: {
  title?: ReactNode;
  children: ReactNode;
  aside?: ReactNode;
  className?: string;
}) {
  return (
    <section className={"panel " + className}>
      {title && (
        <div className="panel-title">
          <h2>{title}</h2>
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}
export function See({
  to,
  label = "View all",
}: {
  to: string;
  label?: string;
}) {
  return (
    <a className="see" href={"#/" + to}>
      {label}
      <ArrowRight size={14} />
    </a>
  );
}
export function Tabs({
  items,
  active,
  change,
}: {
  items: string[];
  active: string;
  change: (v: string) => void;
}) {
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const nav = bar.current;
    const selected = nav?.querySelector<HTMLButtonElement>(".selected");
    if (!nav || !selected) return;
    const reveal = () => {
      if (nav.scrollWidth <= nav.clientWidth) return;
      const outer = nav.getBoundingClientRect();
      const inner = selected.getBoundingClientRect();
      if (inner.left < outer.left || inner.right > outer.right)
        nav.scrollLeft +=
          inner.left - outer.left - (outer.width - inner.width) / 2;
    };
    reveal();
    const observer = new ResizeObserver(reveal);
    observer.observe(nav);
    observer.observe(selected);
    return () => observer.disconnect();
  }, [active]);
  return (
    <div className="tabs" ref={bar}>
      {items.map((t) => (
        <button
          key={t}
          className={t === active ? "selected" : ""}
          aria-current={t === active ? "page" : undefined}
          onClick={() => change(t)}
        >
          {t}
        </button>
      ))}
    </div>
  );
}
export function CopyText({
  text,
  secret = false,
}: {
  text: string;
  secret?: boolean;
}) {
  const [done, set] = useState(false);
  return (
    <div className={"copytext" + (secret ? " secret" : "")}>
      <code>{text}</code>
      <button
        type="button"
        title="Copy"
        aria-label="Copy"
        className="icon"
        onClick={async () => {
          await navigator.clipboard.writeText(text);
          set(true);
          setTimeout(() => set(false), 1600);
        }}
      >
        {done ? <Check size={16} /> : <Copy size={16} />}
      </button>
    </div>
  );
}
export function Reveal({ value, detail }: { value: string; detail: string }) {
  const { close } = useDesk();
  return (
    <div className="stack">
      <p>{detail}</p>
      <CopyText text={value} secret />
      <div className="notice">
        This value is shown only once. Store it in a private credential manager.
      </div>
      <button className="primary" onClick={close}>
        Done
      </button>
    </div>
  );
}
export function Json({ value }: { value: unknown }) {
  return <pre>{JSON.stringify(value, null, 2)}</pre>;
}
export function KeyValues({ items }: { items: Record<string, ReactNode> }) {
  return (
    <dl>
      {Object.entries(items).map(([k, v]) => (
        <div key={k}>
          <dt>{k}</dt>
          <dd>{v ?? "Unknown"}</dd>
        </div>
      ))}
    </dl>
  );
}
export function Modal({
  name,
  children,
  close,
  wide,
}: {
  name: string;
  children: ReactNode;
  close: () => void;
  wide?: boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const el = ref.current!;
    el.showModal();
    return () => el.close();
  }, []);
  return (
    <dialog
      ref={ref}
      aria-labelledby={id}
      onCancel={(e) => {
        e.preventDefault();
        close();
      }}
      className={wide ? "wide" : ""}
    >
      <div className="dialog-head">
        <h2 id={id}>{name}</h2>
        <button aria-label="Close" className="icon" onClick={close}>
          <X size={19} />
        </button>
      </div>
      <div className="dialog-body">{children}</div>
    </dialog>
  );
}
export function Form({
  submit,
  children,
  label = "Save",
  danger = false,
  disabled = false,
}: {
  submit: (f: FormData) => Promise<void>;
  children: ReactNode;
  label?: string;
  danger?: boolean;
  disabled?: boolean;
}) {
  const { close } = useDesk();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function run(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await submit(new FormData(e.currentTarget));
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={run} className="stack">
      {children}
      <ErrorLine text={error} />
      <footer className="actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <button
          className={danger ? "danger" : "primary"}
          type="submit"
          disabled={busy || disabled}
        >
          {busy && <LoaderCircle size={16} className="spin" />}
          {label}
        </button>
      </footer>
    </form>
  );
}
export function Confirm({
  path,
  method = "POST",
  body,
  text,
  label = "Confirm",
  danger = false,
}: {
  path: string;
  method?: string;
  body?: unknown;
  text: string;
  label?: string;
  danger?: boolean;
}) {
  const { close, notify, refresh } = useDesk();
  return (
    <Form
      label={label}
      danger={danger}
      submit={async () => {
        await api(path, method, body);
        refresh();
        close();
        notify("Updated successfully");
      }}
    >
      <p>{text}</p>
    </Form>
  );
}
export function LinkRow({
  title,
  detail,
  action,
}: {
  title: ReactNode;
  detail?: ReactNode;
  action: () => void;
}) {
  return (
    <button className="linkrow" onClick={action}>
      <span>
        <strong>{title}</strong>
        {detail && <small>{detail}</small>}
      </span>
      <ChevronRight size={17} />
    </button>
  );
}
