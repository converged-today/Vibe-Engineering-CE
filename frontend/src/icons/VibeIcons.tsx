/**
 * SPDX-License-Identifier: AGPL-3.0-only
 * 来源为 Vibe-CAE 1ebfc93 的 frontend/src/icons/VibeIcons.tsx，图标母版与规范见原仓。
 * VibeWorks 统一精密双色调工程图标集（20×20 网格 · 1.5px 圆头描边 · rx=2 机械微倒角 · 14% 双色调面）
 * 严格遵循 docs/ui-design-system.md 与 docs/assets/vibeworks-icons.svg 母版。
 */

import type { ReactNode } from "react";

export type VibeIconName =
  | "vw-brand"
  | "vw-flow"
  | "vw-cad"
  | "node-system"
  | "node-part"
  | "node-target"
  | "mesh-solid"
  | "mesh-shell"
  | "mesh-cfd"
  | "an-static"
  | "an-modal"
  | "act-material"
  | "git-branch"
  | "git-merge"
  | "git-baseline"
  | "act-rebind"
  | "act-cad-bridge"
  | "act-ghost-overlay"
  | "gate-fingerprint"
  | "rpt-master"
  | "status-passed"
  | "status-failed"
  | "status-stale"
  | "status-inconclusive"
  | "status-unverified";

export const VIBE_ICON_NAMES: readonly VibeIconName[] = [
  "vw-brand",
  "vw-flow",
  "vw-cad",
  "node-system",
  "node-part",
  "node-target",
  "mesh-solid",
  "mesh-shell",
  "mesh-cfd",
  "an-static",
  "an-modal",
  "act-material",
  "git-branch",
  "git-merge",
  "git-baseline",
  "act-rebind",
  "act-cad-bridge",
  "act-ghost-overlay",
  "gate-fingerprint",
  "rpt-master",
  "status-passed",
  "status-failed",
  "status-stale",
  "status-inconclusive",
  "status-unverified",
] as const;

const GLYPHS: Record<VibeIconName, ReactNode> = {
  "vw-brand": (
    <>
      <path
        d="M10 2.2 17 6.2v7.6l-7 4-7-4V6.2l7-4Z"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M6.5 7.5 10 13.8l3.5-6.3M10 2.2v4M17 6.2l-3.5 1.3M3 6.2l3.5 1.3"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "vw-flow": (
    <>
      <rect
        x="2.5"
        y="7.5"
        width="4.5"
        height="5"
        rx="1.5"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="13"
        y="3"
        width="4.5"
        height="4.5"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="13"
        y="12.5"
        width="4.5"
        height="4.5"
        rx="1.5"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M7 10h2.5c1.2 0 1.5-.8 1.5-2.2V5.2h2M9.5 10c1.2 0 1.5.8 1.5 2.2v2.6h2"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "vw-cad": (
    <>
      <path
        d="M10 2.5 16.8 6.3v7.4L10 17.5 3.2 13.7V6.3L10 2.5Z"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M10 10 16.8 6.3v7.4L10 17.5V10Z"
        fill="currentColor"
        fillOpacity="0.15"
      />
      <path
        d="M3.2 6.3 10 10l6.8-3.7M10 10v7.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="6.2" r="1.1" fill="currentColor" />
    </>
  ),
  "node-system": (
    <>
      <rect
        x="3"
        y="3"
        width="14"
        height="5"
        rx="1.8"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="3"
        y="11.5"
        width="6"
        height="5.5"
        rx="1.8"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="11"
        y="11.5"
        width="6"
        height="5.5"
        rx="1.8"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M6 8v3.5M14 8v3.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "node-part": (
    <>
      <path
        d="M4 4.5A1.5 1.5 0 0 1 5.5 3h4.2a1.5 1.5 0 0 1 1.5 1.5V8h3.3A1.5 1.5 0 0 1 16 9.5v5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 4 14.5v-10Z"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="7.5" cy="6.5" r="1.2" fill="currentColor" />
      <circle
        cx="12.5"
        cy="12.5"
        r="1.3"
        stroke="currentColor"
        strokeWidth="1.4"
      />
    </>
  ),
  "node-target": (
    <>
      <circle
        cx="10"
        cy="10"
        r="6.8"
        fill="currentColor"
        fillOpacity="0.12"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <circle
        cx="10"
        cy="10"
        r="3"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M10 2v2.2M10 15.8V18M2 10h2.2M15.8 10H18"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "mesh-solid": (
    <>
      <path
        d="M10 2.5 17 14.8l-7 2.7-7-2.7L10 2.5Z"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M10 2.5v15M3 14.8l7-4.3 7 4.3"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="2.5" r="1.2" fill="currentColor" />
      <circle cx="10" cy="10.5" r="1.2" fill="currentColor" />
    </>
  ),
  "mesh-shell": (
    <>
      <path
        d="M3 12.5 8.5 7l8.5 2.2-5.5 5.6L3 12.5Z"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M7.2 9.8 12.8 11.2M10 8.1l-1.5 5.4"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeOpacity="0.75"
      />
      <path
        d="M10 9.5V3.5m0 0L8 5.4m2-1.9 2 1.9"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "mesh-cfd": (
    <>
      <rect
        x="2.5"
        y="4"
        width="15"
        height="12"
        rx="2"
        fill="currentColor"
        fillOpacity="0.12"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M4.5 7.2c2.5 0 2.8-1.2 5.3-1.2s2.8 1.2 5.7 1.2M4.5 10h11M4.5 12.8c2.5 0 2.8 1.2 5.3 1.2s2.8-1.2 5.7-1.2"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </>
  ),
  "an-static": (
    <>
      <rect
        x="3"
        y="12.5"
        width="14"
        height="3.5"
        rx="1.2"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M10 3v6.5m0 0-2.3-2.2M10 9.5l2.3-2.2M5.5 3v4.5M14.5 3v4.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path
        d="M3.5 17.5h13"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "an-modal": (
    <>
      <path
        d="M2.5 10h15"
        stroke="currentColor"
        strokeWidth="1.2"
        strokeDasharray="2 2"
        strokeOpacity="0.6"
      />
      <path
        d="M2.5 10c2-6 4.5-6 7.5 0s5.5 6 7.5 0"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="2.5" cy="10" r="1.4" fill="currentColor" />
      <circle cx="10" cy="10" r="1.3" fill="currentColor" />
      <circle cx="17.5" cy="10" r="1.4" fill="currentColor" />
    </>
  ),
  "act-material": (
    <>
      <rect
        x="2.5"
        y="3.5"
        width="9.5"
        height="13"
        rx="2"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.2 7h4M5.2 10h4M5.2 13h2.2"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
      <path
        d="M12 10h5.2m0 0-2-2m2 2-2 2"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "git-branch": (
    <>
      <circle
        cx="5.5"
        cy="4.5"
        r="2"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <circle
        cx="5.5"
        cy="15.5"
        r="2"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <circle
        cx="14.5"
        cy="9.5"
        r="2"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 6.5v7M5.5 7.5c0 2 2.5 2 7 2"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "git-merge": (
    <>
      <circle
        cx="5.5"
        cy="4.5"
        r="1.9"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <circle
        cx="14.5"
        cy="5.5"
        r="1.9"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <circle
        cx="5.5"
        cy="15.5"
        r="2.1"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 6.5v6.8M14.5 7.4c0 3.2-3.5 4.2-9 4.8"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
    </>
  ),
  "git-baseline": (
    <>
      <path
        d="M2.5 10h4.3M13.2 10h4.3"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
      />
      <path
        d="M10 5.2 14.8 10 10 14.8 5.2 10 10 5.2Z"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <circle cx="10" cy="10" r="1.3" fill="currentColor" />
    </>
  ),
  "act-rebind": (
    <>
      <rect
        x="2.5"
        y="4"
        width="6"
        height="6"
        rx="1.5"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <rect
        x="11.5"
        y="10"
        width="6"
        height="6"
        rx="1.5"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M11 4.8h3a2 2 0 0 1 2 2v1.2m0 0-1.6-1.5M16 8l1.6-1.5M9 15.2H6a2 2 0 0 1-2-2V12"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "act-cad-bridge": (
    <>
      <path
        d="M10 5.5 14 7.8v4.4l-4 2.3-4-2.3V7.8l4-2.3Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <path
        d="M4.2 6A7.3 7.3 0 0 1 16 7.2M16 4.2v3h-3M15.8 14A7.3 7.3 0 0 1 4 12.8M4 15.8v-3h3"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "act-ghost-overlay": (
    <>
      <rect
        x="3"
        y="3.5"
        width="9.5"
        height="9.5"
        rx="2"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeDasharray="2.2 2"
      />
      <rect
        x="7.5"
        y="7"
        width="9.5"
        height="9.5"
        rx="2"
        fill="currentColor"
        fillOpacity="0.18"
        stroke="currentColor"
        strokeWidth="1.5"
      />
    </>
  ),
  "gate-fingerprint": (
    <>
      <path
        d="M10 2.3 16.2 4.8v4.8c0 4.1-2.6 6.8-6.2 8.2-3.6-1.4-6.2-4.1-6.2-8.2V4.8L10 2.3Z"
        fill="currentColor"
        fillOpacity="0.14"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <rect
        x="7.6"
        y="9.2"
        width="4.8"
        height="4"
        rx="1"
        stroke="currentColor"
        strokeWidth="1.4"
      />
      <path
        d="M8.6 9.2V7.8a1.4 1.4 0 0 1 2.8 0v1.4"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
    </>
  ),
  "rpt-master": (
    <>
      <rect
        x="2.5"
        y="3.5"
        width="15"
        height="11.5"
        rx="2"
        fill="currentColor"
        fillOpacity="0.13"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="M5.5 7h4M5.5 9.8h4M5.5 12.2h2.5M10 15v2.5M7 17.5h6"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinecap="round"
      />
      <rect
        x="11.2"
        y="6.6"
        width="3.8"
        height="5.4"
        rx="1"
        stroke="currentColor"
        strokeWidth="1.3"
      />
    </>
  ),
  "status-passed": (
    <>
      <circle
        cx="10"
        cy="10"
        r="7"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
      />
      <path
        d="m6.8 10.2 2.2 2.2 4.4-4.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "status-failed": (
    <>
      <path
        d="M7.1 2.8h5.8l4.3 4.3v5.8l-4.3 4.3H7.1l-4.3-4.3V7.1l4.3-4.3Z"
        fill="currentColor"
        fillOpacity="0.16"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="m7.6 7.6 4.8 4.8m0-4.8-4.8 4.8"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </>
  ),
  "status-stale": (
    <>
      <circle
        cx="10"
        cy="10"
        r="7"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeDasharray="10 3"
      />
      <path
        d="M10 6.5v3.7l2.5 1.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </>
  ),
  "status-inconclusive": (
    <>
      <path
        d="M10 2.6 17.4 10 10 17.4 2.6 10 10 2.6Z"
        fill="currentColor"
        fillOpacity="0.15"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinejoin="round"
      />
      <path
        d="M10 6.8v3.8"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
      <circle cx="10" cy="13.2" r="0.9" fill="currentColor" />
    </>
  ),
  "status-unverified": (
    <circle
      cx="10"
      cy="10"
      r="7"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.5"
      strokeDasharray="3.2 2.4"
    />
  ),
};

export function VibeIcon({
  name,
  size = 18,
  className = "",
  title,
}: {
  name: VibeIconName;
  size?: number;
  className?: string;
  title?: string;
}) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 20 20"
      width={size}
      height={size}
      fill="none"
      className={"vw-icon " + className}
      aria-hidden={title ? undefined : true}
      role={title ? "img" : undefined}
      aria-label={title}
    >
      {title ? <title>{title}</title> : null}
      {GLYPHS[name]}
    </svg>
  );
}

export type VerificationStatus =
  | "passed"
  | "failed"
  | "stale"
  | "inconclusive"
  | "unverified";

const STATUS_META: Record<
  VerificationStatus,
  { icon: VibeIconName; label: string; cls: string }
> = {
  passed: { icon: "status-passed", label: "已达标", cls: "vw-badge-passed" },
  failed: { icon: "status-failed", label: "超标", cls: "vw-badge-failed" },
  stale: { icon: "status-stale", label: "上游已改", cls: "vw-badge-stale" },
  inconclusive: {
    icon: "status-inconclusive",
    label: "物理存疑",
    cls: "vw-badge-inc",
  },
  unverified: {
    icon: "status-unverified",
    label: "未验证",
    cls: "vw-badge-unverified",
  },
};

export function StatusBadge({
  status,
  compact = false,
}: {
  status: VerificationStatus;
  compact?: boolean;
}) {
  const meta = STATUS_META[status] ?? STATUS_META.unverified;
  return (
    <span className={"vw-status-badge " + meta.cls} title={meta.label}>
      <VibeIcon name={meta.icon} size={14} />
      {!compact && <span>{meta.label}</span>}
    </span>
  );
}
