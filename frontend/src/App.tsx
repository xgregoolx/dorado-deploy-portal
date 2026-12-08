import { lazy, Suspense } from "react";
import { Route, Switch } from "wouter";
import { AppShell } from "@/components/layout/AppShell";
import { Skeleton } from "@/components/ui/skeleton";
import { ProjectPage } from "@/features/project/ProjectPage";

// Page baie (dessins SVG) chargée à la première ouverture d'une baie.
const BayPage = lazy(() => import("@/features/bay/BayPage").then((m) => ({ default: m.BayPage })));
const HyperMetroPage = lazy(() => import("@/features/replication/HyperMetroPage").then((m) => ({ default: m.HyperMetroPage })));
const HyperReplicationPage = lazy(() => import("@/features/replication/HyperReplicationPage").then((m) => ({ default: m.HyperReplicationPage })));
const DeployPage = lazy(() => import("@/features/deploy/DeployPage").then((m) => ({ default: m.DeployPage })));
const SwitchPage = lazy(() => import("@/features/switch/SwitchPage").then((m) => ({ default: m.SwitchPage })));

export function App() {
  return (
    <AppShell>
      <Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <Switch>
          <Route path="/">
            <ProjectPage />
          </Route>
          <Route path="/bay/:id">{(params) => <BayPage bayId={params.id} />}</Route>
          <Route path="/switch/:id">{(params) => <SwitchPage switchId={params.id} />}</Route>
          <Route path="/switch">
            <SwitchPage />
          </Route>
          <Route path="/deploy">
            <DeployPage />
          </Route>
          <Route path="/hypermetro">
            <HyperMetroPage />
          </Route>
          <Route path="/hyperreplication">
            <HyperReplicationPage />
          </Route>
          <Route>
            <ProjectPage />
          </Route>
        </Switch>
      </Suspense>
    </AppShell>
  );
}
