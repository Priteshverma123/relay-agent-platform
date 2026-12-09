import {
  Bot, FlaskConical, Hand, Home, ListChecks, LogOut, Moon, Send, Settings, ShieldCheck, Sun, Waypoints, Workflow,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { NavLink } from "react-router-dom";
import { useApp } from "../App";
import { api } from "../lib/api";
import { useFetch } from "../lib/hooks";
import { Badge, cx } from "./ui";

export function Layout({ children }: { children: ReactNode }) {
  const { logout } = useApp();
  const info = useFetch(() => api.get<any>("/v1/system/info"), []);
  const pending = useFetch(() => api.get<any[]>("/v1/approvals?status=pending"), [], 5000);
  const [dark, setDark] = useState(document.documentElement.classList.contains("dark"));
  const toggleTheme = () => {
    const next = !dark;
    setDark(next);
    document.documentElement.classList.toggle("dark", next);
    try { localStorage.setItem("relay.theme", next ? "dark" : "light"); } catch { /* ignore */ }
  };
  const nPending = pending.data?.length ?? 0;

  const NAV: { section: string; items: { to: string; label: string; icon: ReactNode; badge?: ReactNode }[] }[] = [
    { section: "", items: [{ to: "/", label: "Home", icon: <Home className="h-4 w-4" /> }] },
    {
      section: "Operate",
      items: [
        { to: "/runs", label: "Runs", icon: <ListChecks className="h-4 w-4" /> },
        { to: "/approvals", label: "Approvals", icon: <Hand className="h-4 w-4" />, badge: nPending ? <Badge tone="violet">{nPending}</Badge> : null },
        { to: "/scenarios", label: "Demo scenarios", icon: <FlaskConical className="h-4 w-4" /> },
        { to: "/outbox", label: "Outbox", icon: <Send className="h-4 w-4" /> },
      ],
    },
    {
      section: "Build",
      items: [
        { to: "/agents", label: "Agents & policies", icon: <Bot className="h-4 w-4" /> },
        { to: "/workflows", label: "Workflows", icon: <Workflow className="h-4 w-4" /> },
      ],
    },
    {
      section: "Govern",
      items: [
        { to: "/security", label: "Security", icon: <ShieldCheck className="h-4 w-4" /> },
        { to: "/settings", label: "Settings", icon: <Settings className="h-4 w-4" /> },
      ],
    },
  ];

  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-r border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
        <div className="flex h-14 items-center gap-2 border-b border-zinc-200 px-4 dark:border-zinc-800">
          <div className="flex h-7 w-7 items-center justify-center rounded-md bg-brand-500 text-white"><Waypoints className="h-4 w-4" /></div>
          <div className="text-sm font-semibold">Relay Console</div>
        </div>
        <nav className="flex-1 overflow-y-auto px-2 py-3">
          {NAV.map((g) => (
            <div key={g.section} className="mb-3">
              {g.section && <div className="px-2 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-zinc-400">{g.section}</div>}
              {g.items.map((it) => (
                <NavLink key={it.to} to={it.to} end={it.to === "/"}
                  className={({ isActive }) => cx("flex items-center gap-2.5 rounded-md px-2 py-1.5 text-sm",
                    isActive ? "bg-zinc-100 font-medium text-zinc-900 dark:bg-zinc-800 dark:text-zinc-50"
                      : "text-zinc-600 hover:bg-zinc-50 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800/60")}>
                  {it.icon}<span className="flex-1">{it.label}</span>{it.badge}
                </NavLink>
              ))}
            </div>
          ))}
        </nav>
        <div className="space-y-2 border-t border-zinc-200 p-3 text-xs dark:border-zinc-800">
          <div className="flex items-center justify-between">
            <span className="text-zinc-500">LLM</span>
            {info.data ? (info.data.llm?.mode === "mock" ? <Badge tone="amber">deterministic mock</Badge> : <Badge tone="green">{info.data.llm?.mode ?? "gateway"}</Badge>) : <Badge>…</Badge>}
          </div>
          <div className="flex items-center justify-between">
            <span className="text-zinc-500">Integrations</span>
            {info.data ? (Object.values(info.data.integrations ?? {}).some((v: any) => String(v).startsWith("live")) ? <Badge tone="green">live</Badge> : <Badge tone="gray">dry-run</Badge>) : <Badge>…</Badge>}
          </div>
          <div className="flex items-center justify-between pt-1">
            <button onClick={toggleTheme} className="flex items-center gap-1.5 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}{dark ? "Light" : "Dark"}
            </button>
            <button onClick={logout} className="flex items-center gap-1.5 text-zinc-500 hover:text-zinc-800 dark:hover:text-zinc-200">
              <LogOut className="h-3.5 w-3.5" />Sign out
            </button>
          </div>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 shrink-0 items-center justify-between border-b border-zinc-200 bg-white px-6 dark:border-zinc-800 dark:bg-zinc-900">
          <div className="text-sm text-zinc-500">tenant <span className="font-mono text-zinc-800 dark:text-zinc-200">demo</span></div>
          <div className="flex items-center gap-3 text-xs text-zinc-500">
            {nPending > 0 && <NavLink to="/approvals" className="flex items-center gap-1.5 rounded-md bg-violet-50 px-2 py-1 font-medium text-violet-700 dark:bg-violet-950 dark:text-violet-300"><Hand className="h-3.5 w-3.5" />{nPending} waiting for you</NavLink>}
            <span>v{info.data?.version ?? "…"}</span>
          </div>
        </header>
        <main className="min-h-0 flex-1 overflow-y-auto p-6">{children}</main>
      </div>
    </div>
  );
}
