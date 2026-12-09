import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS, SubtitleBar } from "../theme";

export const Scene1Pain: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const typedCmd = "agy -p \"帮我排查这个构建报错\"";
  const charCount = Math.floor(
    interpolate(frame, [0.8 * fps, 2.5 * fps], [0, typedCmd.length], {
      extrapolateLeft: "clamp",
      extrapolateRight: "clamp",
    })
  );
  const showTimeout = frame >= 3.0 * fps;
  const showWarningCards = frame >= 5.2 * fps;

  return (
    <AbsoluteFill>
      <AmbientBackdrop mood="pain" />
      <ChapterBadge step="01" label="工作机的困局" color={COLORS.red} />

      {/* Main headline */}
      <div
        style={{
          position: "absolute",
          top: 132,
          left: 88,
          right: 88,
          fontFamily: FONT_SANS,
          fontSize: 66,
          fontWeight: 800,
          color: COLORS.text,
          letterSpacing: "-0.02em",
          lineHeight: 1.18,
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
        受限内网工位，想用官方 AI 写代码有多难？
      </div>

      {/* Left: Blocked Windows Work-PC Terminal */}
      <div
        style={{
          position: "absolute",
          top: 268,
          left: 88,
          width: 890,
          height: 540,
          borderRadius: 20,
          backgroundColor: "rgba(11, 15, 25, 0.92)",
          border: `1px solid ${showTimeout ? "rgba(248, 113, 113, 0.45)" : COLORS.borderStrong}`,
          boxShadow: showTimeout
            ? "0 24px 70px rgba(239, 68, 68, 0.16)"
            : "0 24px 60px rgba(0, 0, 0, 0.55)",
          overflow: "hidden",
          display: "flex",
          flexDirection: "column",
          opacity: interpolate(frame, [0.3 * fps, 0.9 * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
          }),
          transform: `translateX(${interpolate(frame, [0.3 * fps, 0.9 * fps], [-30, 0], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: Easing.bezier(0.16, 1, 0.3, 1),
          })}px)`,
        }}
      >
        {/* Terminal titlebar */}
        <div
          style={{
            padding: "16px 22px",
            backgroundColor: "rgba(30, 41, 59, 0.72)",
            borderBottom: `1px solid ${COLORS.border}`,
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
          }}
        >
          <div style={{ display: "flex", gap: 10 }}>
            <span style={{ width: 14, height: 14, borderRadius: "50%", backgroundColor: "#EF4444" }} />
            <span style={{ width: 14, height: 14, borderRadius: "50%", backgroundColor: "#F59E0B" }} />
            <span style={{ width: 14, height: 14, borderRadius: "50%", backgroundColor: "#22C55E" }} />
          </div>
          <span style={{ fontFamily: FONT_MONO, fontSize: 19, color: COLORS.textMuted }}>
            Windows Work-PC · 公司受限内网
          </span>
          <span
            style={{
              fontFamily: FONT_SANS,
              fontSize: 17,
              fontWeight: 600,
              padding: "4px 12px",
              borderRadius: 999,
              backgroundColor: COLORS.redSoft,
              color: COLORS.red,
            }}
          >
            禁止代理 / 无公网端口
          </span>
        </div>

        {/* Terminal body */}
        <div
          style={{
            padding: "28px 30px",
            fontFamily: FONT_MONO,
            fontSize: 23,
            lineHeight: 1.75,
            color: COLORS.text,
            flex: 1,
          }}
        >
          <div>
            <span style={{ color: COLORS.sky }}>PS E:\workspace\app&gt; </span>
            <span>{typedCmd.slice(0, charCount)}</span>
            {!showTimeout && (
              <span
                style={{
                  display: "inline-block",
                  width: 12,
                  height: 24,
                  backgroundColor: COLORS.sky,
                  marginLeft: 4,
                  verticalAlign: "middle",
                  opacity: Math.floor(frame / 10) % 2 === 0 ? 1 : 0,
                }}
              />
            )}
          </div>

          {showTimeout && (
            <div
              style={{
                marginTop: 26,
                opacity: interpolate(frame, [3.0 * fps, 3.4 * fps], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                }),
              }}
            >
              <div style={{ color: COLORS.red, fontWeight: 700 }}>
                ✖ dial tcp: connectex: ERR_CONNECTION_TIMED_OUT
              </div>
              <div style={{ color: COLORS.textMuted, fontSize: 20, marginTop: 8 }}>
                无法直连 Google 服务 · 企业防火墙拦截非常规端口
              </div>

              <div
                style={{
                  marginTop: 34,
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 16,
                  fontFamily: FONT_SANS,
                }}
              >
                {[
                  ["不能装代理软件", "公司安全审计 + 内网管控"],
                  ["不能开放本地端口", "无内网穿透，代码离不开本机"],
                  ["直接发包走中转？", "提取 Token 踩中官方红线"],
                  ["套壳对外 MCP？", "随时触发 403 权限封禁"],
                ].map(([title, sub], idx) => (
                  <div
                    key={idx}
                    style={{
                      padding: "16px 18px",
                      borderRadius: 12,
                      backgroundColor: "rgba(239, 68, 68, 0.08)",
                      border: "1px solid rgba(248, 113, 113, 0.25)",
                    }}
                  >
                    <div style={{ fontSize: 22, fontWeight: 700, color: COLORS.red }}>
                      ✕ {title}
                    </div>
                    <div style={{ fontSize: 18, color: COLORS.textSecondary, marginTop: 4 }}>
                      {sub}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      </div>

      {/* Right: Real Community Anxiety & ToS Ban Warning Cards */}
      <div
        style={{
          position: "absolute",
          top: 268,
          right: 88,
          width: 810,
          height: 540,
          display: "flex",
          flexDirection: "column",
          gap: 24,
        }}
      >
        {/* Card 1: Community Post Citation */}
        <div
          style={{
            padding: "28px 30px",
            borderRadius: 20,
            backgroundColor: COLORS.surfaceStrong,
            border: "1px solid rgba(248, 113, 113, 0.35)",
            boxShadow: "0 20px 50px rgba(0, 0, 0, 0.48)",
            opacity: showWarningCards
              ? interpolate(frame, [5.2 * fps, 5.9 * fps], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                })
              : 0,
            transform: `translateX(${
              showWarningCards
                ? interpolate(frame, [5.2 * fps, 5.9 * fps], [40, 0], {
                    extrapolateLeft: "clamp",
                    extrapolateRight: "clamp",
                    easing: Easing.bezier(0.16, 1, 0.3, 1),
                  })
                : 40
            }px)`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 14 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
              <span
                style={{
                  padding: "4px 12px",
                  borderRadius: 8,
                  backgroundColor: COLORS.amberSoft,
                  color: COLORS.amber,
                  fontFamily: FONT_MONO,
                  fontSize: 18,
                  fontWeight: 700,
                }}
              >
                社区热议 · 2026.10 – 11
              </span>
              <span style={{ fontFamily: FONT_SANS, fontSize: 19, color: COLORS.textMuted }}>
                GitHub / Reddit / X
              </span>
            </div>
            <span style={{ fontFamily: FONT_MONO, fontSize: 18, color: COLORS.red }}>#AntigravityBan</span>
          </div>
          <div
            style={{
              fontFamily: FONT_SANS,
              fontSize: 26,
              fontWeight: 600,
              color: COLORS.text,
              lineHeight: 1.5,
            }}
          >
            “把 Antigravity 抽 Token 走第三方代理、套壳 MCP 或拼账号池，大面积触发 403 封号……”
          </div>
          <div
            style={{
              marginTop: 14,
              fontFamily: FONT_MONO,
              fontSize: 16.5,
              whiteSpace: "nowrap",
              color: COLORS.textMuted,
            }}
          >
            Status: 403 Forbidden · Unauthorized OAuth proxy / quota pooling detected
          </div>
        </div>

        {/* Card 2: The Dilemma Summary */}
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            justifyContent: "center",
            padding: "28px 30px",
            borderRadius: 20,
            background: "linear-gradient(135deg, rgba(30, 41, 59, 0.90), rgba(15, 23, 42, 0.94))",
            border: `1px solid ${COLORS.borderStrong}`,
            boxShadow: "0 20px 50px rgba(0, 0, 0, 0.45)",
            opacity: frame >= 6.8 * fps
              ? interpolate(frame, [6.8 * fps, 7.5 * fps], [0, 1], {
                  extrapolateLeft: "clamp",
                  extrapolateRight: "clamp",
                })
              : 0,
            transform: `translateX(${
              frame >= 6.8 * fps
                ? interpolate(frame, [6.8 * fps, 7.5 * fps], [40, 0], {
                    extrapolateLeft: "clamp",
                    extrapolateRight: "clamp",
                    easing: Easing.bezier(0.16, 1, 0.3, 1),
                  })
                : 40
            }px)`,
          }}
        >
          <div style={{ fontFamily: FONT_SANS, fontSize: 22, color: COLORS.amber, fontWeight: 700, marginBottom: 10 }}>
            两难死循环
          </div>
          <div style={{ fontFamily: FONT_SANS, fontSize: 30, fontWeight: 700, color: COLORS.text, lineHeight: 1.45 }}>
            正路连不上，<br />
            野路不敢走。
          </div>
          <div style={{ fontFamily: FONT_SANS, fontSize: 21, color: COLORS.textSecondary, marginTop: 12 }}>
            难道在受限内网工作机上，就真的和官方 Agent 无缘了吗？
          </div>
        </div>
      </div>

      <SubtitleBar
        lines={[
          { startSec: 0.4, endSec: 5.0, text: "公司工位上的 Windows 电脑：连不上海外网络，也不能装代理、开端口。", accent: "rgba(248,113,113,0.45)" },
          { startSec: 5.1, endSec: 11.4, text: "而第三方中转、抽凭证、MCP 套壳又频频封号——正路连不上，野路不敢走。", accent: "rgba(251,191,36,0.45)" },
        ]}
      />
    </AbsoluteFill>
  );
};
