import React from "react";
import { AbsoluteFill, Easing, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { AmbientBackdrop, ChapterBadge, COLORS, FONT_MONO, FONT_SANS, SubtitleBar } from "../theme";

export const Scene3Arch: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const easeOut = Easing.bezier(0.16, 1, 0.3, 1);

  const leftProgress = interpolate(frame, [0.3 * fps, 1.0 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const rightProgress = interpolate(frame, [0.8 * fps, 1.5 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });
  const pipeProgress = interpolate(frame, [1.4 * fps, 2.5 * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: easeOut,
  });

  // Animated glowing packets moving across the 443 bridge
  const tForward = (frame % 75) / 75;
  const tReverse = ((frame + 35) % 85) / 85;
  const forwardDots = [0, 0.33, 0.66].map((offset) => (tForward + offset) % 1);
  const reverseDots = [0, 0.33, 0.66].map((offset) => 1 - ((tReverse + offset) % 1));

  const badges = [
    {
      delay: 3.2,
      title: "0 pip 第三方依赖",
      desc: "纯 Python 3.9+ 标准库，拷贝即用免折腾",
      color: COLORS.sky,
    },
    {
      delay: 4.1,
      title: "仅出站 443 HTTPS",
      desc: "不装代理软件，不开本地端口，穿透企业防火墙",
      color: COLORS.emerald,
    },
    {
      delay: 5.0,
      title: "--root 本地代码沙箱",
      desc: "工作机反向长轮询读写，源码严格锁定项目目录",
      color: COLORS.indigo,
    },
  ];

  return (
    <AbsoluteFill>
      <AmbientBackdrop mood="tech" />
      <ChapterBadge step="03" label="极简破局 · 443 双向桥梁" color={COLORS.sky} />

      {/* Main Headline */}
      <div
        style={{
          position: "absolute",
          top: 128,
          left: 88,
          right: 88,
          fontFamily: FONT_SANS,
          fontSize: 62,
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
            easing: easeOut,
          })}px)`,
        }}
      >
        纯标准库 Python，用一条{" "}
        <span style={{ color: COLORS.sky }}>443 通道</span> 打通双端
      </div>

      {/* Main Architecture Stage */}
      <div
        style={{
          position: "absolute",
          top: 244,
          left: 88,
          right: 88,
          height: 452,
          display: "flex",
          alignItems: "stretch",
          justifyContent: "space-between",
        }}
      >
        {/* Left Node: Restricted Company Work-PC */}
        <div
          style={{
            width: 580,
            borderRadius: 22,
            backgroundColor: COLORS.surfaceStrong,
            border: "1px solid rgba(56, 189, 248, 0.36)",
            boxShadow: "0 24px 60px rgba(0, 0, 0, 0.50)",
            padding: "26px 28px",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            opacity: leftProgress,
            transform: `translateX(${(1 - leftProgress) * -36}px)`,
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 18 }}>
              <div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 27, fontWeight: 800, color: COLORS.text }}>
                  公司内网工作机
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.textMuted, marginTop: 2 }}>
                  Windows / macOS · 仅允许 443 出站
                </div>
              </div>
              <span
                style={{
                  padding: "6px 12px",
                  borderRadius: 999,
                  backgroundColor: COLORS.skySoft,
                  color: COLORS.sky,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                无代理 · 无端口
              </span>
            </div>

            {/* Client Pills */}
            <div style={{ display: "flex", gap: 10, marginBottom: 18 }}>
              {["Alma", "T3 Code", "Zed / 原生 ACP 客户端"].map((client, idx) => (
                <div
                  key={idx}
                  style={{
                    padding: "8px 14px",
                    borderRadius: 10,
                    backgroundColor: "rgba(30, 41, 59, 0.85)",
                    border: `1px solid ${COLORS.borderStrong}`,
                    fontFamily: FONT_SANS,
                    fontSize: 17,
                    fontWeight: 700,
                    color: COLORS.text,
                  }}
                >
                  {client}
                </div>
              ))}
            </div>

            {/* Local Scripts */}
            <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
              <div
                style={{
                  padding: "14px 16px",
                  borderRadius: 14,
                  backgroundColor: "rgba(56, 189, 248, 0.09)",
                  border: "1px solid rgba(56, 189, 248, 0.30)",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 20, fontWeight: 700, color: COLORS.sky }}>
                    work_acp.py
                  </span>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.textMuted }}>stdio ⇄ SSE</span>
                </div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textSecondary, marginTop: 4 }}>
                  本地 ACP 入口，无缝转发至 HTTPS 并支持断线续接
                </div>
              </div>

              <div
                style={{
                  padding: "14px 16px",
                  borderRadius: 14,
                  backgroundColor: "rgba(16, 185, 129, 0.09)",
                  border: "1px solid rgba(52, 211, 153, 0.30)",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 20, fontWeight: 700, color: COLORS.emerald }}>
                    work_bridge.py
                  </span>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.textMuted }}>--root 沙箱</span>
                </div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textSecondary, marginTop: 4 }}>
                  反向长轮询领任务，只在指定工作目录内读改代码
                </div>
              </div>
            </div>
          </div>

          <div
            style={{
              padding: "10px 14px",
              borderRadius: 10,
              backgroundColor: "rgba(15, 23, 42, 0.9)",
              border: `1px solid ${COLORS.border}`,
              fontFamily: FONT_MONO,
              fontSize: 16,
              color: COLORS.textSecondary,
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <span>📁 E:\workspace\my-web-app</span>
            <span style={{ color: COLORS.emerald, fontFamily: FONT_SANS, fontWeight: 700 }}>源码不离本机</span>
          </div>
        </div>

        {/* Center: Animated 443 Bidirectional HTTPS/SSE Bridge */}
        <div
          style={{
            width: 584,
            position: "relative",
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            opacity: pipeProgress,
          }}
        >
          {/* Top Channel Label */}
          <div
            style={{
              position: "absolute",
              top: 52,
              padding: "8px 18px",
              borderRadius: 999,
              backgroundColor: "rgba(14, 165, 233, 0.16)",
              border: "1px solid rgba(56, 189, 248, 0.45)",
              fontFamily: FONT_MONO,
              fontSize: 18,
              fontWeight: 700,
              color: COLORS.sky,
            }}
          >
            HTTPS 443 · POST / SSE 原生流 ──▶
          </div>

          {/* Center Security Shield */}
          <div
            style={{
              position: "absolute",
              top: 194,
              padding: "10px 22px",
              borderRadius: 14,
              backgroundColor: "rgba(15, 23, 42, 0.94)",
              border: "1px solid rgba(148, 163, 184, 0.35)",
              boxShadow: "0 12px 30px rgba(0,0,0,0.45)",
              textAlign: "center",
              zIndex: 2,
            }}
          >
            <div style={{ fontFamily: FONT_MONO, fontSize: 18, fontWeight: 800, color: COLORS.text }}>
              TLS 1.3 · Bearer Token
            </div>
            <div style={{ fontFamily: FONT_SANS, fontSize: 15, color: COLORS.textMuted, marginTop: 2 }}>
              穿透企业防火墙 · 零额外代理
            </div>
          </div>

          {/* Bottom Channel Label */}
          <div
            style={{
              position: "absolute",
              bottom: 52,
              padding: "8px 18px",
              borderRadius: 999,
              backgroundColor: "rgba(16, 185, 129, 0.16)",
              border: "1px solid rgba(52, 211, 153, 0.45)",
              fontFamily: FONT_MONO,
              fontSize: 18,
              fontWeight: 700,
              color: COLORS.emerald,
            }}
          >
            ◀── 反向长轮询 · 安全读写工作机代码
          </div>

          {/* SVG Tracks & Flowing Particles */}
          <svg width={584} height={452} viewBox="0 0 584 452" style={{ overflow: "visible" }}>
            <defs>
              <linearGradient id="skyLine" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="584" y2="0">
                <stop offset="0%" stopColor="#38BDF8" stopOpacity="0.45" />
                <stop offset="50%" stopColor="#7DD3FC" stopOpacity="1" />
                <stop offset="100%" stopColor="#38BDF8" stopOpacity="0.45" />
              </linearGradient>
              <linearGradient id="emeraldLine" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="584" y2="0">
                <stop offset="0%" stopColor="#34D399" stopOpacity="0.45" />
                <stop offset="50%" stopColor="#6EE7B7" stopOpacity="1" />
                <stop offset="100%" stopColor="#34D399" stopOpacity="0.45" />
              </linearGradient>
            </defs>

            {/* Upper Forward Rail (y = 136): soft base glow + animated dashed track + end terminals */}
            <line x1={0} y1={136} x2={584} y2={136} stroke="#38BDF8" strokeOpacity={0.22} strokeWidth={8} />
            <line
              x1={0}
              y1={136}
              x2={584}
              y2={136}
              stroke="url(#skyLine)"
              strokeWidth={3.5}
              strokeDasharray="12 10"
              strokeDashoffset={-frame * 2.2}
            />
            <circle cx={4} cy={136} r={5} fill="#38BDF8" />
            <circle cx={580} cy={136} r={5} fill="#38BDF8" />
            {forwardDots.map((p, idx) => {
              const cx = 18 + p * 548;
              return (
                <g key={`f-${idx}`}>
                  <circle cx={cx} cy={136} r={14} fill="rgba(56, 189, 248, 0.28)" />
                  <circle cx={cx} cy={136} r={6} fill="#BAE6FD" />
                </g>
              );
            })}

            {/* Lower Reverse Rail (y = 316): soft base glow + animated dashed track + end terminals */}
            <line x1={0} y1={316} x2={584} y2={316} stroke="#34D399" strokeOpacity={0.22} strokeWidth={8} />
            <line
              x1={0}
              y1={316}
              x2={584}
              y2={316}
              stroke="url(#emeraldLine)"
              strokeWidth={3.5}
              strokeDasharray="12 10"
              strokeDashoffset={frame * 2.0}
            />
            <circle cx={4} cy={316} r={5} fill="#34D399" />
            <circle cx={580} cy={316} r={5} fill="#34D399" />
            {reverseDots.map((p, idx) => {
              const cx = 18 + p * 548;
              return (
                <g key={`r-${idx}`}>
                  <circle cx={cx} cy={316} r={14} fill="rgba(52, 211, 153, 0.28)" />
                  <circle cx={cx} cy={316} r={6} fill="#A7F3D0" />
                </g>
              );
            })}
          </svg>
        </div>

        {/* Right Node: Remote Server running Official agy acp */}
        <div
          style={{
            width: 580,
            borderRadius: 22,
            backgroundColor: COLORS.surfaceStrong,
            border: "1px solid rgba(52, 211, 153, 0.40)",
            boxShadow: "0 24px 60px rgba(0, 0, 0, 0.50)",
            padding: "26px 28px",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            opacity: rightProgress,
            transform: `translateX(${(1 - rightProgress) * 36}px)`,
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 18 }}>
              <div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 27, fontWeight: 800, color: COLORS.text }}>
                  个人远端服务器
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 16, color: COLORS.textMuted, marginTop: 2 }}>
                  Linux · 干净合规网络环境
                </div>
              </div>
              <span
                style={{
                  padding: "6px 12px",
                  borderRadius: 999,
                  backgroundColor: COLORS.emeraldSoft,
                  color: COLORS.emerald,
                  fontFamily: FONT_SANS,
                  fontSize: 16,
                  fontWeight: 700,
                }}
              >
                官方原生调用
              </span>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div
                style={{
                  padding: "16px 18px",
                  borderRadius: 14,
                  backgroundColor: "rgba(30, 41, 59, 0.72)",
                  border: `1px solid ${COLORS.borderStrong}`,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 20, fontWeight: 700, color: COLORS.text }}>
                    server.py
                  </span>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.sky }}>HTTPS 网关 + 降噪层</span>
                </div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 17, color: COLORS.textSecondary, marginTop: 6 }}>
                  管理 ACP 会话、cwd 跨机映射、协议降噪与实时看板
                </div>
              </div>

              {/* Official Binary Highlight */}
              <div
                style={{
                  padding: "18px 20px",
                  borderRadius: 16,
                  background: "linear-gradient(135deg, rgba(16, 185, 129, 0.16), rgba(56, 189, 248, 0.10))",
                  border: "1.5px solid rgba(52, 211, 153, 0.52)",
                }}
              >
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <span style={{ fontFamily: FONT_MONO, fontSize: 22, fontWeight: 800, color: "#A7F3D0" }}>
                    agy acp --stdio
                  </span>
                  <span
                    style={{
                      padding: "3px 10px",
                      borderRadius: 6,
                      backgroundColor: COLORS.emeraldSoft,
                      color: COLORS.emerald,
                      fontFamily: FONT_SANS,
                      fontSize: 15,
                      fontWeight: 700,
                    }}
                  >
                    未修改官方程序
                  </span>
                </div>
                <div style={{ fontFamily: FONT_SANS, fontSize: 18, color: COLORS.text, marginTop: 8, lineHeight: 1.45 }}>
                  直接拉起官方原生进程 · 不抽凭证 · 不套外部 MCP 壳
                </div>
              </div>
            </div>
          </div>

          <div
            style={{
              padding: "10px 14px",
              borderRadius: 10,
              backgroundColor: "rgba(16, 185, 129, 0.10)",
              border: "1px solid rgba(52, 211, 153, 0.30)",
              fontFamily: FONT_SANS,
              fontSize: 17,
              color: "#A7F3D0",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <span>✓ 严格遵循 Antigravity ToS Section 6</span>
            <span style={{ fontFamily: FONT_MONO, fontSize: 15, color: COLORS.emerald }}>Direct CLI</span>
          </div>
        </div>
      </div>

      {/* Bottom 3 Feature Highlight Pills */}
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
        {badges.map((item, idx) => {
          const p = interpolate(frame, [item.delay * fps, (item.delay + 0.6) * fps], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: easeOut,
          });
          return (
            <div
              key={idx}
              style={{
                padding: "20px 24px",
                borderRadius: 16,
                backgroundColor: "rgba(15, 23, 42, 0.88)",
                border: `1px solid ${item.color}44`,
                boxShadow: "0 14px 36px rgba(0, 0, 0, 0.42)",
                opacity: p,
                transform: `translateY(${(1 - p) * 24}px)`,
              }}
            >
              <div style={{ fontFamily: FONT_SANS, fontSize: 24, fontWeight: 800, color: item.color }}>
                {item.title}
              </div>
              <div style={{ fontFamily: FONT_SANS, fontSize: 18, color: COLORS.textSecondary, marginTop: 6 }}>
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
            endSec: 5.4,
            text: "顺着官方正门，我们用纯标准库 Python 搭起一条 443 双向通道——不装代理，不开端口。",
            accent: "rgba(56,189,248,0.5)",
          },
          {
            startSec: 5.5,
            endSec: 10.8,
            text: "工作机只出站连 HTTPS，远端直跑未修改的官方 agy acp，代码始终留在本地项目沙箱。",
            accent: "rgba(52,211,153,0.5)",
          },
        ]}
      />
    </AbsoluteFill>
  );
};
