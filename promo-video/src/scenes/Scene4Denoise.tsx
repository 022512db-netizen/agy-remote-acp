import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS, SubtitleBar } from "../theme";

const NOISY_LINES = [
  { tag: "内部路径泄露", text: "File ../.gemini/antigravity-cli/brain/a4f8c1d0-9e32/task.md" },
  { tag: "内部路径泄露", text: "File ../.gemini/antigravity-cli/brain/a4f8c1d0-9e32/plan.md" },
  { tag: "只读噪音", text: "MCP Tool workpc_list_dir call_6431379660623639624" },
  { tag: "只读噪音", text: "MCP Tool workpc_read_file call_6431379660623640429" },
  { tag: "只读噪音", text: "MCP Tool workpc_read_file call_6431379660623641234" },
  { tag: "只读噪音", text: "MCP Tool workpc_grep call_1314423582568071611" },
  { tag: "只读噪音", text: "MCP Tool workpc_read_file call_11191575240328736747" },
];

export const Scene4Denoise: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const easeOut = Easing.bezier(0.16, 1, 0.3, 1);

  // Laser wipe sweeps smoothly across the window, centered right at local 5.2s (global 38.2s audio chime!)
  const wipePct = interpolate(frame, [4.85 * fps, 5.75 * fps], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.42, 0, 0.2, 1),
  });
  const laserVisible = frame >= 4.8 * fps && frame <= 5.85 * fps;
  const isCleanPhase = frame >= 5.2 * fps;

  // Before phase animated thought char counter
  const rawChars = Math.floor(
    interpolate(frame, [0.5 * fps, 4.4 * fps], [840, 11217], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    })
  );

  // After phase cards staggered reveal
  const metricsProgress = interpolate(frame, [6.1 * fps, 6.8 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });

  return (
    <AbsoluteFill>
      <AmbientBackdrop mood="clean" />
      <ChapterBadge
        step="04"
        label={isCleanPhase ? "极致降噪 · 把清爽还给开发者" : "真实痛点 · 原生协议刷屏"}
        color={isCleanPhase ? COLORS.emerald : COLORS.amber}
      />

      {/* Main Headline */}
      <div
        style={{
          position: "absolute",
          top: 126,
          left: 88,
          right: 88,
          fontFamily: FONT_SANS,
          fontSize: 60,
          fontWeight: 800,
          color: COLORS.text,
          letterSpacing: "-0.02em",
          opacity: interpolate(frame, [0, 0.55 * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          transform: `translateY(${interpolate(frame, [0, 0.55 * fps], [20, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: easeOut,
          })}px)`,
        }}
      >
        {isCleanPhase ? (
          <>
            一键协议降噪，<span style={{ color: COLORS.emerald }}>一眼看清 AI 真正改了什么</span>
          </>
        ) : (
          <>
            原生协议直接透传，<span style={{ color: COLORS.amber }}>满屏废话淹没重点</span>
          </>
        )}
      </div>

      {/* Main Comparison Window Container */}
      <div
        style={{
          position: "absolute",
          top: 232,
          left: 88,
          right: 88,
          height: 516,
          borderRadius: 24,
          overflow: "hidden",
          boxShadow: isCleanPhase
            ? "0 26px 76px rgba(16, 185, 129, 0.18)"
            : "0 26px 70px rgba(0, 0, 0, 0.55)",
          border: `1.5px solid ${isCleanPhase ? "rgba(52, 211, 153, 0.48)" : "rgba(251, 191, 36, 0.38)"}`,
        }}
      >
        {/* LAYER 1: BEFORE (Noisy Raw ACP Stream — clipped away as laser wipes right) */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: "#0D111C",
            clipPath: `inset(0 0 0 ${wipePct}%)`,
            opacity: wipePct >= 99.9 ? 0 : 1,
            display: "flex",
            flexDirection: "column",
          }}
        >
          {/* Mock Client Titlebar (Before) */}
          <div
            style={{
              height: 58,
              padding: "0 26px",
              backgroundColor: "rgba(30, 41, 59, 0.78)",
              borderBottom: `1px solid ${COLORS.border}`,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <span style={{ fontFamily: FONT_SANS, fontSize: 21, fontWeight: 700, color: COLORS.text }}>
                ACP 客户端对话 · my-web-app
              </span>
              <span
                style={{
                  padding: "4px 12px",
                  borderRadius: 999,
                  backgroundColor: COLORS.redSoft,
                  color: COLORS.red,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                优化前 · 未开启降噪
              </span>
            </div>
            <span style={{ fontFamily: FONT_MONO, fontSize: 18, color: COLORS.amber }}>
              已输出思考草稿：{rawChars.toLocaleString()} 字 · 工具调用 14 条
            </span>
          </div>

          {/* Before Content Body */}
          <div style={{ flex: 1, minHeight: 0, padding: "18px 26px", display: "flex", gap: 26, alignItems: "stretch" }}>
            {/* Left: Wall of noisy tool calls */}
            <div style={{ flex: 1.35, display: "flex", flexDirection: "column", justifyContent: "space-between", gap: 8 }}>
              <div
                style={{
                  padding: "10px 15px",
                  borderRadius: 12,
                  backgroundColor: "rgba(245, 158, 11, 0.10)",
                  border: "1px solid rgba(251, 191, 36, 0.32)",
                  fontFamily: FONT_MONO,
                  fontSize: 16.5,
                  color: "#FDE68A",
                }}
              >
                💭 Thinking ({rawChars.toLocaleString()} chars): Checking workspace layout, reading package.json, checking tsconfig, verifying store state...
              </div>
              {NOISY_LINES.map((item, idx) => {
                const lineAppear = interpolate(
                  frame,
                  [(0.5 + idx * 0.4) * fps, (0.85 + idx * 0.4) * fps],
                  [0, 1],
                  { extrapolateLeft: "clamp", extrapolateRight: "clamp" }
                );
                return (
                  <div
                    key={idx}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "7px 14px",
                      borderRadius: 8,
                      backgroundColor: "rgba(30, 41, 59, 0.62)",
                      border: "1px solid rgba(148, 163, 184, 0.16)",
                      fontFamily: FONT_MONO,
                      fontSize: 16.5,
                      color: "#CBD5E1",
                      opacity: lineAppear,
                    }}
                  >
                    <span>{item.text}</span>
                    <span
                      style={{
                        fontFamily: FONT_SANS,
                        fontSize: 14,
                        fontWeight: 700,
                        color: idx < 2 ? COLORS.red : COLORS.amber,
                        padding: "2px 8px",
                        borderRadius: 6,
                        backgroundColor: idx < 2 ? COLORS.redSoft : COLORS.amberSoft,
                      }}
                    >
                      {item.tag}
                    </span>
                  </div>
                );
              })}
            </div>

            {/* Right: Pain Callout Card */}
            <div
              style={{
                flex: 0.65,
                borderRadius: 18,
                backgroundColor: "rgba(239, 68, 68, 0.08)",
                border: "1px solid rgba(248, 113, 113, 0.30)",
                padding: "26px 24px",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 18,
              }}
            >
              <div style={{ fontFamily: FONT_SANS, fontSize: 25, fontWeight: 800, color: COLORS.red }}>
                对话界面被废话淹没
              </div>
              <div style={{ fontFamily: FONT_SANS, fontSize: 20, color: COLORS.textSecondary, lineHeight: 1.6 }}>
                • 远端内部缓存目录直接暴露<br />
                • 几十条英文只读工具 ID 刷屏<br />
                • 上万字草稿把结论挤出屏幕
              </div>
            </div>
          </div>
        </div>

        {/* LAYER 2: AFTER (Clean Compact Denoised ACP Stream — 100% opaque, revealed by laser wipe) */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: "#09111E",
            clipPath: `inset(0 ${Math.max(0, 100 - wipePct)}% 0 0)`,
            display: "flex",
            flexDirection: "column",
          }}
        >
          {/* Mock Client Titlebar (After) */}
          <div
            style={{
              height: 58,
              padding: "0 26px",
              background: "linear-gradient(90deg, rgba(16, 185, 129, 0.16), rgba(30, 41, 59, 0.85))",
              borderBottom: "1px solid rgba(52, 211, 153, 0.35)",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <span style={{ fontFamily: FONT_SANS, fontSize: 21, fontWeight: 700, color: COLORS.text }}>
                ACP 客户端对话 · my-web-app
              </span>
              <span
                style={{
                  padding: "4px 12px",
                  borderRadius: 999,
                  backgroundColor: COLORS.emeraldSoft,
                  color: COLORS.emerald,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                优化后 · compact 协议降噪
              </span>
            </div>
            <span style={{ fontFamily: FONT_MONO, fontSize: 17, color: COLORS.emerald }}>
              AGY_ACP_TOOL_MODE=compact · THOUGHT_MAX=220
            </span>
          </div>

          {/* After Content Body */}
          <div style={{ flex: 1, padding: "26px 34px", display: "flex", gap: 30, alignItems: "stretch" }}>
            {/* Clean Chat Thread */}
            <div style={{ flex: 1.38, display: "flex", flexDirection: "column", gap: 18, justifyContent: "center" }}>
              {/* Thought Summary Pill */}
              <div
                style={{
                  padding: "16px 20px",
                  borderRadius: 14,
                  backgroundColor: "rgba(56, 189, 248, 0.09)",
                  border: "1px solid rgba(56, 189, 248, 0.30)",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
                  <span style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 700, color: COLORS.sky }}>
                    💭 模型思考要点（每段精炼 ≤ 220 字）
                  </span>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.textMuted }}>后台推理不受影响</span>
                </div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 19, color: COLORS.textSecondary, lineHeight: 1.5 }}>
                  已排查完表单状态逻辑，确认表头两项漏判了草稿锁定条件，准备直接修改目标组件并跑一遍 diff 核实……
                </div>
              </div>

              {/* Clean High-Signal Action Cards */}
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div
                  style={{
                    padding: "14px 20px",
                    borderRadius: 12,
                    backgroundColor: "rgba(16, 185, 129, 0.11)",
                    border: "1px solid rgba(52, 211, 153, 0.42)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                    <span
                      style={{
                        width: 26,
                        textAlign: "center",
                        fontSize: 22,
                        fontWeight: 800,
                        color: COLORS.emerald,
                      }}
                    >
                      ✎
                    </span>
                    <span style={{ fontFamily: FONT_SANS, fontSize: 22, fontWeight: 700, color: COLORS.text }}>
                      修改 <span style={{ fontFamily: FONT_MONO, color: "#A7F3D0" }}>src/components/HeaderForm.vue</span>
                    </span>
                  </div>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.emerald, fontWeight: 700 }}>
                    ✓ 已完成 · 0.4s
                  </span>
                </div>

                <div
                  style={{
                    padding: "14px 20px",
                    borderRadius: 12,
                    backgroundColor: "rgba(16, 185, 129, 0.11)",
                    border: "1px solid rgba(52, 211, 153, 0.42)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                    <span
                      style={{
                        width: 26,
                        textAlign: "center",
                        fontSize: 22,
                        fontWeight: 800,
                        color: COLORS.sky,
                      }}
                    >
                      ⌘
                    </span>
                    <span style={{ fontFamily: FONT_SANS, fontSize: 22, fontWeight: 700, color: COLORS.text }}>
                      执行 <span style={{ fontFamily: FONT_MONO, color: "#A7F3D0" }}>git diff --stat</span>
                    </span>
                  </div>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.emerald, fontWeight: 700 }}>
                    ✓ 已完成 · 0.3s
                  </span>
                </div>
              </div>

              {/* Clean Final Answer */}
              <div
                style={{
                  padding: "18px 22px",
                  borderRadius: 14,
                  backgroundColor: "rgba(30, 41, 59, 0.72)",
                  border: `1px solid ${COLORS.borderStrong}`,
                  fontFamily: FONT_SANS,
                  fontSize: 21,
                  color: COLORS.text,
                  lineHeight: 1.55,
                }}
              >
                已完成修复：仅在表头组件补齐锁定校验，未改动其他无关文件，变更核对无误。
              </div>
            </div>

            {/* Right: Clean Summary Callout */}
            <div
              style={{
                flex: 0.62,
                borderRadius: 18,
                background: "linear-gradient(155deg, rgba(16, 185, 129, 0.14), rgba(56, 189, 248, 0.08))",
                border: "1px solid rgba(52, 211, 153, 0.40)",
                padding: "26px 24px",
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 16,
              }}
            >
              <div style={{ fontFamily: FONT_SANS, fontSize: 25, fontWeight: 800, color: COLORS.emerald }}>
                成对静默 · 精准提纯
              </div>
              <div style={{ fontFamily: FONT_SANS, fontSize: 19, color: COLORS.text, lineHeight: 1.65 }}>
                ✓ 远端内部文件全静默<br />
                ✓ 只读探索按 ID 成对过滤<br />
                ✓ 写改与命令转清爽中文<br />
                ✓ 后台监控页仍完整留痕
              </div>
            </div>
          </div>
        </div>

        {/* Glowing Laser Beam during Wipe */}
        {laserVisible && (
          <div
            style={{
              position: "absolute",
              top: 0,
              bottom: 0,
              left: `${wipePct}%`,
              width: 8,
              transform: "translateX(-50%)",
              background: "linear-gradient(180deg, #38BDF8, #34D399, #A7F3D0, #38BDF8)",
              boxShadow: "0 0 28px 10px rgba(52, 211, 153, 0.75), 0 0 60px 24px rgba(56, 189, 248, 0.45)",
              zIndex: 10,
            }}
          />
        )}
      </div>

      {/* Bottom Impact Metrics Strip (appears after wipe) */}
      <div
        style={{
          position: "absolute",
          top: 774,
          left: 88,
          right: 88,
          display: "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap: 24,
          opacity: metricsProgress,
          transform: `translateY(${(1 - metricsProgress) * 18}px)`,
        }}
      >
        {[
          { label: "思考草稿压缩", value: "11,217 字 → 220 字要点", color: COLORS.sky },
          { label: "只读探索噪音", value: "14 条刷屏 → 0 条干扰", color: COLORS.emerald },
          { label: "全链路可追溯", value: "客户端清爽 + 监控页完整留痕", color: COLORS.indigo },
        ].map((m, idx) => (
          <div
            key={idx}
            style={{
              padding: "16px 22px",
              borderRadius: 14,
              backgroundColor: "rgba(15, 23, 42, 0.90)",
              border: `1px solid ${m.color}44`,
              display: "flex",
              flexDirection: "column",
              gap: 4,
            }}
          >
            <span style={{ fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textMuted }}>{m.label}</span>
            <span style={{ fontFamily: FONT_SANS, fontSize: 22, fontWeight: 800, color: m.color }}>
              {m.value}
            </span>
          </div>
        ))}
      </div>

      <SubtitleBar
        lines={[
          {
            startSec: 0.3,
            endSec: 5.15,
            text: "直接透传协议时，上万字思考草稿、远端缓存路径和几十条只读 ID 瞬间淹没对话框。",
            accent: "rgba(251,191,36,0.5)",
          },
          {
            startSec: 5.15,
            endSec: 11.2,
            text: "开启协议降噪：按段精炼要点、成对静默只读探索，只把「改了什么」清爽呈现给你。",
            accent: "rgba(52,211,153,0.55)",
          },
        ]}
      />
    </AbsoluteFill>
  );
};
