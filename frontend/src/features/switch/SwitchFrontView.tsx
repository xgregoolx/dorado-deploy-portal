import { useId } from "react";
import type { PortRole, SwitchInventory, SwitchPort } from "@/api/types";
import { METAL, ROLE_COLOR } from "@/features/hardware/palette";
import { SvgDefs } from "@/features/hardware/SvgDefs";
import type { SwitchPortLink } from "./portLinks";

/** Vue de façade (port side) fidèle d'un S6730-H24X6C : 24 ports SFP28 (2×12) +
 * 6 ports QSFP28 (2×3) + bloc console/USB/MGMT, dessinée en SVG data-driven à
 * partir de l'inventaire NETCONF. Chaque port affiche son VID d'accès ; les ports
 * membres du peer-link M-LAG sont identifiés (« PL », liseré ambre). Plain SVG
 * (pas de motion) → rendu SSR sûr. */

const W = 1600;
const H = 190;
const EAR_W = 66;
const PAD = 16;

// Bloc E/S gauche (console, USB, management).
const IO_X = EAR_W + PAD;
const IO_W = 150;

// Cages SFP28 : 2 rangées × 12 colonnes.
const SFP_X0 = IO_X + IO_W + 22;
const SFP_COLS = 12;
const SFP_CW = 44; // largeur cage
const SFP_CH = 34; // hauteur cage
const SFP_GX = 8; // gap horizontal
const SFP_GY = 14; // gap vertical
const ROW_TOP = 46;
const ROW_BOT = ROW_TOP + SFP_CH + SFP_GY;

const SFP_W = SFP_COLS * SFP_CW + (SFP_COLS - 1) * SFP_GX;

// Cages QSFP28 : 2 rangées × 3 colonnes, plus larges.
const QSFP_X0 = SFP_X0 + SFP_W + 40;
const QSFP_COLS = 3;
const QSFP_CW = 72;
const QSFP_CH = 38;
const QSFP_GX = 10;

const PORT_UP = "#22c55e";
const LED_OFF = "#2b2f35";
const PEER_LINK = "#f59e0b"; // ambre : peer-link M-LAG
const VID_FILL = "#5eead4"; // cyan : VID d'accès

function isUp(p: SwitchPort) {
  return p.oper_status === "up";
}

/** VID d'accès (untagged) d'un port, ou null. */
function accessVid(p: SwitchPort): string | null {
  const first = p.vlans[0];
  if (!first) return null;
  const untag = p.vlans.find((v) => (v.tag_mode || "").toLowerCase().includes("untag"));
  return (untag ?? first).vlan;
}

/** Une cage SFP/QSFP : corps métal sombre, LED d'état, VID au centre, n° de port.
 * Si `peerLink`, elle est marquée « PL » en ambre (membre du peer-link M-LAG). Si
 * un `role` est fourni (rôle Dorado du port distant identifié par LLDP), le liseré
 * et un halo reprennent le code couleur Dorado (iSCSI, réplication…). */
function Cage({
  name, x, y, w, h, label, up, vid, peerLink, role, onClick, onHover, selected,
}: {
  name: string; x: number; y: number; w: number; h: number;
  label: string; up: boolean; vid: string | null; peerLink: boolean; role?: PortRole | null;
  onClick?: () => void; onHover?: (hovered: boolean) => void; selected?: boolean;
}) {
  const roleColor = role ? ROLE_COLOR[role] : null;
  const edge = selected ? "#38bdf8" : peerLink ? PEER_LINK : roleColor ?? METAL.carrierEdge;
  return (
    <g
      transform={`translate(${x} ${y})`}
      data-port={name}
      onClick={onClick}
      onPointerEnter={onHover ? () => onHover(true) : undefined}
      onPointerLeave={onHover ? () => onHover(false) : undefined}
      style={onClick ? { cursor: "pointer" } : undefined}
    >
      <rect
        width={w} height={h} rx={3}
        fill={METAL.carrier} stroke={edge}
        strokeWidth={selected || peerLink || roleColor ? 2 : 1}
      />
      {/* ouverture de la cage (fente optique), teintée ambre pour un peer-link */}
      <rect x={4} y={6} width={w - 8} height={h - 16} rx={2} fill={peerLink ? "#2a1e05" : "#0b0c0d"} stroke="#000" strokeWidth={0.5} />
      {/* halo code couleur Dorado (rôle du port distant via LLDP) */}
      {roleColor && <rect x={4} y={6} width={w - 8} height={h - 16} rx={2} fill={roleColor} opacity={0.26} />}
      {/* étiquette centrale : « PL » (peer-link) ou le VID d'accès */}
      {peerLink ? (
        <text x={w / 2} y={h / 2 - 1} textAnchor="middle" dominantBaseline="middle" fontSize={10} fontWeight={700} fill={PEER_LINK} fontFamily="monospace">
          PL
        </text>
      ) : vid ? (
        <text x={w / 2} y={h / 2 - 1} textAnchor="middle" dominantBaseline="middle" fontSize={10} fill={VID_FILL} fontFamily="monospace">
          {vid}
        </text>
      ) : null}
      {/* LED d'état en bas à gauche */}
      <circle cx={7} cy={h - 5} r={2.4} fill={up ? PORT_UP : LED_OFF} />
      {/* numéro de port en bas à droite */}
      <text x={w - 5} y={h - 3} textAnchor="end" fontSize={8} fill="#9aa0a6" fontFamily="monospace">
        {label}
      </text>
    </g>
  );
}

/** Petit connecteur RJ45 / USB du bloc E/S gauche. */
function IoPort({ x, y, w, h, label, lit }: { x: number; y: number; w: number; h: number; label: string; lit?: boolean }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect width={w} height={h} rx={2} fill="#101113" stroke={METAL.carrierEdge} />
      <rect x={3} y={3} width={w - 6} height={h - 9} rx={1} fill="#0b0c0d" />
      {lit && <circle cx={5} cy={h - 4} r={1.8} fill={PORT_UP} />}
      <text x={w / 2} y={h + 9} textAnchor="middle" fontSize={7} fill="#8b9096" fontFamily="monospace">
        {label}
      </text>
    </g>
  );
}

export function SwitchFrontView({
  inventory, selectedPorts, onTogglePort, peerLinkPorts, onHoverPort, portLinks,
}: {
  inventory: SwitchInventory;
  selectedPorts?: Set<string>;
  onTogglePort?: (portName: string) => void;
  peerLinkPorts?: Set<string>;
  onHoverPort?: (port: SwitchPort | null) => void;
  portLinks?: Record<string, SwitchPortLink>;
}) {
  const p = useId().replace(/:/g, "");
  const byKind = (k: string) => inventory.ports.filter((pt) => pt.kind === k);
  const sfp = new Map(byKind("sfp28").map((pt) => [pt.index ?? 0, pt]));
  const qsfp = new Map(byKind("qsfp28").map((pt) => [pt.index ?? 0, pt]));
  const mgmt = byKind("mgmt")[0];

  // Colonne c (0..cols-1) : port du haut = 2c+1, port du bas = 2c+2 (convention
  // Huawei : port 1 en haut à gauche, port 2 juste en dessous).
  const cageAt = (map: Map<number, SwitchPort>, col: number, row: 0 | 1, x: number, y: number, w: number, h: number) => {
    const idx = col * 2 + (row === 0 ? 1 : 2);
    const port = map.get(idx);
    if (!port) return null;
    const peerLink = peerLinkPorts?.has(port.name) ?? false;
    const role = peerLink ? null : portLinks?.[port.name]?.role ?? null;
    return (
      <Cage
        key={port.name}
        name={port.name}
        x={x} y={y} w={w} h={h}
        label={String(idx)}
        up={isUp(port)}
        vid={peerLink ? null : accessVid(port)}
        peerLink={peerLink}
        role={role}
        selected={selectedPorts?.has(port.name) ?? false}
        {...(onTogglePort ? { onClick: () => onTogglePort(port.name) } : {})}
        {...(onHoverPort ? { onHover: (h: boolean) => onHoverPort(h ? port : null) } : {})}
      />
    );
  };

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img" aria-label="Façade du switch">
      <SvgDefs p={p} />
      {/* châssis */}
      <rect x={0} y={0} width={W} height={H} rx={8} fill={METAL.frame} />
      <rect x={3} y={3} width={W - 6} height={H - 6} rx={6} fill={METAL.bezel} />
      {/* oreilles de montage */}
      {[0, W - EAR_W].map((ex) => (
        <g key={ex}>
          <rect x={ex} y={0} width={EAR_W} height={H} rx={8} fill={`url(#${p}-ear)`} />
          {[26, H - 26].map((cy) => (
            <circle key={cy} cx={ex + EAR_W / 2} cy={cy} r={6} fill={`url(#${p}-screw)`} stroke="#5a5d61" />
          ))}
        </g>
      ))}

      {/* Bloc E/S gauche : console, USB, MGMT (MEth) */}
      <text x={IO_X} y={28} fontSize={9} fill="#aeb3b8" fontFamily="monospace">MGMT</text>
      <IoPort x={IO_X} y={ROW_TOP} w={40} h={26} label="CON" />
      <IoPort x={IO_X + 52} y={ROW_TOP} w={30} h={26} label="USB" />
      <IoPort x={IO_X + 94} y={ROW_TOP} w={40} h={26} label="ETH" lit={mgmt ? isUp(mgmt) : false} />

      {/* 24 cages SFP28 (2×12) */}
      <text x={SFP_X0} y={28} fontSize={9} fill="#aeb3b8" fontFamily="monospace">
        SFP28 25GE · 1–24
      </text>
      {Array.from({ length: SFP_COLS }, (_, c) => {
        const x = SFP_X0 + c * (SFP_CW + SFP_GX);
        return (
          <g key={c}>
            {cageAt(sfp, c, 0, x, ROW_TOP, SFP_CW, SFP_CH)}
            {cageAt(sfp, c, 1, x, ROW_BOT, SFP_CW, SFP_CH)}
          </g>
        );
      })}

      {/* 6 cages QSFP28 (2×3) */}
      <text x={QSFP_X0} y={28} fontSize={9} fill="#aeb3b8" fontFamily="monospace">
        QSFP28 100GE · 1–6
      </text>
      {Array.from({ length: QSFP_COLS }, (_, c) => {
        const x = QSFP_X0 + c * (QSFP_CW + QSFP_GX);
        return (
          <g key={c}>
            {cageAt(qsfp, c, 0, x, ROW_TOP, QSFP_CW, QSFP_CH)}
            {cageAt(qsfp, c, 1, x, ROW_BOT - 4, QSFP_CW, QSFP_CH)}
          </g>
        );
      })}

      {/* Légende */}
      <g transform={`translate(${SFP_X0} ${H - 12})`} fontFamily="monospace" fontSize={8}>
        <circle cx={4} cy={-3} r={2.4} fill={PORT_UP} />
        <text x={12} y={0} fill="#9aa0a6">lien up</text>
        <text x={62} y={0} fill={VID_FILL}>nnn</text>
        <text x={86} y={0} fill="#9aa0a6">= VID d'accès</text>
        <rect x={168} y={-7} width={14} height={9} rx={2} fill="#2a1e05" stroke={PEER_LINK} strokeWidth={1.2} />
        <text x={186} y={0} fill="#9aa0a6">PL = peer-link M-LAG</text>
      </g>
    </svg>
  );
}
