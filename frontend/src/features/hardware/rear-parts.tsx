import type { ReactNode } from "react";
import type { Port } from "@/api/types";
import { METAL, ROLE_COLOR, ROLE_SHORT } from "./palette";

/** Contexte commun aux pièces d'un dessin arrière. */
export interface RearCtx {
  p: string;
  /** Port affiché dans le panneau de détail. */
  focusedId: string | null;
  /** Ports sélectionnés pour créer des LIF. */
  selectedIds: ReadonlySet<string>;
  /** `additive` : Ctrl/Maj/Cmd enfoncé (ajoute à la sélection au lieu de la remplacer). */
  onSelect: (port: Port, additive: boolean) => void;
  onHover: (port: Port | null) => void;
  portLabel: (port: Port) => string;
}

export function Box({ x, y, w, h, fill = METAL.rearSlot, stroke = "#85888c", rx = 0, children }: { x: number; y: number; w: number; h: number; fill?: string; stroke?: string; rx?: number; children?: ReactNode }) {
  return (
    <g transform={`translate(${x} ${y})`}>
      <rect width={w} height={h} rx={rx} fill={fill} stroke={stroke} strokeWidth={1} />
      {children}
    </g>
  );
}

export function Txt({ x, y, children, size = 7.5, anchor = "start", weight = 400, fill = METAL.text }: { x: number; y: number; children: ReactNode; size?: number; anchor?: "start" | "middle" | "end"; weight?: number; fill?: string }) {
  return (
    <text x={x} y={y} fontSize={size} textAnchor={anchor} fontWeight={weight} fill={fill} fontFamily="Inter Variable, Arial, sans-serif">
      {children}
    </text>
  );
}

export function Vent({ p, x, y, w, h }: { p: string; x: number; y: number; w: number; h: number }) {
  return <rect x={x} y={y} width={w} height={h} fill={`url(#${p}-vent)`} />;
}

export function Led({ x, y, size = 9, on, color = "#6fd44a", p }: { x: number; y: number; size?: number; on: boolean; color?: string; p: string }) {
  return (
    <rect
      x={x}
      y={y}
      width={size}
      height={size}
      rx={1}
      fill={on ? color : "#6b6e72"}
      stroke="#333"
      strokeWidth={0.6}
      filter={on ? `url(#${p}-glow)` : undefined}
    />
  );
}

/** Port RJ45 ou cage SFP, coloré selon le rôle de sa LIF ; cliquable s'il a un id réel. */
export function PortGlyph({ port, x, y, w, h, label, ctx, static: isStatic = false }: { port: Port; x: number; y: number; w: number; h: number; label?: string; ctx: RearCtx; static?: boolean }) {
  const rj45 = port.shape === "rj45";
  const footH = 10;
  const cageH = h - footH;
  const color = port.role ? ROLE_COLOR[port.role] : null;
  const selected = ctx.selectedIds.has(port.id);
  const focused = ctx.focusedId === port.id;
  const interactive = !isStatic;
  const holeW = w - 6;
  const holeH = cageH - 6;
  // Découpe RJ45 : ergot en bas au centre.
  const rjPath = `M0 0 H${holeW} V${holeH * 0.72} H${holeW * 0.78} V${holeH} H${holeW * 0.22} V${holeH * 0.72} H0 Z`;

  return (
    <g
      transform={`translate(${x} ${y})`}
      data-port={port.location ?? port.name}
      {...(interactive
        ? {
            role: "button",
            tabIndex: 0,
            "aria-label": ctx.portLabel(port),
            "aria-pressed": selected,
            className: "cursor-pointer outline-none [&:focus-visible>rect.cage]:stroke-[var(--color-ring)]",
            onClick: (e: React.MouseEvent) => ctx.onSelect(port, e.ctrlKey || e.metaKey || e.shiftKey),
            onKeyDown: (e: React.KeyboardEvent) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                ctx.onSelect(port, e.ctrlKey || e.metaKey || e.shiftKey);
              }
            },
            onPointerEnter: () => ctx.onHover(port),
            onPointerLeave: () => ctx.onHover(null),
          }
        : {})}
    >
      {interactive && <title>{ctx.portLabel(port)}</title>}
      {selected && <rect x={-3} y={-3} width={w + 6} height={cageH + 6} rx={2} fill="none" stroke="#f59e0b" strokeWidth={2.5} />}
      <rect
        className="cage"
        width={w}
        height={cageH}
        fill={focused || selected ? "#fff" : "#f4f4f4"}
        stroke={focused ? "var(--color-primary)" : "#6a6d71"}
        strokeWidth={focused ? 2.5 : 1}
      />
      <g transform="translate(3 3)">
        {rj45 ? (
          <>
            <path d={rjPath} fill={color ?? `url(#${ctx.p}-hole)`} stroke="#0d0d0d" strokeWidth={0.8} />
            {Array.from({ length: 8 }, (_, i) => (
              <rect key={i} x={holeW * 0.18 + i * ((holeW * 0.64) / 8)} y={holeH * 0.14} width={(holeW * 0.64) / 16} height={holeH * 0.18} fill="#d4a52a" />
            ))}
          </>
        ) : (
          <rect width={holeW} height={holeH} fill={color ?? `url(#${ctx.p}-hole)`} stroke="#0d0d0d" strokeWidth={0.8} />
        )}
        {color && !rj45 && port.role && (
          <text x={holeW / 2} y={holeH / 2 + 2.6} textAnchor="middle" fontSize={7.5} fontWeight={700} fill="#fff" fontFamily="Inter Variable, Arial, sans-serif">
            {ROLE_SHORT[port.role]}
          </text>
        )}
      </g>
      {rj45 && (
        <>
          <Led p={ctx.p} x={1} y={1} size={5} on={port.link_up} color="#4ee05a" />
          <rect x={w - 7} y={1} width={6} height={4} fill="#6b6e72" />
        </>
      )}
      <Txt x={w / 2 - (rj45 ? 0 : 5)} y={h - 1.5} anchor="middle">
        {label ?? port.name}
      </Txt>
      {!rj45 && <Led p={ctx.p} x={w / 2 + 6 + (label ?? port.name).length * 1.6} y={h - 7} size={5} on={port.link_up} color="#4ee05a" />}
    </g>
  );
}

/** Ports SFP répartis sur une largeur donnée (cartes IOM, 10GE onboard). */
export function SfpRow({ ports, x, y, w, h, ctx }: { ports: Port[]; x: number; y: number; w: number; h: number; ctx: RearCtx }) {
  if (!ports.length) return null;
  const pw = 40;
  const step = Math.min(48, (w - pw) / Math.max(1, ports.length - 1));
  const used = pw + step * (ports.length - 1);
  const x0 = x + (w - used) / 2;
  return (
    <>
      {ports.map((port, i) => (
        <PortGlyph key={port.id} port={{ ...port, shape: port.shape ?? "sfp" }} x={x0 + i * step} y={y} w={pw} h={h} ctx={ctx} />
      ))}
    </>
  );
}
