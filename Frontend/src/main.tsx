import { StrictMode, type JSX } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import "@fontsource/noto-sans/400.css";
import "@fontsource/noto-sans/500.css";
import "@fontsource/noto-sans/600.css";
import "@fontsource/noto-sans-tamil/400.css";
import "@fontsource/noto-sans-tamil/500.css";
import "@fontsource/noto-sans-tamil/600.css";
import "@fontsource/noto-sans-devanagari/400.css";
import "@fontsource/noto-sans-devanagari/500.css";
import "@fontsource/noto-sans-devanagari/600.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/components.css";
import "./styles/motion.css";
import "./i18n";
import { ApiError } from "./api/http";
import { AuthProvider } from "./auth/AuthContext";
import { StepUpProvider } from "./auth/StepUp";
import App from "./app/App";
import { MOCK_API } from "./config";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000,
      refetchOnWindowFocus: false,
      // Don't retry client errors (403/404/409/422); retry flaky network once, and a rate limit (429) twice,
      // waiting for the backend's one-minute window to move on.
      retry: (count, err) => (err instanceof ApiError && err.status === 429 ? count < 2 : !(err instanceof ApiError && err.status < 500) && count < 1),
      retryDelay: (count, err) => (err instanceof ApiError && err.status === 429 ? 10_000 * (count + 1) : Math.min(1000 * 2 ** count, 8000)),
    },
    mutations: { retry: false },
  },
});

async function start() {
  let Toggle: (() => JSX.Element) | null = null;
  if (MOCK_API) {
    const { installMockApi } = await import("./api/mock/handler");
    installMockApi();
    Toggle = (await import("./components/MockDataToggle")).default;
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <QueryClientProvider client={queryClient}>
        <BrowserRouter>
          <AuthProvider>
            <StepUpProvider>
              <App />
              {Toggle && <Toggle />}
            </StepUpProvider>
          </AuthProvider>
        </BrowserRouter>
      </QueryClientProvider>
    </StrictMode>,
  );
}

void start();
