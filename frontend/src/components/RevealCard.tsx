/**
 * RevealCard — outer container with a base layer and an accent overlay that
 * expands from a circle clip-path on hover. CSS-only animation (see
 * `.reveal-card` rules in index.css), no JS animation library required.
 *
 * Usage:
 *   <RevealCard
 *     accentColor="#AAFF00"
 *     base={<DefaultBody />}
 *     overlay={<AccentedBody />}
 *   />
 */

import { ReactNode } from "react";

interface Props {
  base: ReactNode;
  overlay: ReactNode;
  accentColor: string;
  className?: string;
}

export default function RevealCard({ base, overlay, accentColor, className = "" }: Props) {
  return (
    <div
      className={`reveal-card ${className}`}
      style={{ borderColor: accentColor }}
    >
      {base}
      <div className="reveal-card-overlay absolute inset-0">{overlay}</div>
    </div>
  );
}
