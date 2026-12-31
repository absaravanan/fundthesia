import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router";
import App from "./App";
import { workspaceBase } from "./workspace";
import { AppProvider } from "./context";
import "./index.css";
import "./workspace.css";
import { PageBoundary } from "./components/PageBoundary";
import { recoverPreload } from "./recovery";

window.addEventListener("vite:preloadError", (event) => {
  const build = document.querySelector<HTMLScriptElement>('script[type="module"]')?.src ?? location.pathname;
  recoverPreload(event, sessionStorage, build, () => location.reload());
});

ReactDOM.createRoot(document.getElementById("root")!).render(
  <React.StrictMode>
    <BrowserRouter basename={workspaceBase() || "/"}>
      <PageBoundary><AppProvider><App /></AppProvider></PageBoundary>
    </BrowserRouter>
  </React.StrictMode>,
);
