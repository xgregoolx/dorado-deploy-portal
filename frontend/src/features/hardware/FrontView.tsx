import { motion } from "motion/react";
import { useId } from "react";
import type { DiskSlot } from "@/api/types";
import { DISK_COLOR, diskState, METAL } from "./palette";
import { SvgDefs } from "./SvgDefs";

/** Agencement de façade : nombre d'emplacements et séparateurs ajourés (après l'emplacement n).
 * `grid` : disposition en grille de disques LFF 3,5" horizontaux (OceanProtect), au lieu d'une
 * rangée de tiroirs 2,5" verticaux. Numérotation colonne par colonne (convention Huawei 2U). */
interface FrontLayout {
  slots: number;
  spacersAfter: number[];
  label: string;
  grid?: { rows: number; cols: number };
}

const LAYOUTS: Record<string, FrontLayout> = {
  // Dorado 3000 V6 NVMe (photo constructeur) : 25 emplacements 2,5", séparateurs après 7 et 16.
  "3000": { slots: 25, spacersAfter: [7, 16], label: "ALL NVMe SSD" },
  // OceanProtect X3000 : boîtier 2U 12 disques LFF 3,5" (NL-SAS / SSD), grille 4 x 3.
  op_2u12lff: { slots: 12, spacersAfter: [], label: "NL-SAS / SSD", grid: { rows: 3, cols: 4 } },
};

function layoutFor(model: string | null, disks: DiskSlot[]): FrontLayout {
  const known = model ? LAYOUTS[model] : undefined;
  if (known) return known;
  const max = disks.reduce((m, d) => Math.max(m, d.slot + 1), 0);
  return { slots: Math.max(max, 25), spacersAfter: [], label: "SSD" };
}

const W = 1540;
const H = 278;
const EAR_W = 74;
const BAY_X0 = 88;
const BAY_X1 = W - 88;
const TOP = 12;
const BOTTOM = 250;
const GAP = 14;
const SPACER = 28;

interface Geometry {
  x: number;
  w: number;
}

function geometry(layout: FrontLayout): { carriers: Geometry[]; spacers: Geometry[] } {
  const extra = layout.spacersAfter.length * (SPACER - GAP);
  const cw = (BAY_X1 - BAY_X0 - (layout.slots - 1) * GAP - extra) / layout.slots;
  const carriers: Geometry[] = [];
  const spacers: Geometry[] = [];
  let x = BAY_X0;
  for (let i = 0; i < layout.slots; i++) {
    carriers.push({ x, w: cw });
    x += cw;
    if (i === layout.slots - 1) break;
    const isSpacer = layout.spacersAfter.includes(i);
    const gap = isSpacer ? SPACER : GAP;
    if (isSpacer) spacers.push({ x, w: gap });
    x += gap;
  }
  return { carriers, spacers };
}

/** Grille de disques LFF 3,5" (OceanProtect 2U). Numérotation colonne par colonne. */
function gridGeometry(rows: number, cols: number): (Geometry & { y: number; h: number })[] {
  const g = 10;
  const cw = (BAY_X1 - BAY_X0 - (cols - 1) * g) / cols;
  const ch = (BOTTOM - TOP - (rows - 1) * g) / rows;
  const cells: (Geometry & { y: number; h: number })[] = [];
  for (let slot = 0; slot < rows * cols; slot++) {
    const col = Math.floor(slot / rows);
    const row = slot % rows;
    cells.push({ x: BAY_X0 + col * (cw + g), y: TOP + row * (ch + g), w: cw, h: ch });
  }
  return cells;
}

/** Tiroir d'un disque LFF horizontal : poignée à gauche, mailles, bande d'état verte à droite. */
function GridCarrier({
  p,
  index,
  g,
  disk,
  selected,
  onSelect,
  onHover,
  label,
}: {
  p: string;
  index: number;
  g: Geometry & { y: number; h: number };
  disk: DiskSlot | undefined;
  selected: boolean;
  onSelect: () => void;
  onHover: (hovered: boolean) => void;
  label: string;
}) {
  const state = diskState(disk);
  const empty = state === "empty";
  const { x, y, w, h } = g;
  const hw = Math.min(42, w * 0.15); // largeur de la poignée
  return (
    <motion.g
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected}
      className="cursor-pointer outline-none [&:focus-visible>rect.ring]:stroke-[var(--color-ring)]"
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      }}
      onPointerEnter={() => onHover(true)}
      onPointerLeave={() => onHover(false)}
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.02 * index, duration: 0.3 }}
      whileHover={{ y: -2 }}
    >
      <title>{label}</title>
      <rect x={x} y={y} width={w} height={h} rx={3} fill={empty ? METAL.bezel : METAL.carrier} stroke={METAL.carrierEdge} />
      {empty ? (
        <rect x={x + 4} y={y + 4} width={w - 8} height={h - 8} rx={2} fill={`url(#${p}-hex)`} opacity={0.55} />
      ) : (
        <>
          {/* Mailles hexagonales (plaque du disque) */}
          <rect x={x + hw + 3} y={y + 4} width={w - hw - 7} height={h - 8} rx={2} fill={`url(#${p}-hex)`} />
          {/* Poignée à gauche + petit logo */}
          <rect x={x + 3} y={y + 4} width={hw} height={h - 8} rx={2} fill={`url(#${p}-handle)`} />
          <rect x={x + 8} y={y + 9} width={hw - 10} height={h * 0.4} rx={1.5} fill="#5c6067" />
          <circle cx={x + 8 + (hw - 10) / 2} cy={y + 9 + h * 0.2} r={3.2} fill="#9aa0a8" />
          {/* Bande d'état verte + LED, à droite (comme sur la façade constructeur) */}
          <rect x={x + w - 11} y={y + 5} width={5} height={h - 10} rx={1.5} fill={DISK_COLOR[state]} filter={state === "inPool" ? `url(#${p}-glow)` : undefined} />
          <circle cx={x + w - 16} cy={y + 11} r={2.4} fill={state === "inPool" ? "#4ade80" : "#3f4a42"} filter={state === "inPool" ? `url(#${p}-glow)` : undefined} />
          <circle cx={x + w - 16} cy={y + h - 11} r={2.4} fill={state === "failed" ? "#f87171" : "#4b4038"} filter={state === "failed" ? `url(#${p}-glow)` : undefined} />
          {/* Numéro d'emplacement, sur la poignée */}
          <text x={x + 3 + hw / 2} y={y + h - 8} textAnchor="middle" fontSize={12} fontWeight={700} fill={selected ? "#fff" : "#c3c7cd"} fontFamily="var(--font-mono)">
            {index}
          </text>
        </>
      )}
      <rect
        className="ring"
        x={x - 2.5}
        y={y - 2.5}
        width={w + 5}
        height={h + 5}
        rx={4}
        fill="none"
        stroke={selected ? "var(--color-primary)" : "transparent"}
        strokeWidth={selected ? 3 : 2}
      />
    </motion.g>
  );
}

function Carrier({
  p,
  index,
  g,
  disk,
  selected,
  onSelect,
  onHover,
  label,
}: {
  p: string;
  index: number;
  g: Geometry;
  disk: DiskSlot | undefined;
  selected: boolean;
  onSelect: () => void;
  onHover: (hovered: boolean) => void;
  label: string;
}) {
  const state = diskState(disk);
  const empty = state === "empty";
  const { x, w } = g;
  return (
    <motion.g
      role="button"
      tabIndex={0}
      aria-label={label}
      aria-pressed={selected}
      className="cursor-pointer outline-none [&:focus-visible>rect.ring]:stroke-[var(--color-ring)]"
      onClick={onSelect}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") {
          e.preventDefault();
          onSelect();
        }
      }}
      onPointerEnter={() => onHover(true)}
      onPointerLeave={() => onHover(false)}
      initial={{ opacity: 0, y: 6 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ delay: 0.012 * index, duration: 0.3 }}
      whileHover={{ y: -2 }}
    >
      <title>{label}</title>
      {/* Tiroir (ou obturateur si vide) */}
      <rect x={x} y={TOP} width={w} height={BOTTOM - TOP} rx={2} fill={empty ? METAL.bezel : METAL.carrier} stroke={METAL.carrierEdge} />
      {!empty && (
        <>
          <rect x={x + 2} y={TOP + 2} width={w - 4} height={46} rx={1.5} fill={`url(#${p}-handle)`} />
          <rect x={x + 6} y={TOP + 26} width={w - 12} height={14} rx={1} fill="#6d7178" />
          <circle cx={x + 9} cy={TOP + 10} r={2.6} fill={state === "inPool" ? "#4ade80" : "#3f4a42"} filter={state === "inPool" ? `url(#${p}-glow)` : undefined} />
          <circle cx={x + w - 9} cy={TOP + 10} r={2.6} fill={state === "failed" ? "#f87171" : "#4b4038"} filter={state === "failed" ? `url(#${p}-glow)` : undefined} />
          <rect x={x + 4} y={TOP + 52} width={w - 8} height={4} rx={1} fill={DISK_COLOR[state]} />
        </>
      )}
      <rect x={x + 3} y={empty ? TOP + 6 : TOP + 62} width={w - 6} height={empty ? BOTTOM - TOP - 12 : BOTTOM - TOP - 68} fill={`url(#${p}-hex)`} opacity={empty ? 0.55 : 1} />
      {/* Cadre de sélection / focus */}
      <rect
        className="ring"
        x={x - 2.5}
        y={TOP - 2.5}
        width={w + 5}
        height={BOTTOM - TOP + 5}
        rx={3.5}
        fill="none"
        stroke={selected ? "var(--color-primary)" : "transparent"}
        strokeWidth={selected ? 3 : 2}
      />
      <text x={x + w / 2} y={H - 9} textAnchor="middle" fontSize={14} fontWeight={600} fill={selected ? "#fff" : "#a3a7ad"} fontFamily="var(--font-mono)">
        {index}
      </text>
    </motion.g>
  );
}

function LeftEar({ p }: { p: string }) {
  return (
    <g>
      <rect x={6} y={6} width={EAR_W} height={H - 12} rx={4} fill={`url(#${p}-ear)`} stroke="#25272b" />
      <rect x={14} y={14} width={EAR_W - 16} height={H * 0.42} rx={3} fill={METAL.bezel} />
      <rect x={14} y={H * 0.52} width={EAR_W - 16} height={H * 0.42} rx={3} fill={METAL.bezel} stroke="#4e5258" />
      <text x={6 + EAR_W / 2} y={H * 0.73} textAnchor="middle" fontSize={8.5} fontWeight={600} fill="#d4d6d9">
        OceanStor
      </text>
      <rect x={22} y={H * 0.79} width={EAR_W - 32} height={3} rx={1.5} fill="#dc2626" />
    </g>
  );
}

function RightEar({ p, enclosure, label, slots }: { p: string; enclosure: number; label: string; slots: number }) {
  const x = W - EAR_W - 6;
  const cx = x + EAR_W / 2;
  return (
    <g>
      <rect x={x} y={6} width={EAR_W} height={H - 12} rx={4} fill={`url(#${p}-ear)`} stroke="#25272b" />
      <rect x={x + 8} y={14} width={EAR_W - 16} height={H * 0.46} rx={3} fill={METAL.bezel} />
      {/* Afficheur d'identifiant de boîtier */}
      <rect x={x + 14} y={22} width={EAR_W - 28} height={22} rx={2} fill="#050806" />
      <text x={cx} y={39} textAnchor="middle" fontSize={17} fontFamily="var(--font-mono)" fontWeight={700} fill="#34d399" filter={`url(#${p}-glow)`}>
        {String(enclosure).padStart(2, "0")}
      </text>
      {/* Bouton d'alimentation */}
      <circle cx={cx} cy={74} r={13} fill="#1b1d20" stroke="#4ade80" strokeWidth={2.5} filter={`url(#${p}-glow)`} />
      <path d={`M${cx} 66 v8 M${cx - 5.5} 69.5 a7 7 0 1 0 11 0`} stroke="#4ade80" strokeWidth={2} fill="none" strokeLinecap="round" />
      <circle cx={cx} cy={101} r={4} fill="#3b82f6" opacity={0.85} />
      <path d={`M${cx} 109 l6 10 h-12 z`} fill="#f59e0b" opacity={0.85} />
      {/* Étiquette des emplacements */}
      <rect x={x + 8} y={H * 0.54} width={EAR_W - 16} height={46} rx={2} fill="#e9eaec" />
      <text x={x + 12} y={H * 0.54 + 12} fontSize={8} fill="#222">0</text>
      <text x={x + EAR_W - 12} y={H * 0.54 + 12} fontSize={8} textAnchor="end" fill="#222">
        {slots - 1}
      </text>
      <rect x={x + 12} y={H * 0.54 + 16} width={EAR_W - 24} height={6} fill={`url(#${p}-barcode)`} stroke="#222" strokeWidth={0.4} />
      <text x={cx} y={H * 0.54 + 36} fontSize={7.5} textAnchor="middle" fontWeight={600} fill="#222">
        {label}
      </text>
    </g>
  );
}

export function FrontView({
  model,
  disks,
  selectedSlot,
  onSelect,
  onHover,
  slotLabel,
}: {
  model: string | null;
  disks: DiskSlot[];
  selectedSlot: number | null;
  onSelect: (slot: number) => void;
  onHover: (slot: number | null) => void;
  slotLabel: (slot: number, disk: DiskSlot | undefined) => string;
}) {
  const p = useId().replace(/:/g, "");
  const layout = layoutFor(model, disks);
  const bySlot = new Map(disks.filter((d) => d.enclosure === 0).map((d) => [d.slot, d]));
  const enclosure = disks[0]?.enclosure ?? 0;

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="block h-auto w-full select-none" role="group">
      <SvgDefs p={p} />
      <pattern id={`${p}-barcode`} width="3" height="6" patternUnits="userSpaceOnUse">
        <rect width="1.2" height="6" fill="#222" />
      </pattern>
      <rect x={0} y={0} width={W} height={H} rx={8} fill={METAL.frame} />
      <rect x={BAY_X0 - 6} y={TOP - 6} width={BAY_X1 - BAY_X0 + 12} height={BOTTOM - TOP + 12} rx={3} fill="#121315" />
      {/* Bande ajourée de fond */}
      <rect x={BAY_X0} y={TOP} width={BAY_X1 - BAY_X0} height={BOTTOM - TOP} fill={`url(#${p}-hex)`} opacity={0.6} />
      <LeftEar p={p} />
      <RightEar p={p} enclosure={enclosure} label={layout.label} slots={layout.slots} />
      {layout.grid
        ? gridGeometry(layout.grid.rows, layout.grid.cols).map((g, i) => (
            <GridCarrier
              key={i}
              p={p}
              index={i}
              g={g}
              disk={bySlot.get(i)}
              selected={selectedSlot === i}
              onSelect={() => onSelect(i)}
              onHover={(h) => onHover(h ? i : null)}
              label={slotLabel(i, bySlot.get(i))}
            />
          ))
        : (() => {
            const { carriers, spacers } = geometry(layout);
            return (
              <>
                {spacers.map((s, i) => (
                  <rect key={`sp${i}`} x={s.x + 3} y={TOP} width={s.w - 6} height={BOTTOM - TOP} rx={2} fill="#1a1b1e" stroke="#2c2e32" />
                ))}
                {carriers.map((g, i) => (
                  <Carrier
                    key={i}
                    p={p}
                    index={i}
                    g={g}
                    disk={bySlot.get(i)}
                    selected={selectedSlot === i}
                    onSelect={() => onSelect(i)}
                    onHover={(h) => onHover(h ? i : null)}
                    label={slotLabel(i, bySlot.get(i))}
                  />
                ))}
              </>
            );
          })()}
    </svg>
  );
}
