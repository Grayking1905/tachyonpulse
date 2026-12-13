import { Route, Routes } from "react-router-dom";
import { Layout } from "./components/Layout";
import Alerts from "./pages/Alerts";
import AsyncInspector from "./pages/AsyncInspector";
import Differential from "./pages/Differential";
import HungSnapshots from "./pages/HungSnapshots";
import LiveProfiler from "./pages/LiveProfiler";
import Overview from "./pages/Overview";
import Reports from "./pages/Reports";
import Settings from "./pages/Settings";
import Snapshots from "./pages/Snapshots";
import ThreadInspector from "./pages/ThreadInspector";

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Overview />} />
        <Route path="live" element={<LiveProfiler />} />
        <Route path="async" element={<AsyncInspector />} />
        <Route path="threads" element={<ThreadInspector />} />
        <Route path="alerts" element={<Alerts />} />
        <Route path="diff" element={<Differential />} />
        <Route path="snapshots" element={<Snapshots />} />
        <Route path="hung" element={<HungSnapshots />} />
        <Route path="reports" element={<Reports />} />
        <Route path="settings" element={<Settings />} />
        <Route path="*" element={<div className="empty"><h3>Page not found</h3></div>} />
      </Route>
    </Routes>
  );
}
