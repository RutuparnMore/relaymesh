import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { LandingGate } from "./pages/LandingGate";
import { ObserverConsole } from "./pages/ObserverConsole";
import { ObserverLogin } from "./pages/ObserverLogin";
import { TeamAdmin } from "./pages/TeamAdmin";
import { TeamWorkspace } from "./pages/TeamWorkspace";
import { WorkspaceLogin } from "./pages/WorkspaceLogin";

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<LandingGate />} />
        <Route path="/workspace/login" element={<WorkspaceLogin />} />
        <Route path="/workspace" element={<TeamWorkspace />} />
        <Route path="/workspace/admin" element={<TeamAdmin />} />
        <Route path="/observer/login" element={<ObserverLogin />} />
        <Route path="/observer" element={<ObserverConsole />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </BrowserRouter>
  );
}
