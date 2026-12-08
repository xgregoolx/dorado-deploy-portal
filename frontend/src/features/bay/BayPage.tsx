import { Cpu, DatabaseBackup, HardDrive, KeyRound, Server, ShieldCheck } from "lucide-react";
import type { LucideIcon } from "lucide-react";
import { motion } from "motion/react";
import { useBayProgress, useProject } from "@/api/queries";
import { PageHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ConfigTab } from "@/features/config/ConfigTab";
import { HardwareTab } from "@/features/hardware/HardwareTab";
import { HostsTab } from "@/features/hosts/HostsTab";
import { InspectionTab } from "@/features/inspection/InspectionTab";
import { LunsTab } from "@/features/luns/LunsTab";
import { OpsTab } from "@/features/ops/OpsTab";
import { useT } from "@/i18n";
import { useHashTab } from "@/lib/hash-tab";

type TabKey = "hardware" | "config" | "hosts" | "luns" | "ops" | "inspection";
const TABS: TabKey[] = ["hardware", "config", "hosts", "luns", "ops", "inspection"];
// Ancre d'URL de chaque onglet (mêmes ancres que l'ancienne page baie).
const HASH: Record<TabKey, string> = { hardware: "materiel", config: "config", hosts: "hosts", luns: "luns", ops: "ops", inspection: "inspection" };
const ICONS: Record<TabKey, LucideIcon> = { hardware: Cpu, config: KeyRound, hosts: Server, luns: HardDrive, ops: DatabaseBackup, inspection: ShieldCheck };

export function BayPage({ bayId }: { bayId: string }) {
  const t = useT();
  const { data: project, isPending } = useProject();
  const [tab, setTab] = useHashTab<TabKey>(HASH, "hardware");
  const { data: progress } = useBayProgress(bayId);
  if (isPending) return <Skeleton className="h-12 w-72" />;
  const index = project?.bays.findIndex((b) => b.id === bayId) ?? -1;
  const bay = project && index >= 0 && index < project.bay_count ? project.bays[index] : undefined;
  if (!bay) return <p className="text-sm text-muted-foreground">{t.bay.unknown}</p>;

  return (
    <motion.div key={bayId} initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.25 }}>
      <PageHeader
        title={
          <span className="flex flex-wrap items-center gap-3">
            {bay.code}
            {bay.site && <Badge variant="secondary">{bay.site}</Badge>}
          </span>
        }
        description={
          <span className="flex flex-wrap gap-x-3 font-mono">
            <span>{bay.ip}</span>
            {progress?.system && (
              <span className="text-muted-foreground/80">
                ESN <span className="select-all text-foreground">{progress.system.esn}</span>
              </span>
            )}
          </span>
        }
      />
      <Tabs value={tab} onValueChange={(v) => setTab(v as TabKey)}>
        <TabsList>
          {TABS.map((k) => {
            const Icon = ICONS[k];
            return (
              <TabsTrigger key={k} value={k}>
                <Icon />
                {t.bay.tabs[k]}
              </TabsTrigger>
            );
          })}
        </TabsList>
        <TabsContent value="hardware">
          <HardwareTab bayId={bay.id} />
        </TabsContent>
        <TabsContent value="config">
          <ConfigTab bayId={bay.id} />
        </TabsContent>
        <TabsContent value="hosts">
          <HostsTab bayId={bay.id} />
        </TabsContent>
        <TabsContent value="luns">
          <LunsTab bayId={bay.id} />
        </TabsContent>
        <TabsContent value="ops">
          <OpsTab bayId={bay.id} />
        </TabsContent>
        <TabsContent value="inspection">
          <InspectionTab bayId={bay.id} />
        </TabsContent>
      </Tabs>
    </motion.div>
  );
}
