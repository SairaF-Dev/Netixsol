import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { HashRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource/inter/400.css";
import "@fontsource/inter/500.css";
import "@fontsource/inter/600.css";
import "@fontsource/inter/700.css";
import "@fontsource/space-grotesk/600.css";
import "@fontsource/space-grotesk/700.css";
import "./styles.css";
import App from "./App";
import { AnalystProvider, ToastProvider } from "./ui";

const qc = new QueryClient({ defaultOptions: { queries: { staleTime: 15_000, retry: 1, refetchOnWindowFocus: false } } });

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={qc}>
      <AnalystProvider>
        <ToastProvider>
          {/* hash routes (/#/incidents) so the API keeps its own /incidents path on the same port */}
          <HashRouter><App /></HashRouter>
        </ToastProvider>
      </AnalystProvider>
    </QueryClientProvider>
  </StrictMode>,
);
