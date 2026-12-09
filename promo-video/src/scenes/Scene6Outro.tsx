import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS } from "../theme";

const CORE_FILES = [
  "server.py",
  "work_acp.py",
  "work_bridge.py",
  "dashboard.html",
  "install-workpc.ps1",
];

export const Scene6Outro: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const easeOut = Easing.bezier(0.16, 1, 0.3, 1);

  const heroIn = interpolate(frame, [0.2 * fps, 1.0 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const cardIn = interpolate(frame, [1.5 * fps, 2.3 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const closingIn = interpolate(frame, [2.8 * fps, 3.6 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });

  // Gentle end fade-out over the last 0.7s matching the Cmaj9 musical outro
  const endFade = interpolate(frame, [6.2 * fps, 7.0 * fps], [1, 0.86], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill style={{ opacity: endFade }}>
      <AmbientBackdrop mood="outro" />
      <ChapterBadge step="06" label="现已开源 · 欢迎自托管与共建" color={COLORS.emerald} />

      <div
        style={{
          position: "absolute",
          inset: 0,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          padding: "0 110px",
          textAlign: "center",
        }}
      >
        {/* Project Title with Aurora Gradient */}
        <div
          style={{
            opacity: heroIn,
            transform: `translateY(${(1 - heroIn) * 32}px) scale(${0.96 + heroIn * 0.04})`,
          }}
        >
          <div
            style={{
              fontFamily: FONT_MONO,
              fontSize: 92,
              fontWeight: 900,
              letterSpacing: "-0.03em",
              background: "linear-gradient(90deg, #F8FAFC 0%, #7DD3FC 48%, #34D399 100%)",
              WebkitBackgroundClip: "text",
              WebkitTextFillColor: "transparent",
              lineHeight: 1.12,
            }}
          >
            agy-remote-acp
          </div>
          <div
            style={{
              marginTop: 18,
              fontFamily: FONT_SANS,
              fontSize: 34,
              fontWeight: 600,
              color: COLORS.textSecondary,
            }}
          >
            在受限内网工作机上，合规、清爽地用上官方 Antigravity ACP
          </div>
        </div>

        {/* 5 Minimal Core Files */}
        <div
          style={{
            marginTop: 42,
            display: "flex",
            gap: 16,
            flexWrap: "wrap",
            justifyContent: "center",
          }}
        >
          {CORE_FILES.map((file, idx) => {
            const fp = interpolate(
              frame,
              [(0.9 + idx * 0.12) * fps, (1.4 + idx * 0.12) * fps],
              [0, 1],
              { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: easeOut }
            );
            return (
              <div
                key={file}
                style={{
                  padding: "11px 22px",
                  borderRadius: 12,
                  backgroundColor: "rgba(15, 23, 42, 0.88)",
                  border: "1px solid rgba(56, 189, 248, 0.34)",
                  fontFamily: FONT_MONO,
                  fontSize: 22,
                  fontWeight: 700,
                  color: "#BAE6FD",
                  opacity: fp,
                  transform: `translateY(${(1 - fp) * 18}px)`,
                }}
              >
                {file}
              </div>
            );
          })}
        </div>

        {/* GitHub Repository Card */}
        <div
          style={{
            marginTop: 48,
            padding: "28px 46px",
            borderRadius: 24,
            background: "linear-gradient(135deg, rgba(15, 23, 42, 0.94), rgba(16, 185, 129, 0.12))",
            border: "1.8px solid rgba(52, 211, 153, 0.52)",
            boxShadow: "0 24px 70px rgba(16, 185, 129, 0.22)",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 18,
            opacity: cardIn,
            transform: `translateY(${(1 - cardIn) * 28}px)`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 16 }}>
            <svg width={38} height={38} viewBox="0 0 24 24" fill="#F8FAFC">
              <path d="M12 0.5C5.37 0.5 0 5.87 0 12.5c0 5.3 3.44 9.8 8.21 11.39.6.11.82-.26.82-.58 0-.29-.01-1.05-.02-2.06-3.34.73-4.04-1.61-4.04-1.61-.55-1.39-1.33-1.76-1.33-1.76-1.09-.74.08-.73.08-.73 1.2.08 1.84 1.24 1.84 1.24 1.07 1.83 2.81 1.3 3.49 1 .11-.78.42-1.3.76-1.6-2.67-.3-5.47-1.33-5.47-5.93 0-1.31.47-2.38 1.24-3.22-.12-.3-.54-1.52.12-3.18 0 0 1.01-.32 3.3 1.23a11.5 11.5 0 0 1 6.01 0c2.29-1.55 3.3-1.23 3.3-1.23.66 1.66.24 2.88.12 3.18.77.84 1.24 1.91 1.24 3.22 0 4.61-2.81 5.62-5.48 5.92.43.37.81 1.1.81 2.22 0 1.61-.01 2.9-.01 3.29 0 .32.22.7.83.58C20.57 22.3 24 17.8 24 12.5 24 5.87 18.63 0.5 12 0.5Z" />
            </svg>
            <span style={{ fontFamily: FONT_MONO, fontSize: 32, fontWeight: 800, color: COLORS.text }}>
              github.com/022512db-netizen/agy-remote-acp
            </span>
          </div>

          <div style={{ display: "flex", gap: 14 }}>
            {[
              { text: "MIT License", color: COLORS.emerald, bg: COLORS.emeraldSoft },
              { text: "0 pip 依赖", color: COLORS.sky, bg: COLORS.skySoft },
              { text: "CI Passing ✓", color: COLORS.emerald, bg: COLORS.emeraldSoft },
              { text: "含单元测试 & 脱敏守卫", color: COLORS.indigo, bg: "rgba(129, 140, 248, 0.16)" },
            ].map((badge, idx) => (
              <span
                key={idx}
                style={{
                  padding: "7px 16px",
                  borderRadius: 999,
                  backgroundColor: badge.bg,
                  color: badge.color,
                  fontFamily: FONT_SANS,
                  fontSize: 18,
                  fontWeight: 700,
                }}
              >
                {badge.text}
              </span>
            ))}
          </div>
        </div>

        {/* Warm Closing Line */}
        <div
          style={{
            marginTop: 44,
            fontFamily: FONT_SANS,
            fontSize: 30,
            fontWeight: 600,
            color: "#E2E8F0",
            letterSpacing: "0.02em",
            opacity: closingIn,
            transform: `translateY(${(1 - closingIn) * 16}px)`,
          }}
        >
          愿每一台受限内网工位上的电脑，都能安心用上最好的官方 Agent。
        </div>
      </div>
    </AbsoluteFill>
  );
};
