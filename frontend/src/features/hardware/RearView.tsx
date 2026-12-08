import { useId } from "react";
import type { Chassis, Controller, IomSlot, Port } from "@/api/types";
import { METAL } from "./palette";
import { Box, Led, PortGlyph, type RearCtx, SfpRow, Txt, Vent } from "./rear-parts";
import { SvgDefs } from "./SvgDefs";

// Gabarit relevé sur la vue arrière DeviceManager du Dorado 3000 V6 (unités du dessin).
const W = 1180;
const ROW_H = 102;
const GAP = 4;
const PAD = 4;
const EAR_W = 30;
const ROW_X = 34;
const ROW_W = 888;
const PSU_X = 926;
const PSU_W = 220;

function VerticalTag({ x, w, h, title, sub }: { x: number; w: number; h: number; title?: string; sub: string }) {
  return (
    <Box x={x} y={1} w={w} h={h} fill="#e9eaeb" stroke="#8f9296">
      {title && <Txt x={w / 2} y={h / 2 - 6} anchor="middle" size={12} weight={700}>{title}</Txt>}
      <text
        transform={`translate(${w / 2 + 2.5} ${h / 2 + (title ? 16 : 0)}) rotate(-90)`}
        fontSize={7}
        fontWeight={600}
        textAnchor="middle"
        fill="#444"
        letterSpacing={0.4}
      >
        {sub}
      </text>
    </Box>
  );
}

function Iom({ slot, x, y, w, h, ctx }: { slot: IomSlot | undefined; x: number; y: number; w: number; h: number; ctx: RearCtx }) {
  if (!slot?.card) {
    return (
      <Box x={x} y={y} w={w} h={h} fill={METAL.rearDark} stroke="#555">
        <Txt x={w / 2} y={h / 2 + 3} anchor="middle" size={8} fill="#777">
          {slot ? `IOM${slot.slot}` : ""}
        </Txt>
      </Box>
    );
  }
  const c = slot.card;
  return (
    <g>
      <Box x={x} y={y} w={w} h={h} fill={c.proto === "FC" ? "#dde2ea" : METAL.rearSlot}>
        <title>{`IOM${slot.slot} · ${c.model ?? ""}\n${c.description}`}</title>
        <Box x={3} y={3} w={20} h={h - 8} fill="#f3f3f3" stroke="#6f7276" rx={2}>
          <Led p={ctx.p} x={6} y={h - 20} size={7} on color={c.health_ok ? "#6fd44a" : "#ef4444"} />
        </Box>
        <Txt x={28} y={9}>{`IOM${slot.slot} · ${c.label}`}</Txt>
      </Box>
      <SfpRow ports={slot.ports} x={x + 26} y={y + 11} w={w - 30} h={h - 13} ctx={ctx} />
    </g>
  );
}

function ControllerRow3000({ ctrl, y, ctx }: { ctrl: Controller; y: number; ctx: RearCtx }) {
  const H = ROW_H - 2;
  const half = (H - 6) / 2;
  const ge = ctrl.onboard.filter((p) => p.shape === "rj45");
  const tenGe = ctrl.onboard.filter((p) => p.shape !== "rj45");
  const staticPort = (name: string, link: boolean): Port => ({ id: `static-${name}-${ctrl.id}`, name, shape: "rj45", link_up: link, assignable: false });

  return (
    <g transform={`translate(${ROW_X} ${y})`}>
      <title>{ctrl.description}</title>
      <rect width={ROW_W} height={ROW_H} fill={METAL.rear} stroke={METAL.rearEdge} />
      <VerticalTag x={1} w={20} h={H - 2} title={ctrl.id} sub="CTRL" />

      {/* BBU */}
      <Box x={24} y={2} w={64} h={H - 4} fill="#e3e4e5" stroke="#85888c" rx={2}>
        <Txt x={5} y={12} weight={600}>BBU</Txt>
        <rect x={40} y={2} width={20} height={9} fill="#9bc53d" stroke="#6f8f25" />
        <rect x={5} y={30} width={54} height={12} rx={2} fill="#3d4044" />
        <circle cx={50} cy={64} r={8} fill="#e8b30e" stroke="#77797c" strokeWidth={2} />
        <Led p={ctx.p} x={6} y={H - 18} on={ctrl.bbu?.health_ok ?? false} color={ctrl.bbu?.health_ok ? "#6fd44a" : "#ef4444"} />
      </Box>

      {/* Aération, MGMT / MAINT / série */}
      <Vent p={ctx.p} x={90} y={3} w={252} h={34} />
      <Vent p={ctx.p} x={90} y={37} w={12} h={H - 40} />
      <Vent p={ctx.p} x={330} y={37} w={12} h={H - 40} />
      {ctrl.mgmt && (
        <>
          <Txt x={112} y={46}>MGMT</Txt>
          <PortGlyph port={{ ...ctrl.mgmt, shape: "rj45" }} x={108} y={48} w={42} h={40} label={ctrl.mgmt.ip ?? "MGMT"} ctx={ctx} />
        </>
      )}
      {ctrl.maintenance && (
        <>
          <Txt x={180} y={46}>MAINT</Txt>
          <PortGlyph port={staticPort("MAINT", ctrl.maintenance.link_up)} x={176} y={48} w={42} h={40} ctx={ctx} static />
        </>
      )}
      <rect x={250} y={40} width={36} height={5} fill="#9bc53d" stroke="#6f8f25" />
      <PortGlyph port={staticPort("SERIAL", false)} x={246} y={48} w={42} h={40} label="serial" ctx={ctx} static />

      {/* GE onboard 2x2 */}
      <Box x={346} y={2} w={80} h={H - 4} />
      <Txt x={386} y={11} anchor="middle" weight={600}>GE</Txt>
      {ge.map((port, i) => (
        <PortGlyph key={port.id} port={port} x={352 + Math.floor(i / 2) * 37} y={14 + (i % 2) * 42} w={33} h={40} ctx={ctx} />
      ))}
      <Vent p={ctx.p} x={428} y={3} w={18} h={H - 6} />

      {/* IOM0 au-dessus du 10GE onboard, IOM1 au-dessus d'IOM2 */}
      <Iom slot={ctrl.slots[0]} x={448} y={2} w={206} h={half} ctx={ctx} />
      <Box x={448} y={4 + half} w={206} h={half} />
      <Txt x={452} y={14 + half} weight={600}>10GE</Txt>
      <SfpRow ports={tenGe} x={474} y={14 + half} w={176} h={half - 10} ctx={ctx} />
      <Iom slot={ctrl.slots[1]} x={658} y={2} w={204} h={half} ctx={ctx} />
      <Iom slot={ctrl.slots[2]} x={658} y={4 + half} w={204} h={half} ctx={ctx} />

      <VerticalTag x={865} w={20} h={H - 2} sub="CTM" />
    </g>
  );
}

/** OceanProtect X3000 (châssis 2U, 2 contrôleurs). Gabarit relevé sur la vue
 * arrière DeviceManager : poignée + bande d'état à gauche, 4 ports GE RJ45 (P0-P3)
 * en 2x2, module boot + CTM, carte IOM0 (4 cages SFP+ I0-I3), paire optique
 * onboard (P4-P5), grande zone noire iBMC, puis cluster MGMT / MAINT / série à
 * droite. Tous les ports réels restent cliquables (données issues de l'API). */
function ControllerRowOP({ ctrl, x, y, ctx }: { ctrl: Controller; x: number; y: number; ctx: RearCtx }) {
  const H = ROW_H - 2;
  const half = (H - 6) / 2;
  const ge = ctrl.onboard.filter((p) => p.shape === "rj45"); // P0-P3 (GE électrique)
  const optical = ctrl.onboard.filter((p) => p.shape !== "rj45"); // P4-P5 (SFP optique)
  const staticPort = (name: string, link: boolean): Port => ({ id: `static-${name}-${ctrl.id}`, name, shape: "rj45", link_up: link, assignable: false });

  return (
    <g transform={`translate(${x} ${y})`}>
      <title>{ctrl.description}</title>
      <rect width={ROW_W} height={ROW_H} fill={METAL.rear} stroke={METAL.rearEdge} />
      <VerticalTag x={1} w={20} h={H - 2} title={ctrl.id} sub="CTRL" />

      {/* Poignée d'éjection + bande d'état verte */}
      <rect x={24} y={3} width={5} height={H - 6} fill="#9bc53d" stroke="#6f8f25" />
      <Box x={31} y={3} w={16} h={H - 6} fill="#f5f5f5" stroke="#8f9296" rx={2}>
        <rect x={6} y={8} width={2} height={H - 40} fill="#b8babc" />
        <rect x={9} y={8} width={2} height={H - 40} fill="#b8babc" />
        <Led p={ctx.p} x={4} y={H - 18} size={6} on={ctrl.health_ok} color={ctrl.health_ok ? "#6fd44a" : "#ef4444"} />
      </Box>

      {/* GE onboard P0-P3 en 2x2 (P0/P1 à gauche, P2/P3 à droite) */}
      <Txt x={52} y={9} weight={600}>P0·P1</Txt>
      <Txt x={96} y={9} weight={600}>P2·P3</Txt>
      {ge.map((port, i) => (
        <PortGlyph key={port.id} port={port} x={52 + Math.floor(i / 2) * 44} y={12 + (i % 2) * 44} w={40} h={40} ctx={ctx} />
      ))}

      {/* Module boot + étiquette CTM + barre série */}
      <Box x={142} y={6} w={20} h={half + 4} fill="#f7f7f7" stroke="#8f9296" rx={2}>
        <rect x={8} y={6} width={2} height={half - 16} fill="#c3c5c7" />
        <rect x={11} y={6} width={2} height={half - 16} fill="#c3c5c7" />
        <Led p={ctx.p} x={5} y={half - 8} size={6} on color="#6fd44a" />
      </Box>
      <Box x={118} y={H - 22} w={44} h={16} fill="#e9eaeb" stroke="#8f9296" rx={2}>
        <Txt x={22} y={11} anchor="middle" weight={700}>CTM</Txt>
      </Box>
      <rect x={52} y={H - 17} width={58} height={11} rx={1.5} fill="#2b2b2b" />
      {[0, 1, 2].map((i) => (
        <path key={i} d={`M${66 + i * 18} ${H - 14.5} l3 3 l-3 3 l-3 -3 Z`} fill="#e8c20e" />
      ))}

      {/* Carte IOM0 : 4 cages SFP+ (I0-I3) */}
      <Iom slot={ctrl.slots[0]} x={172} y={4} w={256} h={half} ctx={ctx} />
      {/* Paire optique onboard P4-P5 */}
      <Box x={172} y={8 + half} w={132} h={half - 10}>
        <Txt x={4} y={11} weight={600}>ETH</Txt>
        <SfpRow ports={optical} x={24} y={13} w={104} h={half - 24} ctx={ctx} />
      </Box>
      <Vent p={ctx.p} x={432} y={4} w={12} h={H - 8} />

      {/* Zone iBMC (emplacement d'extension vide) */}
      <VerticalTag x={448} w={16} h={H - 2} sub="iBMC" />
      <Box x={466} y={4} w={379} h={half} fill="#111214" stroke="#333">
        <rect x={6} y={6} width={30} height={half - 14} rx={2} fill="#1d1f22" stroke="#3a3c3f" />
      </Box>

      {/* Cluster MGMT / MAINT / série (3 RJ45) sous la zone iBMC */}
      <Vent p={ctx.p} x={466} y={10 + half} w={120} h={half - 14} />
      {ctrl.mgmt && (
        <>
          <Txt x={620} y={10 + half} weight={600}>MGMT</Txt>
          <PortGlyph port={{ ...ctrl.mgmt, shape: "rj45" }} x={616} y={12 + half} w={42} h={half - 14} label={ctrl.mgmt.ip ?? "MGMT"} ctx={ctx} />
        </>
      )}
      {ctrl.maintenance && (
        <>
          <Txt x={668} y={10 + half} weight={600}>MAINT</Txt>
          <PortGlyph port={staticPort("MAINT", ctrl.maintenance.link_up)} x={664} y={12 + half} w={42} h={half - 14} ctx={ctx} static />
        </>
      )}
      <PortGlyph port={staticPort("SERIAL", false)} x={712} y={12 + half} w={42} h={half - 14} label="serial" ctx={ctx} static />

      <VerticalTag x={865} w={20} h={H - 2} sub="CTM" />
    </g>
  );
}

/** Modèle sans gabarit relevé : ports onboard puis emplacements IOM à la suite. */
function ControllerRowGeneric({ ctrl, y, ctx }: { ctrl: Controller; y: number; ctx: RearCtx }) {
  const H = ROW_H - 2;
  const slotW = Math.min(200, (ROW_W - 200) / Math.max(1, ctrl.slots.length));
  const half = (H - 6) / 2;
  return (
    <g transform={`translate(${ROW_X} ${y})`}>
      <rect width={ROW_W} height={ROW_H} fill={METAL.rear} stroke={METAL.rearEdge} />
      <VerticalTag x={1} w={20} h={H - 2} title={ctrl.id} sub="CTRL" />
      {ctrl.mgmt && <PortGlyph port={{ ...ctrl.mgmt, shape: "rj45" }} x={30} y={10} w={42} h={40} label={ctrl.mgmt.ip ?? "MGMT"} ctx={ctx} />}
      <Box x={80} y={2} w={110} h={H - 4} />
      <SfpRow ports={ctrl.onboard} x={84} y={10} w={102} h={40} ctx={ctx} />
      {ctrl.slots.map((s, i) => (
        <Iom key={s.slot} slot={s} x={196 + i * (slotW + 4)} y={2} w={slotW} h={half * 2} ctx={ctx} />
      ))}
    </g>
  );
}

function Psu({ psu, y, p }: { psu: Chassis["psus"][number]; y: number; p: string }) {
  return (
    <g transform={`translate(${PSU_X} ${y})`}>
      <title>{`${psu.name} · ${psu.model}`}</title>
      <rect width={PSU_W} height={ROW_H} fill={METAL.rear} stroke={METAL.rearEdge} />
      <circle cx={58} cy={50} r={42} fill="#3a3c3f" stroke="#8d9094" strokeWidth={3} />
      {Array.from({ length: 6 }, (_, i) => (
        <path key={i} d="M58 50 L58 14 A36 36 0 0 1 82 22 Z" fill="#c9cbcd" opacity={0.85} transform={`rotate(${i * 60} 58 50)`} />
      ))}
      <circle cx={58} cy={50} r={7} fill="#3a3c3f" stroke="#c9cbcd" strokeWidth={2} />
      <rect x={8} y={44} width={148} height={12} rx={2} fill="#3d4044" />
      <Led p={p} x={166} y={8} size={10} on={psu.health_ok} color={psu.health_ok ? "#6fd44a" : "#ef4444"} />
      <rect x={178} y={6} width={22} height={9} fill="#9bc53d" stroke="#6f8f25" />
      <rect x={140} y={24} width={56} height={60} rx={4} fill="#151515" stroke="#4a4c4f" strokeWidth={2} />
      <text transform="translate(212 50) rotate(-90)" fontSize={7} fontWeight={600} textAnchor="middle" fill="#444">
        {psu.name}
      </text>
    </g>
  );
}

/** Alimentation OceanProtect : module latéral pleine hauteur, grille perforée +
 * prise secteur C14 en bas ; teinte rouge en défaut (constaté sur le lab : PSU0 HS
 * apparaît en rouge sur la vue DeviceManager). Flanque les contrôleurs (une à
 * gauche, une à droite), d'où le passage de `x`/`w`/`h`. */
function PsuOP({ psu, x, y, w, h, p }: { psu: Chassis["psus"][number]; x: number; y: number; w: number; h: number; p: string }) {
  const bad = !psu.health_ok;
  const mesh = bad ? "#b35a5a" : "#cfd1d3";
  const dot = bad ? "#7d3a3a" : "#9a9da1";
  const cols = Math.floor((w - 20) / 7.4);
  const rows = Math.floor((h - 46) / 8.3);
  const cx = w / 2;
  return (
    <g transform={`translate(${x} ${y})`}>
      <title>{`${psu.name} · ${psu.model}${bad ? " · DÉFAUT" : ""}`}</title>
      <rect width={w} height={h} fill={bad ? "#a65151" : METAL.rear} stroke={METAL.rearEdge} />
      {/* Poignée haute */}
      <rect x={cx - 40} y={6} width={80} height={6} rx={2} fill="#e8b30e" stroke="#9a7a0a" />
      {/* Grille perforée */}
      <rect x={10} y={16} width={w - 20} height={h - 60} rx={2} fill={mesh} stroke="#7c7f83" />
      {Array.from({ length: rows }, (_, r) =>
        Array.from({ length: cols }, (_, c) => (
          <circle key={`${r}-${c}`} cx={16 + c * 7.4} cy={24 + r * 8.3} r={1.7} fill={dot} />
        )),
      )}
      {/* Prise secteur C14 + voyant d'état en bas */}
      <rect x={cx - 26} y={h - 40} width={52} height={32} rx={4} fill="#151515" stroke="#4a4c4f" strokeWidth={2} />
      <rect x={cx - 9} y={h - 33} width={6} height={9} rx={1} fill="#3d4044" />
      <rect x={cx + 3} y={h - 33} width={6} height={9} rx={1} fill="#3d4044" />
      <rect x={cx - 3} y={h - 21} width={6} height={9} rx={1} fill="#3d4044" />
      <Led p={p} x={16} y={h - 22} size={9} on={psu.health_ok} color={psu.health_ok ? "#6fd44a" : "#ef4444"} />
      <text transform={`translate(${w - 8} ${h / 2}) rotate(-90)`} fontSize={8} fontWeight={600} textAnchor="middle" fill="#444">
        {psu.name}
      </text>
    </g>
  );
}

/** Face arrière OceanProtect : deux contrôleurs empilés au centre, flanqués d'une
 * alimentation pleine hauteur de chaque côté (red = PSU0 HS, gris = PSU1 OK). */
function RearViewOP({ chassis, p, ctx }: { chassis: Chassis; p: string; ctx: RearCtx }) {
  const PSU_W_OP = 196;
  const n = Math.max(chassis.controllers.length, 1);
  const h = PAD * 2 + n * ROW_H + (n - 1) * GAP;
  const innerH = h - PAD * 2;
  const ctrlX = EAR_W + 4 + PSU_W_OP + 6;
  const W_OP = ctrlX + ROW_W + 6 + PSU_W_OP + 4 + EAR_W;
  const rightPsuX = W_OP - EAR_W - 4 - PSU_W_OP;
  const [leftPsu, rightPsu] = chassis.psus;

  return (
    <svg viewBox={`0 0 ${W_OP} ${h}`} className="block h-auto w-full select-none" role="group">
      <SvgDefs p={p} />
      <rect width={W_OP} height={h} rx={3} fill={`url(#${p}-rear)`} stroke="#4d5054" />
      {[0, W_OP - EAR_W - 2].map((x) => (
        <g key={x}>
          <rect x={x} y={0} width={EAR_W} height={h - 2} fill="#b8bbbe" stroke="#7a7d81" />
          <circle cx={x + 14} cy={h * 0.25} r={7} fill={`url(#${p}-screw)`} stroke="#55585c" />
          <circle cx={x + 14} cy={h * 0.75} r={7} fill={`url(#${p}-screw)`} stroke="#55585c" />
        </g>
      ))}
      {leftPsu && <PsuOP psu={leftPsu} x={EAR_W + 4} y={PAD} w={PSU_W_OP} h={innerH} p={p} />}
      {chassis.controllers.map((c, i) => (
        <ControllerRowOP key={c.id} ctrl={c} x={ctrlX} y={PAD + i * (ROW_H + GAP)} ctx={ctx} />
      ))}
      {rightPsu && <PsuOP psu={rightPsu} x={rightPsuX} y={PAD} w={PSU_W_OP} h={innerH} p={p} />}
    </svg>
  );
}

export function RearView({ chassis, ...handlers }: { chassis: Chassis } & Omit<RearCtx, "p">) {
  const p = useId().replace(/:/g, "");
  const ctx: RearCtx = { p, ...handlers };
  if (chassis.layout === "op_2u12lff") return <RearViewOP chassis={chassis} p={p} ctx={ctx} />;
  const n = Math.max(chassis.controllers.length, chassis.psus.length, 1);
  const h = PAD * 2 + n * ROW_H + (n - 1) * GAP;
  const Row = chassis.layout === "3000" ? ControllerRow3000 : ControllerRowGeneric;

  return (
    <svg viewBox={`0 0 ${W} ${h}`} className="block h-auto w-full select-none" role="group">
      <SvgDefs p={p} />
      <rect width={W} height={h} rx={3} fill={`url(#${p}-rear)`} stroke="#4d5054" />
      {[0, W - EAR_W - 2].map((x) => (
        <g key={x}>
          <rect x={x} y={0} width={EAR_W} height={h - 2} fill="#b8bbbe" stroke="#7a7d81" />
          <circle cx={x + 14} cy={h * 0.25} r={7} fill={`url(#${p}-screw)`} stroke="#55585c" />
          <circle cx={x + 14} cy={h * 0.75} r={7} fill={`url(#${p}-screw)`} stroke="#55585c" />
        </g>
      ))}
      {chassis.controllers.map((c, i) => (
        <Row key={c.id} ctrl={c} y={PAD + i * (ROW_H + GAP)} ctx={ctx} />
      ))}
      {chassis.psus.map((psu, i) => (
        <Psu key={psu.name} psu={psu} y={PAD + i * (ROW_H + GAP)} p={p} />
      ))}
    </svg>
  );
}
