import { createRouter, createRootRoute, createRoute, Navigate, Outlet } from "@tanstack/react-router";
import { OpsShell } from "./components/layout/OpsShell";
import { RunsPage } from "./routes/runs";
import { SourcesPage } from "./routes/sources";
import { HealthPage } from "./routes/health";
import { TelemetryPage } from "./routes/telemetry";
import { FailuresPage } from "./routes/failures";
import { OrchestratorPage } from "./routes/orchestrator";

const rootRoute = createRootRoute({ component: () => <OpsShell><Outlet /></OpsShell> });
const route = (path: string, component: () => JSX.Element) => createRoute({ getParentRoute: () => rootRoute, path, component });
const routeTree = rootRoute.addChildren([
  route("/", () => <Navigate to={"/runs" as never} replace />),
  route("/runs", RunsPage),
  route("/sources", SourcesPage),
  route("/health", HealthPage),
  route("/telemetry", TelemetryPage),
  route("/failures", FailuresPage),
  route("/orchestrator", OrchestratorPage),
]);
export const opsRouter = createRouter({ routeTree });
