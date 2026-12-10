/** Schéma matériel du rapport d'installation (DAT).
 *
 * Bundle autonome (IIFE) inliné par app/install_report.py dans le HTML du
 * rapport. Il réutilise les dessins des pages Stockage et Réseau (vue arrière
 * Dorado, façade switch) et les assemble en un seul schéma : switchs en haut,
 * baies en dessous, et chaque câble constaté (table MAC) tracé du port switch au
 * port Dorado. Avec deux paires de switchs, une salle par bloc.
 *
 * Données : <script type="application/json" id="hw-data">, rendu dans
 * <div id="hw-diagram">. Les extrémités des câbles sont mesurées sur les dessins
 * (attribut data-port des ports) une fois insérés : le tracé suit exactement le
 * port dessiné, et le SVG final (viewBox) se met à l'échelle à l'écran comme à
 * l'impression. */
import { createElement as h } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import type { Chassis, Port, PortRole, SwitchInventory } from "@/api/types";
import { ROLE_COLOR, ROLE_SHORT } from "@/features/hardware/palette";
import { RearView } from "@/features/hardware/RearView";
import { SwitchFrontView } from "@/features/switch/SwitchFrontView";
import type { SwitchPortLink } from "@/features/switch/portLinks";

interface Device { id: string; name: string; sub: string }
interface BayData extends Device { chassis: Chassis | null }
interface SwitchData extends Device { inventory: SwitchInventory | null; peer_link_ports: string[]; heartbeat: string | null }
interface Link { switch: string; switch_port: string; bay: string; bay_port: string; role: PortRole | null; ip: string | null }
interface Room { title: string | null; switches: string[]; bays: string[] }
interface ReportHw {
  bays: BayData[];
  switches: SwitchData[];
  links: Link[];
  rooms: Room[];
  interlink: string | null;
  replication: string | null; // "HyperMetro" / "HyperReplication" / null
  quorum: string | null;
}

const SVG_NS = "http://www.w3.org/2000/svg";
const C = 1600; // largeur d'un équipement (unités du schéma)
const G = 300; // écart entre deux équipements d'une rangée
const M = 140; // marges latérales (liaisons inter-salles / HyperMetro)
const TITLE = 64; // hauteur du titre au-dessus d'un équipement
const CABLES = 560; // hauteur réservée aux câbles entre switchs et baies
const ROOM_GAP = 200;
const FONT = "Inter Variable, system-ui, Arial, sans-serif";
const ROLE_LABEL: Partial<Record<PortRole, string>> = { replication: "Réplication", management: "Management", maintenance: "Maintenance" };
const noop = () => {};

function el<K extends keyof SVGElementTagNameMap>(tag: K, attrs: Record<string, string | number>, text?: string) {
  const e = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, String(v));
  if (text !== undefined) e.textContent = text;
  return e;
}

function markupToSvg(markup: string): SVGSVGElement {
  const tmp = document.createElement("div");
  tmp.innerHTML = markup;
  return tmp.firstElementChild as SVGSVGElement;
}

function viewBoxSize(svg: SVGSVGElement): [number, number] {
  const vb = (svg.getAttribute("viewBox") ?? "0 0 1 1").split(/\s+/).map(Number);
  return [vb[2] || 1, vb[3] || 1];
}

function bayDrawing(bay: BayData, i: number) {
  if (!bay.chassis) return null;
  return markupToSvg(renderToStaticMarkup(
    h(RearView, {
      chassis: bay.chassis, focusedId: null, selectedIds: new Set<string>(), onSelect: noop, onHover: noop,
      portLabel: (p: Port) => `${p.location ?? p.name}${p.role ? ` · ${ROLE_SHORT[p.role]}` : ""}${p.ip ? ` · ${p.ip}` : ""}`,
    }),
    { identifierPrefix: `b${i}-` },
  ));
}

function switchDrawing(sw: SwitchData, links: Link[], i: number) {
  if (!sw.inventory) return null;
  const portLinks: Record<string, SwitchPortLink> = {};
  for (const l of links) {
    if (l.switch === sw.id) portLinks[l.switch_port] = { role: l.role, remote: { system: null, port: l.bay_port, bayCode: null, ip: null } };
  }
  return markupToSvg(renderToStaticMarkup(
    h(SwitchFrontView, { inventory: sw.inventory, peerLinkPorts: new Set(sw.peer_link_ports), portLinks }),
    { identifierPrefix: `s${i}-` },
  ));
}

/** Rectangle d'un élément dans le repère du schéma (viewBox de `root`). */
function boxIn(root: SVGSVGElement, node: SVGGraphicsElement) {
  const rootCtm = root.getScreenCTM();
  const ctm = node.getScreenCTM();
  if (!rootCtm || !ctm) return null;
  const m = rootCtm.inverse().multiply(ctm);
  const b = node.getBBox();
  const a = new DOMPoint(b.x, b.y).matrixTransform(m);
  const z = new DOMPoint(b.x + b.width, b.y + b.height).matrixTransform(m);
  return { x: a.x, y: a.y, w: z.x - a.x, h: z.y - a.y };
}

function render() {
  const dataEl = document.getElementById("hw-data");
  const host = document.getElementById("hw-diagram");
  if (!dataEl?.textContent || !host) return;
  const data = JSON.parse(dataEl.textContent) as ReportHw;
  const bays = new Map(data.bays.map((b, i) => [b.id, { d: b, svg: bayDrawing(b, i) }]));
  const switches = new Map(data.switches.map((s, i) => [s.id, { d: s, svg: switchDrawing(s, data.links, i) }]));

  const anyPair = data.rooms.some((r) => r.switches.length > 1 || r.bays.length > 1);
  const W = 2 * M + (anyPair ? 2 * C + G : C);
  const root = el("svg", { xmlns: SVG_NS, role: "img", "aria-label": "Schéma matériel et câblage" });
  root.style.fontFamily = FONT;
  const overlay = el("g", {});
  const titles = el("g", { stroke: "#fff", "stroke-width": 10, "stroke-linejoin": "round", "paint-order": "stroke" });
  const frames = new Map<string, { x: number; y: number; w: number; h: number }>();

  /** Place une rangée d'équipements centrée ; renvoie la hauteur occupée. */
  const placeRow = (items: { id: string; d: Device; svg: SVGSVGElement | null }[], y: number) => {
    let rowH = 0;
    const n = items.length;
    const x0 = (W - (n * C + (n - 1) * G)) / 2;
    items.forEach((it, i) => {
      const x = x0 + i * (C + G);
      const [vw, vh] = it.svg ? viewBoxSize(it.svg) : [C, 160];
      const hgt = (C * vh) / vw;
      const title = el("text", { x, y: y + 40, "font-size": 38, fill: "#15171a" });
      title.append(el("tspan", { "font-weight": 700 }, it.d.name), el("tspan", { fill: "#5d6570" }, `  ${it.d.sub}`));
      titles.append(title);
      if (it.svg) {
        it.svg.removeAttribute("class");
        for (const [k, v] of Object.entries({ x, y: y + TITLE, width: C, height: hgt })) it.svg.setAttribute(k, String(v));
        root.append(it.svg);
      } else {
        root.append(el("rect", { x, y: y + TITLE, width: C, height: hgt, rx: 12, fill: "#f4f5f7", stroke: "#c9ced6", "stroke-width": 3 }));
        root.append(el("text", { x: x + C / 2, y: y + TITLE + hgt / 2 + 12, "text-anchor": "middle", "font-size": 34, fill: "#5d6570" }, "Vue non disponible (équipement non lu)"));
      }
      frames.set(it.id, { x, y: y + TITLE, w: C, h: hgt });
      rowH = Math.max(rowH, TITLE + hgt);
    });
    return rowH;
  };

  const label = (x: number, y: number, text: string, anchor = "middle", size = 34) =>
    overlay.append(el("text", { x, y, "text-anchor": anchor, "font-size": size, fill: "#3b4048" }, text));

  let y = 20;
  const roomFrames: { switches: string[]; bays: string[]; top: number; swBottom: number; bayTop: number }[] = [];
  for (const room of data.rooms) {
    if (room.title) {
      root.append(el("text", { x: M, y: y + 44, "font-size": 44, "font-weight": 700, fill: "#c7000b" }, room.title));
      y += 80;
    }
    const top = y;
    let swBottom = y;
    const sws = room.switches.map((id) => switches.get(id)).filter((s) => s !== undefined);
    if (sws.length) {
      y += placeRow(sws.map((s) => ({ id: s.d.id, d: s.d, svg: s.svg })), y);
      swBottom = y;
      y += CABLES;
    }
    const bs = room.bays.map((id) => bays.get(id)).filter((b) => b !== undefined);
    const bayTop = y;
    y += placeRow(bs.map((b) => ({ id: b.d.id, d: b.d, svg: b.svg })), y);
    roomFrames.push({ switches: room.switches, bays: room.bays, top, swBottom, bayTop });
    y += ROOM_GAP;
  }

  // Peer-link entre les deux switchs d'une même rangée.
  for (const r of roomFrames) {
    const [a, b] = r.switches.map((id) => frames.get(id));
    const sa = switches.get(r.switches[0] ?? "")?.d;
    if (!a || !b || !sa || !sa.peer_link_ports.length) continue;
    const ym = a.y + a.h / 2;
    overlay.append(el("line", { x1: a.x + a.w, y1: ym, x2: b.x, y2: ym, stroke: "#f59e0b", "stroke-width": 10 }));
    label((a.x + a.w + b.x) / 2, ym - 24, "peer-link");
    if (sa.heartbeat) label((a.x + a.w + b.x) / 2, ym + 52, `heartbeat ${sa.heartbeat}`, "middle", 30);
  }

  // Lien inter-salles (marge droite) et réplication entre baies.
  const [room1, room2] = roomFrames;
  if (room1 && room2 && data.interlink !== null) {
    const r1 = room1.switches.map((id) => frames.get(id)).filter(Boolean);
    const r2 = room2.switches.map((id) => frames.get(id)).filter(Boolean);
    const a = r1[r1.length - 1], b = r2[r2.length - 1];
    if (a && b) {
      const x = W - M / 2;
      overlay.append(el("path", { d: `M${a.x + a.w},${a.y + a.h / 2} H${x} V${b.y + b.h / 2} H${b.x + b.w}`, fill: "none", stroke: "#3b4048", "stroke-width": 8, "stroke-dasharray": "4 14", "stroke-linecap": "round" }));
      const t = el("text", { "font-size": 34, fill: "#3b4048", "text-anchor": "middle", transform: `translate(${x - 18} ${(a.y + b.y + b.h) / 2}) rotate(-90)` }, `inter-salles${data.interlink ? ` · ${data.interlink}` : ""}`);
      overlay.append(t);
    }
  }
  const allBays = data.bays.map((b) => frames.get(b.id)).filter(Boolean) as { x: number; y: number; w: number; h: number }[];
  const [a, b] = allBays;
  if (data.replication && a && b && allBays.length === 2) {
    const dash = { fill: "none", stroke: "#e07b16", "stroke-width": 7, "stroke-dasharray": "22 16" };
    if (Math.abs(a.y - b.y) < 1) {
      const ym = a.y + a.h / 2;
      overlay.append(el("line", { x1: a.x + a.w, y1: ym, x2: b.x, y2: ym, ...dash }));
      label((a.x + a.w + b.x) / 2, ym - 24, data.replication);
      if (data.quorum) {
        const qx = (a.x + a.w + b.x) / 2, qy = Math.max(a.y + a.h, b.y + b.h) + 130;
        overlay.append(el("path", { d: `M${a.x + a.w - 60},${a.y + a.h} L${qx - 150},${qy}`, ...dash }));
        overlay.append(el("path", { d: `M${b.x + 60},${b.y + b.h} L${qx + 150},${qy}`, ...dash }));
        overlay.append(el("rect", { x: qx - 260, y: qy, width: 520, height: 80, rx: 14, fill: "#fbf7f0", stroke: "#c9ced6", "stroke-width": 3 }));
        label(qx, qy + 52, `Quorum ${data.quorum}`);
        y = Math.max(y, qy + 80 + ROOM_GAP);
      }
    } else {
      // Baies dans deux salles empilées : liaison par la marge gauche.
      const x = M / 2;
      overlay.append(el("path", { d: `M${a.x},${a.y + a.h / 2} H${x} V${b.y + b.h / 2} H${b.x}`, ...dash }));
      overlay.append(el("text", { "font-size": 34, fill: "#3b4048", "text-anchor": "middle", transform: `translate(${x - 18} ${(a.y + b.y + b.h) / 2}) rotate(-90)` },
        `${data.replication}${data.quorum ? ` · quorum ${data.quorum}` : ""}`));
    }
  }

  const H = y - ROOM_GAP + 40;
  root.setAttribute("viewBox", `0 0 ${W} ${H}`);
  root.append(overlay, titles);
  host.replaceChildren(root);

  // Câbles : mesurés sur les ports dessinés (le schéma est maintenant dans le DOM).
  const cables = el("g", { fill: "none", "stroke-linecap": "round" });
  const dots = el("g", {});
  const missing: string[] = [];
  for (const l of data.links) {
    const sw = switches.get(l.switch)?.svg, bay = bays.get(l.bay)?.svg;
    const sp = sw?.querySelector<SVGGraphicsElement>(`[data-port="${CSS.escape(l.switch_port)}"]`);
    const bp = bay?.querySelector<SVGGraphicsElement>(`[data-port="${CSS.escape(l.bay_port)}"]`);
    const a = sp && boxIn(root, sp), b = bp && boxIn(root, bp);
    const fs = frames.get(l.switch), fb = frames.get(l.bay);
    if (!a || !b || !fs || !fb) {
      missing.push(`${l.switch_port} → ${l.bay_port}`);
      continue;
    }
    const color = l.role ? ROLE_COLOR[l.role] : "#9aa1ab";
    // Ports superposés (rangée haute/basse du switch, contrôleurs A/B de la baie) :
    // le câble est décalé d'un côté selon la rangée pour ne pas masquer le voisin.
    const top = Number(/(\d+)$/.exec(l.switch_port)?.[1] ?? 0) % 2 === 1;
    const ctrlA = /\.A\./.test(l.bay_port);
    const x1 = a.x + a.w * (top ? 0.3 : 0.7), y1 = a.y + a.h, x2 = b.x + b.w * (ctrlA ? 0.3 : 0.7), y2 = b.y + b.h * 0.45;
    const yA = fs.y + fs.h + 10, yB = fb.y - TITLE - 10, mid = (yA + yB) / 2;
    const path = el("path", {
      d: `M${x1},${y1} V${yA} C${x1},${mid} ${x2},${mid} ${x2},${yB} V${y2}`,
      stroke: color, "stroke-width": 7, opacity: 0.85,
    });
    path.append(el("title", {}, `${l.switch.toUpperCase()} ${l.switch_port} → ${l.bay_port}${l.role ? ` · ${ROLE_LABEL[l.role] ?? ROLE_SHORT[l.role]}` : ""}${l.ip ? ` · ${l.ip}` : ""}`));
    cables.append(path);
    dots.append(el("circle", { cx: x1, cy: y1, r: 9, fill: color, stroke: "#fff", "stroke-width": 3 }));
    dots.append(el("circle", { cx: x2, cy: y2, r: 9, fill: color, stroke: "#fff", "stroke-width": 3 }));
  }
  overlay.append(cables, dots);

  // Légende (HTML, sous le schéma).
  const roles = new Set<PortRole>();
  for (const l of data.links) if (l.role) roles.add(l.role);
  for (const b of data.bays) for (const c of b.chassis?.controllers ?? []) for (const p of [...c.onboard, ...c.slots.flatMap((s) => s.ports)]) if (p.role) roles.add(p.role);
  const items: [string, string][] = [...roles].map((r) => [ROLE_COLOR[r], ROLE_LABEL[r] ?? ROLE_SHORT[r]]);
  if (data.switches.length > 1) items.push(["#f59e0b", "peer-link M-LAG (PL)"]);
  items.push(["#4ee05a", "lien up"]);
  const legend = document.createElement("div");
  legend.className = "hw-legend";
  legend.innerHTML = items.map(([c, t]) => `<span><i style="background:${c}"></i>${t}</span>`).join("");
  host.append(legend);
  if (missing.length) {
    const p = document.createElement("p");
    p.className = "muted";
    p.textContent = `Câble(s) non dessiné(s), port introuvable sur le dessin : ${missing.join(", ")}.`;
    host.append(p);
  }
}

render();
