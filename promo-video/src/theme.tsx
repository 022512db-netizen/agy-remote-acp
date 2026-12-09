import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";

export const FONT_SANS =
  '"PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif';
export const FONT_MONO =
  '"SF Mono", Menlo, Monaco, Consolas, "Liberation Mono", monospace';

export const COLORS = {
  bgDark: "#080B12",
  bgSlate: "#0B1120",
  surface: "rgba(17, 24, 39, 0.84)",
  surfaceStrong: "rgba(15, 23, 42, 0.94)",
  border: "rgba(148, 163, 184, 0.18)",
  borderStrong: "rgba(148, 163, 184, 0.30)",
  text: "#F8FAFC",
  textSecondary: "#CBD5E1",
  textMuted: "#94A3B8",
  red: "#F87171",
  redSoft: "rgba(239, 68, 68, 0.16)",
  amber: "#FBBF24",
  amberSoft: "rgba(245, 158, 11, 0.16)",
  emerald: "#34D399",
  emeraldStrong: "#10B981",
  emeraldSoft: "rgba(16, 185, 129, 0.16)",
  sky: "#38BDF8",
  skySoft: "rgba(56, 189, 248, 0.16)",
  indigo: "#818CF8",
};

export const AmbientBackdrop: React.FC<{
  mood: "pain" | "hope" | "tech" | "clean" | "calm" | "outro";
}> = ({ mood }) => {
  const frame = useCurrentFrame();
  const drift = Math.sin(frame * 0.02) * 35;

  const palettes: Record<string, [string, string, string]> = {
    pain: ["#090A0F", "rgba(239, 68, 68, 0.14)", "rgba(100, 116, 139, 0.10)"],
    hope: ["#07111E", "rgba(56, 189, 248, 0.22)", "rgba(52, 211, 153, 0.18)"],
    tech: ["#08101E", "rgba(14, 165, 233, 0.18)", "rgba(16, 185, 129, 0.15)"],
    clean: ["#090F1C", "rgba(16, 185, 129, 0.18)", "rgba(99, 102, 241, 0.16)"],
    calm: ["#08111D", "rgba(20, 184, 166, 0.17)", "rgba(56, 189, 248, 0.16)"],
    outro: ["#060C18", "rgba(52, 211, 153, 0.22)", "rgba(56, 189, 248, 0.24)"],
  };
  const [base, glowA, glowB] = palettes[mood];

  return (
    <AbsoluteFill style={{ backgroundColor: base, overflow: "hidden" }}>
      {/* Subtle engineering grid */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundImage:
            "linear-gradient(rgba(148,163,184,0.045) 1px, transparent 1px), linear-gradient(90deg, rgba(148,163,184,0.045) 1px, transparent 1px)",
          backgroundSize: "64px 64px",
        }}
      />
      {/* Left ambient orb */}
      <div
        style={{
          position: "absolute",
          left: -180 + drift,
          top: -160,
          width: 900,
          height: 900,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${glowA} 0%, transparent 68%)`,
        }}
      />
      {/* Right ambient orb */}
      <div
        style={{
          position: "absolute",
          right: -180 - drift,
          bottom: -220,
          width: 960,
          height: 960,
          borderRadius: "50%",
          background: `radial-gradient(circle, ${glowB} 0%, transparent 68%)`,
        }}
      />
      {/* Cinematic soft vignette */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(ellipse at center, transparent 52%, rgba(2, 6, 15, 0.62) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};

export const ChapterBadge: React.FC<{
  step: string;
  label: string;
  color: string;
}> = ({ step, label, color }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  return (
    <div
      style={{
        position: "absolute",
        top: 56,
        left: 88,
        display: "flex",
        alignItems: "center",
        gap: 12,
        padding: "10px 20px",
        borderRadius: 999,
        backgroundColor: "rgba(15, 23, 42, 0.78)",
        border: `1px solid ${color}44`,
        fontFamily: FONT_SANS,
        opacity: interpolate(frame, [0, 0.5 * fps], [0, 1], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
        transform: `translateY(${interpolate(frame, [0, 0.5 * fps], [-12, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
          easing: Easing.bezier(0.16, 1, 0.3, 1),
        })}px)`,
      }}
    >
      <span
        style={{
          width: 10,
          height: 10,
          borderRadius: "50%",
          backgroundColor: color,
          boxShadow: `0 0 12px ${color}`,
        }}
      />
      <span
        style={{
          fontFamily: FONT_MONO,
          fontSize: 20,
          fontWeight: 700,
          color,
          letterSpacing: "0.06em",
        }}
      >
        {step}
      </span>
      <span style={{ fontSize: 22, fontWeight: 600, color: COLORS.text }}>
        {label}
      </span>
    </div>
  );
};

export const SubtitleBar: React.FC<{
  lines: Array<{ startSec: number; endSec: number; text: string; accent?: string }>;
}> = ({ lines }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const sec = frame / fps;
  const active = lines.find((l) => sec >= l.startSec && sec < l.endSec);
  if (!active) return null;

  const localF = (sec - active.startSec) * fps;
  const remainF = (active.endSec - sec) * fps;
  const opacity = Math.min(
    interpolate(localF, [0, 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }),
    interpolate(remainF, [0, 8], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })
  );

  return (
    <div
      style={{
        position: "absolute",
        left: 96,
        right: 96,
        bottom: 46,
        display: "flex",
        justifyContent: "center",
        pointerEvents: "none",
        opacity,
      }}
    >
      <div
        style={{
          padding: "16px 34px",
          borderRadius: 16,
          backgroundColor: "rgba(6, 10, 20, 0.86)",
          border: `1px solid ${active.accent || "rgba(148, 163, 184, 0.25)"}`,
          boxShadow: "0 14px 40px rgba(0, 0, 0, 0.55)",
          fontFamily: FONT_SANS,
          fontSize: 32,
          fontWeight: 600,
          color: "#F8FAFC",
          letterSpacing: "0.01em",
          textAlign: "center",
          lineHeight: 1.4,
        }}
      >
        {active.text}
      </div>
    </div>
  );
};
