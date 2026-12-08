import type { Naming, Port } from "@/api/types";

/** Nom de LIF selon la nomenclature du projet (même substitution que app/naming.py). */
export function lifName(naming: Naming, role: string, port: Port): string {
  const iom = port.iom === null || port.iom === undefined ? "" : String(port.iom);
  const tokens: Record<string, string> = {
    SITE: naming.site,
    BAY: naming.bay,
    role,
    ROLE: role.toUpperCase(),
    ctrl: (port.controller ?? "").toLowerCase(),
    CTRL: port.controller ?? "",
    port: port.name,
    PORTNUM: port.name.replace(/^P/i, ""),
    iom,
    IOM: iom,
  };
  return naming.template.replace(/\{(\w+)\}/g, (m, k: string) => tokens[k] ?? m);
}

export function portSlot(port: Port): string {
  return port.kind === "iom" ? `IOM${port.iom}` : port.kind === "mgmt" ? "MGMT" : "onboard";
}

export function portShortName(port: Port): string {
  return `${port.controller ?? ""}.${port.kind === "iom" ? `IOM${port.iom}.` : ""}${port.name}`;
}
