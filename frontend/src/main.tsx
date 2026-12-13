import React from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter } from "react-router-dom";

import { App } from "@/App";
import { StudioProvider } from "@/state/StudioContext";
import "@/index.css";

const root = document.getElementById("root");
if (!root) {
  throw new Error("No se encontró el elemento #root");
}

ReactDOM.createRoot(root).render(
  <React.StrictMode>
    <BrowserRouter>
      <StudioProvider>
        <App />
      </StudioProvider>
    </BrowserRouter>
  </React.StrictMode>,
);
