import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS, SubtitleBar } from "../theme";

export const Scene2Hope: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const highlight1 = interpolate(frame, [2.2 * fps, 3.4 * fps], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.22, 1, 0.36, 1),
  });
  const highlight2 = interpolate(frame, [6.2 * fps, 7.4 * fps], [0, 100], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: Easing.bezier(0.22, 1, 0.36, 1),
  });

  return (
    <AbsoluteFill>
      <AmbientBackdrop mood="hope" />
      <ChapterBadge step="02" label="条款破晓 · 希望来了" color={COLORS.emerald} />

      {/* Top headline */}
      <div
        style={{
          position: "absolute",
          top: 130,
          left: 88,
          right: 88,
          fontFamily: FONT_SANS,
          fontSize: 64,
          fontWeight: 800,
          color: COLORS.text,
          letterSpacing: "-0.02em",
          opacity: interpolate(frame, [0, 0.6 * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          transform: `translateY(${interpolate(frame, [0, 0.6 * fps], [24, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.bezier(0.16, 1, 0.3, 1),
          })}px)`,
        }}
      >
        2026 年 12 月，Google 修订条款：
        <span style={{ color: COLORS.emerald }}>官方打开了正门</span>
      </div>

      {/* Left Card: Official Terms of Service Section 6 Revision */}
      <div
        style={{
          position: "absolute",
          top: 258,
          left: 88,
          width: 856,
          height: 550,
          borderRadius: 22,
          backgroundColor: "rgba(12, 20, 36, 0.92)",
          border: "1px solid rgba(56, 189, 248, 0.42)",
          boxShadow: "0 24px 70px rgba(56, 189, 248, 0.16)",
          padding: "32px 34px",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          opacity: interpolate(frame, [0.5 * fps, 1.2 * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          transform: `translateY(${interpolate(frame, [0.5 * fps, 1.2 * fps], [36, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.bezier(0.16, 1, 0.3, 1),
          })}px)`,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 20 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <div
                style={{
                  width: 42,
                  height: 42,
                  borderRadius: 12,
                  background: "linear-gradient(135deg, #38BDF8, #34D399)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontFamily: FONT_MONO,
                  fontSize: 22,
                  fontWeight: 800,
                  color: "#06101C",
                }}
              >
                A
              </div>
              <div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 24, fontWeight: 700, color: COLORS.text }}>
                  Antigravity Terms of Service · Section 6
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 17, color: COLORS.sky }}>
                  2026-12-01 · Official Policy Clarification
                </div>
              </div>
            </div>
            <span
              style={{
                padding: "6px 14px",
                borderRadius: 999,
                backgroundColor: COLORS.emeraldSoft,
                color: COLORS.emerald,
                fontFamily: FONT_SANS,
                fontSize: 18,
                fontWeight: 700,
              }}
            >
              官方明确放行
            </span>
          </div>

          <div
            style={{
              fontFamily: FONT_SANS,
              fontSize: 25,
              lineHeight: 1.65,
              color: COLORS.textSecondary,
              marginTop: 14,
            }}
          >
            <div style={{ marginBottom: 26 }}>
              <span
                style={{
                  position: "relative",
                  display: "inline",
                  color: COLORS.text,
                  fontWeight: 700,
                  backgroundImage: `linear-gradient(90deg, rgba(16,185,129,0.28) ${highlight1}%, transparent ${highlight1}%)`,
                  padding: "3px 6px",
                  borderRadius: 6,
                }}
              >
                允许通过官方支持接口运行未修改的 agy 原生程序
              </span>
              ，包括：
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 22, paddingLeft: 6 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ color: COLORS.emerald, fontWeight: 800 }}>✓</span>
                <span style={{ color: COLORS.text }}>
                  无头命令行模式（<span style={{ fontFamily: FONT_MONO, color: COLORS.sky }}>agy -p</span>）与子代理调用
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ color: COLORS.emerald, fontWeight: 800 }}>✓</span>
                <span style={{ color: COLORS.text }}>
                  官方原生 ACP 协议（<span style={{ fontFamily: FONT_MONO, color: COLORS.emerald }}>agy acp</span>）接入第三方客户端
                </span>
              </div>
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <span style={{ color: COLORS.emerald, fontWeight: 800 }}>✓</span>
                <span style={{ color: COLORS.text }}>
                  产品违规与 Google 主账号解绑，并开放申诉通道
                </span>
              </div>
            </div>
          </div>
        </div>

        <div
          style={{
            padding: "14px 18px",
            borderRadius: 12,
            backgroundColor: "rgba(239, 68, 68, 0.09)",
            border: "1px solid rgba(248, 113, 113, 0.25)",
            fontFamily: FONT_SANS,
            fontSize: 19,
            color: "#FCA5A5",
          }}
        >
          红线依然清晰：禁止抽 Token 做裸代理、禁止对外 MCP 套壳、禁止多号自动轮换池
        </div>
      </div>

      {/* Right Card: Real X Thread Citation (Rody Davis, Dec 8, 2026) */}
      <div
        style={{
          position: "absolute",
          top: 258,
          right: 88,
          width: 856,
          height: 550,
          borderRadius: 22,
          backgroundColor: "rgba(15, 21, 33, 0.94)",
          border: "1px solid rgba(52, 211, 153, 0.42)",
          boxShadow: "0 24px 70px rgba(16, 185, 129, 0.16)",
          padding: "30px 34px",
          display: "flex",
          flexDirection: "column",
          justifyContent: "space-between",
          opacity: interpolate(frame, [4.2 * fps, 5.0 * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          transform: `translateX(${interpolate(frame, [4.2 * fps, 5.0 * fps], [40, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.bezier(0.16, 1, 0.3, 1),
          })}px)`,
        }}
      >
        <div>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 18 }}>
            <span style={{ fontFamily: FONT_MONO, fontSize: 18, color: COLORS.textMuted }}>
              X (Twitter) · 真实官方答疑引用 · 2026-12-08
            </span>
            <span style={{ fontFamily: FONT_MONO, fontSize: 22, fontWeight: 800, color: COLORS.text }}>𝕏</span>
          </div>

          {/* Question post */}
          <div
            style={{
              padding: "18px 22px",
              borderRadius: 14,
              backgroundColor: "rgba(30, 41, 59, 0.55)",
              border: `1px solid ${COLORS.border}`,
              marginBottom: 18,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 8 }}>
              <div
                style={{
                  width: 34,
                  height: 34,
                  borderRadius: "50%",
                  backgroundColor: "#334155",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                  color: COLORS.text,
                }}
              >
                D
              </div>
              <span style={{ fontFamily: FONT_SANS, fontSize: 21, fontWeight: 700, color: COLORS.text }}>
                Dawson Engler
              </span>
              <span style={{ fontFamily: FONT_MONO, fontSize: 17, color: COLORS.textMuted }}>· 社区提问</span>
            </div>
            <div style={{ fontFamily: FONT_SANS, fontSize: 22, color: COLORS.textSecondary, lineHeight: 1.5 }}>
              “我一定是理解错了——在 agy 会话里给 Claude / Codex 发消息违反服务条款？”
            </div>
          </div>

          {/* Official reply by Rody Davis */}
          <div
            style={{
              padding: "22px 24px",
              borderRadius: 16,
              background: "linear-gradient(135deg, rgba(16, 185, 129, 0.12), rgba(56, 189, 248, 0.08))",
              border: "1px solid rgba(52, 211, 153, 0.45)",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 12 }}>
              <div
                style={{
                  width: 40,
                  height: 40,
                  borderRadius: "50%",
                  background: "linear-gradient(135deg, #38BDF8, #10B981)",
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                  fontFamily: FONT_SANS,
                  fontSize: 19,
                  fontWeight: 800,
                  color: "#06101C",
                }}
              >
                R
              </div>
              <div>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <span style={{ fontFamily: FONT_SANS, fontSize: 23, fontWeight: 800, color: COLORS.text }}>
                    Rody Davis
                  </span>
                  <span
                    style={{
                      padding: "2px 8px",
                      borderRadius: 6,
                      backgroundColor: COLORS.skySoft,
                      color: COLORS.sky,
                      fontFamily: FONT_MONO,
                      fontSize: 15,
                      fontWeight: 700,
                    }}
                  >
                    ✓ Google Antigravity Team
                  </span>
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.textMuted }}>
                  @rodydavis · Senior Developer Advocate
                </div>
              </div>
            </div>

            <div style={{ fontFamily: FONT_SANS, fontSize: 27, fontWeight: 700, color: COLORS.text, lineHeight: 1.55 }}>
              “只要
              <span
                style={{
                  backgroundImage: `linear-gradient(90deg, rgba(52,211,153,0.35) ${highlight2}%, transparent ${highlight2}%)`,
                  padding: "2px 8px",
                  borderRadius: 6,
                  color: "#A7F3D0",
                }}
              >
                直接调用 AGY CLI
              </span>
              ，而不是通过代理或 MCP 服务器调用，就受支持。”
            </div>
          </div>
        </div>

        {/* Takeaway punchline */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            paddingTop: 14,
            borderTop: `1px solid ${COLORS.border}`,
            opacity: interpolate(frame, [8.2 * fps, 9.0 * fps], [0, 1], {
              extrapolateLeft: "clamp",
              extrapolateRight: "clamp",
            }),
          }}
        >
          <span style={{ fontFamily: FONT_SANS, fontSize: 26, fontWeight: 800, color: COLORS.emerald }}>
            → 砍掉对外 /mcp，彻底转向官方原生 agy acp！
          </span>
        </div>
      </div>

      <SubtitleBar
        lines={[
          { startSec: 0.3, endSec: 5.2, text: "直到 2026 年 12 月，Google 更新条款第 6 条：未修改官方 agy acp 与无头模式正式放行。", accent: "rgba(56,189,248,0.5)" },
          { startSec: 5.3, endSec: 11.8, text: "官方开发者关系负责人 Rody Davis 再次确认：不走代理、不套 MCP 壳，直接调官方 CLI 就受支持。", accent: "rgba(52,211,153,0.55)" },
        ]}
      />
    </AbsoluteFill>
  );
};
