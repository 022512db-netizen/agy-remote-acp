import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS, SubtitleBar } from "../theme";

const QuotaRow: React.FC<{
  label: string;
  pct: number;
  resetText: string;
  progress: number;
}> = ({ label, pct, resetText, progress }) => {
  const animatedPct = Math.round(pct * progress);
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 14, marginTop: 10 }}>
      <span style={{ width: 66, fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textSecondary }}>{label}</span>
      <div
        style={{
          flex: 1,
          height: 11,
          borderRadius: 999,
          backgroundColor: "rgba(148, 163, 184, 0.16)",
          overflow: "hidden",
        }}
      >
        <div
          style={{
            width: `${animatedPct}%`,
            height: "100%",
            borderRadius: 999,
            background: "linear-gradient(90deg, #10B981, #34D399)",
            boxShadow: "0 0 12px rgba(52, 211, 153, 0.45)",
          }}
        />
      </div>
      <span style={{ width: 54, textAlign: "right", fontFamily: FONT_MONO, fontSize: 18, fontWeight: 700, color: COLORS.text }}>
        {animatedPct}%
      </span>
      <span style={{ width: 104, textAlign: "right", fontFamily: FONT_SANS, fontSize: 15, color: COLORS.textMuted }}>
        {resetText}
      </span>
    </div>
  );
};

export const Scene5Dashboard: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();
  const easeOut = Easing.bezier(0.16, 1, 0.3, 1);

  const boardIn = interpolate(frame, [0.3 * fps, 1.0 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const barProgress = interpolate(frame, [1.0 * fps, 2.5 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });

  const shields = [
    {
      delay: 3.4,
      title: "官方 /usage · 零 Token",
      desc: "直接查询本地原生进程真实额度，绝不额外消耗模型配额",
      color: COLORS.emerald,
    },
    {
      delay: 4.3,
      title: "单活手动总闸 (Fail-Closed)",
      desc: "撞限额只返真实错误，绝不私自自动切号或拼账号池",
      color: COLORS.sky,
    },
    {
      delay: 5.2,
      title: "单节点开箱 · 双节点可选",
      desc: "默认轻量单卡即用；开启隔离备节点时，待命直连返 409 防误触",
      color: COLORS.indigo,
    },
  ];

  return (
    <AbsoluteFill>
      <AmbientBackdrop mood="calm" />
      <ChapterBadge step="05" label="透明可控 · 零消耗看板与手动总闸" color={COLORS.sky} />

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
        额度透明、严守边界，<span style={{ color: COLORS.emerald }}>绝不做黑盒自动切号</span>
      </div>

      {/* Dashboard Shell */}
      <div
        style={{
          position: "absolute",
          top: 232,
          left: 88,
          right: 88,
          height: 472,
          borderRadius: 24,
          backgroundColor: "rgba(11, 18, 32, 0.94)",
          border: `1px solid ${COLORS.borderStrong}`,
          boxShadow: "0 26px 70px rgba(0, 0, 0, 0.52)",
          padding: "22px 28px",
          display: "flex",
          flexDirection: "column",
          gap: 20,
          opacity: boardIn,
          transform: `translateY(${(1 - boardIn) * 26}px)`,
        }}
      >
        {/* Top Status Header */}
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            paddingBottom: 14,
            borderBottom: `1px solid ${COLORS.border}`,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
            <span style={{ fontFamily: FONT_SANS, fontSize: 23, fontWeight: 800, color: COLORS.text }}>
              Antigravity 远程控制面板
            </span>
            {[
              { text: "● 服务正常", color: COLORS.emerald, bg: COLORS.emeraldSoft },
              { text: "● 工作机已连接", color: COLORS.sky, bg: COLORS.skySoft },
              { text: "● ACP 在线", color: COLORS.emerald, bg: COLORS.emeraldSoft },
            ].map((pill, idx) => (
              <span
                key={idx}
                style={{
                  padding: "4px 12px",
                  borderRadius: 999,
                  backgroundColor: pill.bg,
                  color: pill.color,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                {pill.text}
              </span>
            ))}
          </div>
          <span style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.textMuted }}>
            仅个人单活管理 · 完整任务轨迹审计
          </span>
        </div>

        {/* Pixel-Symmetric Dual Node Cards */}
        <div style={{ flex: 1, display: "grid", gridTemplateColumns: "1fr 1fr", gap: 24 }}>
          {/* Primary Active Node Card */}
          <div
            style={{
              borderRadius: 18,
              backgroundColor: "rgba(16, 185, 129, 0.07)",
              border: "1.8px solid rgba(52, 211, 153, 0.58)",
              boxShadow: "0 0 36px rgba(16, 185, 129, 0.14)",
              padding: "20px 24px",
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <span style={{ width: 11, height: 11, borderRadius: "50%", backgroundColor: COLORS.emerald }} />
                <span style={{ fontFamily: FONT_SANS, fontSize: 23, fontWeight: 800, color: COLORS.text }}>
                  1 号 · 主节点
                </span>
                <span
                  style={{
                    padding: "4px 12px",
                    borderRadius: 999,
                    backgroundColor: COLORS.emeraldSoft,
                    color: COLORS.emerald,
                    fontFamily: FONT_SANS,
                    fontSize: 16,
                    fontWeight: 800,
                  }}
                >
                  当前使用中
                </span>
              </div>
              <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.emerald }}>ACTIVE · 0 Token 查额</span>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div
                style={{
                  padding: "12px 16px",
                  borderRadius: 12,
                  backgroundColor: "rgba(15, 23, 42, 0.68)",
                  border: `1px solid ${COLORS.border}`,
                }}
              >
                <div style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 700, color: COLORS.text }}>
                  Gemini 系列
                </div>
                <QuotaRow label="5 小时" pct={86} resetText="3h 12m 重置" progress={barProgress} />
                <QuotaRow label="本周" pct={92} resetText="5d 20h 重置" progress={barProgress} />
              </div>

              <div
                style={{
                  padding: "12px 16px",
                  borderRadius: 12,
                  backgroundColor: "rgba(15, 23, 42, 0.68)",
                  border: `1px solid ${COLORS.border}`,
                }}
              >
                <div style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 700, color: COLORS.text }}>
                  Claude / GPT 系列
                </div>
                <QuotaRow label="5 小时" pct={100} resetText="满额待用" progress={barProgress} />
                <QuotaRow label="本周" pct={100} resetText="满额待用" progress={barProgress} />
              </div>
            </div>
          </div>

          {/* Standby Isolated Node Card */}
          <div
            style={{
              borderRadius: 18,
              backgroundColor: "rgba(30, 41, 59, 0.45)",
              border: `1.5px solid ${COLORS.borderStrong}`,
              padding: "20px 24px",
              display: "flex",
              flexDirection: "column",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <span style={{ width: 11, height: 11, borderRadius: "50%", backgroundColor: COLORS.textMuted }} />
                <span style={{ fontFamily: FONT_SANS, fontSize: 23, fontWeight: 800, color: COLORS.text }}>
                  2 号 · 隔离备用节点
                </span>
                <span
                  style={{
                    padding: "4px 12px",
                    borderRadius: 999,
                    backgroundColor: "rgba(148, 163, 184, 0.16)",
                    color: COLORS.textSecondary,
                    fontFamily: FONT_SANS,
                    fontSize: 16,
                    fontWeight: 700,
                  }}
                >
                  待命（409 拦截直连）
                </span>
              </div>
              <span
                style={{
                  padding: "6px 14px",
                  borderRadius: 10,
                  backgroundColor: "rgba(56, 189, 248, 0.16)",
                  border: "1px solid rgba(56, 189, 248, 0.42)",
                  color: COLORS.sky,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                手动切换至此号
              </span>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div
                style={{
                  padding: "12px 16px",
                  borderRadius: 12,
                  backgroundColor: "rgba(15, 23, 42, 0.55)",
                  border: `1px solid ${COLORS.border}`,
                }}
              >
                <div style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 700, color: COLORS.textSecondary }}>
                  Gemini 系列
                </div>
                <QuotaRow label="5 小时" pct={98} resetText="独立沙箱" progress={barProgress} />
                <QuotaRow label="本周" pct={100} resetText="独立出口" progress={barProgress} />
              </div>

              <div
                style={{
                  padding: "12px 16px",
                  borderRadius: 12,
                  backgroundColor: "rgba(15, 23, 42, 0.55)",
                  border: `1px solid ${COLORS.border}`,
                }}
              >
                <div style={{ fontFamily: FONT_SANS, fontSize: 18, fontWeight: 700, color: COLORS.textSecondary }}>
                  Claude / GPT 系列
                </div>
                <QuotaRow label="5 小时" pct={100} resetText="仅人工触发" progress={barProgress} />
                <QuotaRow label="本周" pct={100} resetText="绝不自动切号" progress={barProgress} />
              </div>
            </div>
          </div>
        </div>
      </div>

      {/* Bottom 3 Compliance Shields */}
      <div
        style={{
          position: "absolute",
          top: 734,
          left: 88,
          right: 88,
          display: "grid",
          gridTemplateColumns: "1fr 1fr 1fr",
          gap: 24,
        }}
      >
        {shields.map((item, idx) => {
          const p = interpolate(frame, [item.delay * fps, (item.delay + 0.55) * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: easeOut,
          });
          return (
            <div
              key={idx}
              style={{
                padding: "18px 22px",
                borderRadius: 16,
                backgroundColor: "rgba(15, 23, 42, 0.90)",
                border: `1px solid ${item.color}44`,
                boxShadow: "0 14px 36px rgba(0, 0, 0, 0.42)",
                opacity: p,
                transform: `translateY(${(1 - p) * 20}px)`,
              }}
            >
              <div style={{ fontFamily: FONT_SANS, fontSize: 23, fontWeight: 800, color: item.color }}>
                {item.title}
              </div>
              <div style={{ fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textSecondary, marginTop: 6, lineHeight: 1.4 }}>
                {item.desc}
              </div>
            </div>
          );
        })}
      </div>

      <SubtitleBar
        lines={[
          {
            startSec: 0.3,
            endSec: 4.8,
            text: "配套网页监控台直接读取官方原生额度，零额外 Token 消耗，同时完整留存任务轨迹。",
            accent: "rgba(56,189,248,0.5)",
          },
          {
            startSec: 4.9,
            endSec: 9.3,
            text: "若需备用环境，提供严格单活手动总闸——绝不自动轮换池，把合规边界握在自己手里。",
            accent: "rgba(52,211,153,0.55)",
          },
        ]}
      />
    </AbsoluteFill>
  );
};
