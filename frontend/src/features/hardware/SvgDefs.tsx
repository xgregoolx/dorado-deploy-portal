import { METAL } from "./palette";

/** Motifs partagés d'un dessin : `p` préfixe les ids (plusieurs SVG par page). */
export function SvgDefs({ p }: { p: string }) {
  return (
    <defs>
      {/* Grille hexagonale des façades de tiroir */}
      <pattern id={`${p}-hex`} width="9" height="15.6" patternUnits="userSpaceOnUse" patternTransform="scale(0.9)">
        <path
          d="M4.5 0 L9 2.6 L9 7.8 L4.5 10.4 L0 7.8 L0 2.6 Z M4.5 15.6 L4.5 10.4 M0 2.6 L-4.5 0 M9 2.6 L13.5 0"
          fill="none"
          stroke="#4a4d52"
          strokeWidth="1.3"
        />
      </pattern>
      {/* Grille d'aération arrière */}
      <pattern id={`${p}-vent`} width="6" height="6" patternUnits="userSpaceOnUse">
        <rect width="6" height="6" fill={METAL.rear} />
        <rect x="2" y="2" width="4" height="4" fill="#45484c" />
      </pattern>
      <linearGradient id={`${p}-ear`} x1="0" x2="1">
        <stop offset="0" stopColor={METAL.ear} />
        <stop offset="0.5" stopColor={METAL.earLight} />
        <stop offset="1" stopColor={METAL.ear} />
      </linearGradient>
      <linearGradient id={`${p}-handle`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stopColor={METAL.handleLight} />
        <stop offset="1" stopColor={METAL.handle} />
      </linearGradient>
      <linearGradient id={`${p}-rear`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stopColor="#b4b7ba" />
        <stop offset="1" stopColor="#9a9da1" />
      </linearGradient>
      <linearGradient id={`${p}-hole`} x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stopColor="#3b3c3e" />
        <stop offset="1" stopColor="#18191a" />
      </linearGradient>
      <radialGradient id={`${p}-screw`}>
        <stop offset="0.35" stopColor="#f2f2f2" />
        <stop offset="0.5" stopColor="#8d9094" />
        <stop offset="0.7" stopColor="#e0e1e2" />
      </radialGradient>
      <filter id={`${p}-glow`} x="-100%" y="-100%" width="300%" height="300%">
        <feGaussianBlur stdDeviation="1.4" result="b" />
        <feMerge>
          <feMergeNode in="b" />
          <feMergeNode in="SourceGraphic" />
        </feMerge>
      </filter>
    </defs>
  );
}
