import { createContext, useContext, useEffect, useState } from "react";
import { Navigate, Route, Routes, useNavigate } from "react-router-dom";
import { getSession, setSession, type Session } from "./lib/api";
import { Layout } from "./components/Layout";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Runs from "./pages/Runs";
import RunDetail from "./pages/RunDetail";
import Approvals from "./pages/Approvals";
import Scenarios from "./pages/Scenarios";
import Outbox from "./pages/Outbox";
import Agents from "./pages/Agents";
import Workflows from "./pages/Workflows";
import Security from "./pages/Security";
import Settings from "./pages/Settings";

type Ctx = { session: Session; logout: () => void };
const AppCtx = createContext<Ctx | null>(null);
export const useApp = () => useContext(AppCtx)!;

export default function App() {
  const [session, setS] = useState<Session | null>(getSession());
  const nav = useNavigate();

  useEffect(() => {
    const onUnauth = () => { setSession(null); setS(null); };
    window.addEventListener("relay:unauthorized", onUnauth);
    return () => window.removeEventListener("relay:unauthorized", onUnauth);
  }, []);

  if (!session) {
    return <Login onLogin={(s) => { setSession(s); setS(s); nav("/"); }} />;
  }
  const logout = () => { setSession(null); setS(null); };

  return (
    <AppCtx.Provider value={{ session, logout }}>
      <Layout>
        <Routes>
          <Route path="/" element={<Home />} />
          <Route path="/runs" element={<Runs />} />
          <Route path="/runs/:runId" element={<RunDetail />} />
          <Route path="/approvals" element={<Approvals />} />
          <Route path="/scenarios" element={<Scenarios />} />
          <Route path="/outbox" element={<Outbox />} />
          <Route path="/agents" element={<Agents />} />
          <Route path="/agents/:name" element={<Agents />} />
          <Route path="/workflows" element={<Workflows />} />
          <Route path="/workflows/:name" element={<Workflows />} />
          <Route path="/security" element={<Security />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="*" element={<Navigate to="/" />} />
        </Routes>
      </Layout>
    </AppCtx.Provider>
  );
}
