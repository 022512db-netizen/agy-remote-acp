// Antigravity Remote ACP plugin for Magpie:
// 1. Exposes read-only node quota & active-node switch cards in Magpie's Usage -> Overview page.
// 2. Powers the sidebar live-monitor page via magpie.page.service.
// STRICT COMPLIANCE: Registers zero inference models, touches zero Google OAuth credentials,
// and proxies zero Antigravity model traffic. All model calls remain strictly on native `agy acp`.

const PROVIDER_ID = "agy-remote-acp"

const ICON_SVG = [
  '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">',
  '<defs><linearGradient id="g" x1="3" y1="3" x2="21" y2="21" gradientUnits="userSpaceOnUse">',
  '<stop offset="0%" stop-color="#0d9488"/><stop offset="100%" stop-color="#2563eb"/>',
  '</linearGradient></defs>',
  '<rect x="2" y="2" width="20" height="20" rx="6" fill="url(#g)"/>',
  '<circle cx="12" cy="12" r="5.5" stroke="#fff" stroke-width="1.8"/>',
  '<path d="M12 8.4V12l2.6 1.6" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>',
  '</svg>',
].join("")
const ICON_DATA_URI = "data:image/svg+xml;base64," + Buffer.from(ICON_SVG, "utf8").toString("base64")

function resolvePort(options) {
  const n = Number(options?.port)
  return Number.isInteger(n) && n >= 1 && n <= 65535 ? n : 8920
}

function resolveToken(auth, options) {
  const optTok = typeof options?.token === "string" ? options.token.trim() : ""
  if (optTok) return optTok
  const mdTok = typeof auth?.metadata?.token === "string" ? auth.metadata.token.trim() : ""
  if (mdTok) return mdTok
  const k = typeof auth?.key === "string" ? auth.key.trim() : ""
  if (k && k.length >= 16) return k
  return ""
}

function resolveNodeMeta(auth) {
  const md = auth?.metadata && typeof auth.metadata === "object" ? auth.metadata : {}
  const key = typeof auth?.key === "string" ? auth.key.trim() : ""
  const nodeId = String(md.nodeId || (key && key.length < 16 ? key : "") || "primary").trim()
  const prefix = typeof md.prefix === "string"
    ? md.prefix.replace(/\/+$/, "")
    : (nodeId === "primary" ? "" : `/${nodeId}`)
  const label = String(auth?.accountId || md.label || nodeId).trim()
  return { nodeId, prefix, label }
}

async function localApi(port, token, path, { method = "GET", body, signal, timeoutMs = 15000 } = {}) {
  const ctrl = new AbortController()
  const timer = setTimeout(() => ctrl.abort(), timeoutMs)
  const onAbort = () => ctrl.abort()
  if (signal) {
    if (signal.aborted) ctrl.abort()
    else signal.addEventListener("abort", onAbort, { once: true })
  }
  try {
    const headers = { Accept: "application/json" }
    if (token) headers.Authorization = `Bearer ${token}`
    if (body !== undefined) headers["Content-Type"] = "application/json"
    const res = await fetch(`http://127.0.0.1:${port}${path}`, {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal: ctrl.signal,
    })
    const text = await res.text()
    let data = null
    try { data = JSON.parse(text) } catch {}
    return { ok: res.ok, status: res.status, data, text }
  } finally {
    clearTimeout(timer)
    if (signal) signal.removeEventListener("abort", onAbort)
  }
}

function shortGroupName(g) {
  const raw = String(g?.label || g?.name || "").trim()
  if (/gemini/i.test(raw)) return "Gemini"
  if (/claude|gpt/i.test(raw)) return "Claude/GPT"
  return raw.replace(/\s*系列$/, "").slice(0, 18) || "Quota"
}

function mapQuotaToWindows(quota) {
  const windows = []
  const groups = Array.isArray(quota?.groups) ? quota.groups : []
  for (const g of groups) {
    const gName = shortGroupName(g)
    const buckets = Array.isArray(g?.buckets) ? g.buckets : []
    for (const b of buckets) {
      const winKey = String(b?.window || "").toLowerCase()
      const is5h = winKey === "5h"
      const isWeekly = winKey === "weekly" || winKey === "7d"
      const wLabel = is5h ? "5小时" : (isWeekly ? "本周" : String(b?.label || winKey || "窗口"))
      const remPct = typeof b?.remaining_pct === "number" && isFinite(b.remaining_pct)
        ? b.remaining_pct
        : (typeof b?.remaining_fraction === "number" && isFinite(b.remaining_fraction) ? b.remaining_fraction * 100 : null)
      if (remPct === null) continue
      const used = Math.max(0, Math.min(100, Math.round((100 - remPct) * 10) / 10))
      const entry = {
        name: `${gName} · ${wLabel}`,
        used,
      }
      if (typeof b?.reset_time === "string" && b.reset_time) {
        entry.resetsAt = b.reset_time
      }
      if (is5h) entry.span = 5 * 3600
      else if (isWeekly) entry.span = 7 * 24 * 3600
      windows.push(entry)
    }
  }
  return windows
}

export default async function AntigravityRemoteACPPlugin(_input, options = {}) {
  return {
    config(cfg) {
      cfg.provider = cfg.provider || {}
      // Zero models: strictly read-only quota & active-node control; never routes model traffic
      cfg.provider[PROVIDER_ID] = {
        name: "Antigravity",
        models: {},
      }
    },
    auth: {
      provider: PROVIDER_ID,
      icon: ICON_DATA_URI,
      methods: [
        {
          type: "api",
          label: "本地节点标识（仅读取额度，不接管模型流量）",
          placeholder: "例如 primary 或 node2（对应 agy-remote-acp 节点 ID）",
        },
      ],
      async usage(getAuth, _provider, opts) {
        const auth = await getAuth()
        if (!auth || auth.type !== "api") {
          return { error: "未配置本地节点", windows: [], signIn: "kept" }
        }
        const port = resolvePort(options)
        const token = resolveToken(auth, options)
        const { nodeId, prefix, label } = resolveNodeMeta(auth)
        const signal = opts?.signal

        if (!token) {
          return {
            user: label,
            error: "请在插件选项中配置 agy-remote-acp 访问密钥",
            windows: [],
            signIn: "kept",
          }
        }

        const [quotaRes, activeRes] = await Promise.all([
          localApi(port, token, `${prefix}/api/quota?cached=1`, { signal, timeoutMs: 12000 }).catch((e) => ({ ok: false, status: 0, error: e })),
          localApi(port, token, "/api/active-node", { signal, timeoutMs: 6000 }).catch(() => ({ ok: false, data: null })),
        ])

        const activeNode = activeRes?.ok && activeRes.data?.active_node ? String(activeRes.data.active_node) : ""
        const isActive = activeNode ? activeNode === nodeId : false
        const statusText = activeNode ? (isActive ? "当前使用中" : "备用待命") : ""
        const tierLabel = quotaRes?.ok && typeof quotaRes.data?.tier_label === "string"
          ? quotaRes.data.tier_label.trim()
          : ""
        const plan = [tierLabel, statusText].filter(Boolean).join(" · ")

        const actions = []
        if (activeNode && !isActive) {
          actions.push({
            id: "activate",
            label: "切换至此号",
            labels: { zh: "切换至此号", "zh-CN": "切换至此号", "zh-TW": "切換至此號", en: "Switch to this node" },
          })
        }
        actions.push({
          id: "refresh",
          label: "刷新额度",
          labels: { zh: "刷新额度", "zh-CN": "刷新额度", "zh-TW": "重新整理額度", en: "Refresh quota" },
        })

        if (!quotaRes.ok || !quotaRes.data) {
          const msg = quotaRes.status === 401
            ? "本地服务认证失败，请检查访问密钥"
            : `无法读取本地节点额度${quotaRes.status ? ` (HTTP ${quotaRes.status})` : ""}`
          return { user: label, plan, error: msg, windows: [], actions, signIn: "kept" }
        }

        const q = quotaRes.data
        if (q.signed_out) {
          return { user: label, plan, error: q.error || "该节点官方 CLI 未登录", windows: [], actions, signIn: "kept" }
        }
        const windows = mapQuotaToWindows(q)
        const out = {
          user: label,
          plan,
          windows,
          actions,
          signIn: "kept",
        }
        if (typeof q.remaining_credits === "number" && q.remaining_credits > 0) {
          out.balance = `${q.remaining_credits} 积分`
        }
        if (!q.available && windows.length === 0) {
          out.error = q.error || (q.loading ? "正在读取官方额度…" : "暂无额度快照，请点击刷新额度")
        }
        return out
      },

      async action(getAuth, _provider, { id, signal } = {}) {
        const auth = await getAuth()
        if (!auth || auth.type !== "api") {
          throw new Error("未配置本地节点")
        }
        const port = resolvePort(options)
        const token = resolveToken(auth, options)
        const { nodeId, prefix, label } = resolveNodeMeta(auth)
        if (!token) {
          throw new Error("缺少访问密钥")
        }

        if (id === "activate") {
          const res = await localApi(port, token, "/api/active-node", {
            method: "POST",
            body: { node: nodeId },
            signal,
            timeoutMs: 12000,
          })
          if (!res.ok) {
            throw new Error(res.data?.message || res.data?.error || `切换失败 (HTTP ${res.status})`)
          }
          return {
            message: `已将主用出口切换至 ${label}`,
            messages: {
              zh: `已将主用出口切换至 ${label}`,
              en: `Switched active node to ${label}`,
            },
          }
        }

        if (id === "refresh") {
          const res = await localApi(port, token, `${prefix}/api/quota?refresh=1`, {
            signal,
            timeoutMs: 35000,
          })
          if (!res.ok) {
            throw new Error(res.data?.error || `刷新失败 (HTTP ${res.status})`)
          }
          if (res.data?.throttled) {
            const sec = res.data?.cooldown_remaining || 30
            return {
              message: `刚刷新过，请 ${sec} 秒后再试`,
              messages: {
                zh: `刚刷新过，请 ${sec} 秒后再试`,
                en: `Recently refreshed, try again in ${sec}s`,
              },
            }
          }
          return {
            message: `已更新 ${label} 官方额度`,
            messages: {
              zh: `已更新 ${label} 官方额度`,
              en: `Updated quota for ${label}`,
            },
          }
        }

        throw new Error(`未知操作: ${id}`)
      },
    },
  }
}
