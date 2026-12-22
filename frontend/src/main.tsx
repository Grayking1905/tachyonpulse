import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import App from "./App";
import { ProfilingProvider } from "./hooks/useProfiling";
import "./styles/office.css";
import "./styles/dashboard.css";
import "./styles/workspace.css";
import { ThemeProvider } from "./theme/ThemeProvider";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ThemeProvider>
      <ProfilingProvider>
        <BrowserRouter>
          <App />
        </BrowserRouter>
      </ProfilingProvider>
    </ThemeProvider>
  </StrictMode>,
);
