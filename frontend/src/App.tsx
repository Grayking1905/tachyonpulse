import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { Layout } from "./components/Layout";
import Alerts from "./pages/Alerts";
import AsyncInspector from "./pages/AsyncInspector";
import Differential from "./pages/Differential";
import FoldedProfile from "./pages/FoldedProfile";
import HungSnapshots from "./pages/HungSnapshots";
import LiveProfiler from "./pages/LiveProfiler";
import Overview from "./pages/Overview";
import ApplicationReport from "./pages/ApplicationReport";
import PIDMonitor from "./pages/PIDMonitor";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";
import Snapshots from "./pages/Snapshots";
import ThreadInspector from "./pages/ThreadInspector";

export default function App() {
  const { search } = useLocation();
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={new URLSearchParams(search).has("profile")
          ? <Navigate to={"/overview"+search} replace/> : <ApplicationReport />} />
        <Route path="overview" element={<Overview />} />
        <Route path="monitor" element={<PIDMonitor />} />
        <Route path="live" element={<LiveProfiler />} />
        <Route path="async" element={<AsyncInspector />} />
        <Route path="threads" element={<ThreadInspector />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="diff" element={<Differential />} />
        <Route path="folded" element={<FoldedProfile />} />
        <Route path="snapshots" element={<Snapshots />} />
        <Route path="hung" element={<HungSnapshots />} />
        <Route path="reports" element={<Reports />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<div className="empty"><h3>Page not found</h3></div>} />
      </Route>
    </Routes>
  );
}
