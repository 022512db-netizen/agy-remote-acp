# agy-remote-acp

> **零依赖、合规封装未修改官方 Google Antigravity CLI (`agy acp`) 的远程无头 ACP 网关、反向本地代码桥与实时额度监控台。**
>
> Zero-dependency remote headless ACP (Agent Client Protocol) relay, reverse local workspace bridge, and real-time quota dashboard wrapping the unmodified official `agy` CLI.

---

## 为什么做这个项目

很多开发者的日常工作电脑处于公司受限网络（不能直连海外服务、不允许装代理软件、也没有公网端口），但同时希望在本地顺手使用 **Alma / T3 Code / Zed** 等支持 ACP 的现代客户端，把远端服务器上的官方 `agy` 当成**主会话**或**开发子代理**，并且让它直接读、改、编译自己工作电脑上的本地代码。

社区里常见的中转代理或对外 MCP 套壳方案存在两个明显痛点：
1. **合规风险**：提取/转发 OAuth 凭证、魔改官方程序、把 Antigravity 包装成裸模型中转站或对外 MCP Server、或者搞多号自动轮换账号池，都会直接踩中服务条款红线；
2. **体验粗糙**：远端 `agy acp` 直接透传回客户端时，往往会把上万字英文思考草稿、远端 `.gemini/antigravity-cli/` 内部文件读取、以及几十行不带文件名的 `MCP Tool workpc_read_file call_...` 刷满聊天框。

**`agy-remote-acp` 的核心思路**：坚持**不修改官方 `agy` 二进制、不碰 OAuth 凭证、不做对外 MCP 套壳、不做自动切号**，仅用 **Python 3 标准库（零第三方依赖）** 通过标准 443 HTTPS 端口，把官方原生 `agy acp --stdio` 与工作电脑本地项目安全打通，并附带一层面向真实日常开发的协议降噪与实时可视化面板。

---

## 整体架构

```mermaid
flowchart LR
    subgraph WorkPC["工作电脑（无需翻墙 / 无需公网端口）"]
        Host["ACP 宿主客户端\nAlma / T3 Code / Zed / CLI"]
        WACP["work_acp.py\nACP stdio 代理 & -p 命令行"]
        WBridge["work_bridge.py\n本地目录沙箱桥 (--root)"]
        Host <-->|stdio JSON-RPC| WACP
    end

    subgraph Server["远端 Linux 服务器（Caddy 443 HTTPS）"]
        Caddy["Caddy 反向代理\nflush_interval -1"]
        Srv["server.py (127.0.0.1:8920)\n纯标准库 HTTPS/SSE 转发 + 监控台"]
        Agy["未修改官方 agy acp --stdio\n(独立系统用户 + 隔离沙箱)"]
        LMCP["local_mcp_bridge.py\n官方 stdio MCP 扩展 (workpc)"]
        Dash["dashboard.html\n零外网依赖实时看板 & 官方额度"]

        Caddy <--> Srv
        Srv <-->|stdio| Agy
        Agy <-->|MCP stdio| LMCP
        LMCP <-->|仅 127.0.0.1 回环| Srv
        Srv --- Dash
    end

    WACP <-->|"HTTPS POST + SSE 断线补帧\n/api/acp/sessions/*"| Caddy
    WBridge <-->|"HTTPS 长轮询\n/api/bridge/poll & result"| Caddy
```

---

## 核心设计思路

### 1. 严守官方合规边界
- 仅拉起未修改的官方 `agy acp --stdio --sandbox` 与官方内置无头斜杠命令 `agy -p "/usage"`、`agy -p "/credits"`；
- **绝不**读取、提取或转发 OAuth Token，凭证全程由官方 `agy` 自己在受限 `0700` 家目录内管理；
- **绝不**对外暴露裸模型代理接口，也不把 `agy` 包装成对外 MCP Server（避免代理/MCP 套壳风险）；
- 反向代码桥（`workpc`）仅以官方原生 `agy mcp add` 方式挂载给 `agy` 自身使用，回环转发端点仅允许 `127.0.0.1` 无 `X-Forwarded-For` 访问，公网直接 403 拦截。

### 2. 纯 HTTPS 双向 ACP 通道 + 断线补帧
- 全程走标准 HTTPS 443，无需 SSH 隧道、无需 WebSocket、穿透任意企业代理/防火墙；
- SSE 下行通道自带 **15 秒心跳** 与 **600 帧环形缓冲区**（`/events?after=<seq>`），网络闪断自动从断点无损续传；
- `work_acp.py` 单文件跨平台（Windows / macOS / Linux），同时支持：
  - **标准 ACP stdio 模式**：直接配进 Alma / T3 Code / Zed；
  - **无头命令行子代理模式（`-p` / `--session` / `--json`）**；
  - **基础模型与思考强度分离配置**（`--model` + `--effort`），兼容官方 `session/set_config_option`。

### 3. 一体化自动本地代码桥（已内置于 `work_acp.py`，零手动启动）
- **只需 1 个链接 + 1 个密钥，自动常驻保活、断线重连、换目录热切**：`work_acp.py` 已内置完整本地文件/搜索/命令引擎与静默后台保活守护进程；无论在 Windows、macOS 还是 Linux，只要在 Alma / T3 Code / Zed 或命令行配好 `AGY_ACP_URL` 和 `AGY_ACP_TOKEN`，首次发请求时即自动在后台拉起轻量常驻桥接（Windows 无黑窗、免管理员权限），任务结束后保持在线、断网/休眠醒来自动重连，切换项目文件夹时自动热切目录，**彻底告别每次开机手动启动桥接脚本或反复掉线重连**（可用 `--bridge-status` / `--bridge-stop` 管理，或传 `--no-keepalive` 退回单次会话模式）；
- **同机多窗口并发不互顶 & 多机并存**：每个 ACP 会话的内嵌桥接自动按会话隔离（同台电脑同时打开多个项目窗口互不顶掉，模型自动精准路由到各自目录）；如需跨电脑隔空操作另一台未发请求的机器，仍可按需在目标机后台常驻运行独立 `work_bridge.py`；
- **严格沙箱与原生 Bash 执行**：所有读写、搜索与命令严格锁定在当前授权目录内（防 `../` 与符号链接越界），支持 `--no-exec` 禁用命令或 `--no-bridge` 关闭自动挂载；Windows 自动探测 Git Bash 并完全隐藏子进程黑窗（`UTF-8` + `MSYS_NO_PATHCONV=1`）。

### 4. 面向 ACP 客户端的协议级降噪与美化
在真实高强度开发任务中，官方 `agy acp` 单轮可能输出上万字英文思考草稿与数十条零碎读文件/内部缓存事件。服务端在透传给客户端前内置了两项完全协议安全、可配置的降噪机制（**不影响后台模型深度思考，监控页仍完整保留全量步骤**）：
- **思考流默认完整实时输出（`AGY_ACP_THOUGHT_MAX_CHARS=-1`）**：默认原样流式透传模型思考过程（中间经过静默只读工具时自动分段避免粘行），让客户端可实时看到长思考进展而不像卡死；如需精简可手动设为正数（如 `220`）按段限长，或设 `0` 彻底隐藏思考。
- **工具噪音按 `toolCallId` 成对过滤 + 中文短标题（`AGY_ACP_TOOL_MODE=compact`）**：
  - 成对静默远端 `.gemini/antigravity-cli/` 内部文件读取与零碎只读探索工具（`workpc_read_file` / `list_dir` / `grep` / `find_files` / `status`），绝不发送孤儿 `tool_call_update`；
  - 保留真正修改代码、写入文件、执行命令的关键步骤，并自动将 `MCP Tool workpc_edit_file` 等丑陋标题改写为 **`修改 App.vue`**、**`写入 Main.java`**、**`执行 git status -s`**。

### 5. 零外网依赖实时监控台、官方额度与用量统计（`dashboard.html` + `usage_tracker.py` + `usage_view.js`）
- **零外部 CDN**，支持深浅色切换与手机 390px 自适应，HMAC 签名 `HttpOnly; Secure` Cookie 鉴权（支持免输密钥登录链接 302 洗净 URL）；
- **官方额度框**：通过零 Token 消耗的官方 `agy -p "/usage"` 与 `/credits` 获取 5 小时/本周剩余百分比与 AI 积分，内置 **3 分钟缓存 + 30 秒防抖冷却 + `RLock` 防重入死锁 + 未登录秒判**（避免未登录时拉起官方交互登录阻塞 60 秒）；
- **用量统计面板（`?view=usage`）**：只读解析官方本地 `conversations/*.db` 与 `conversation_summaries.db`（WAL 增量缓存，零第三方依赖），提供 `今天 / 24h / 7d / 30d / 全部` 五档概览（Token、请求、参考等效费用、缓存命中率、平均输出速度与中位首字耗时）、堆叠柱状/折线时间分布、模型/节点分组榜单、模型速度排行、52 周每日热力图下钻、逐次请求明细表与 UTF-8 BOM CSV 导出；双节点模式自动安全聚合对端用量；
- **双重真源模型校准**：协议乐观跟踪 + 按轮次字节游标读取 `transcript.jsonl` 真实 `PLANNER_RESPONSE.model`，精准还原客户端通过 `session/set_config_option` 切换后的模型与思考档位；
- **摘要清洗与单行时间线**：自动剥离 Alma 主会话/子代理注入的冗长系统前缀只显示用户真实提问；原地合并「调用工具 + 完成工具」为单行耗时步骤，并持久化 **14 天 / 200 条** 历史（按需加载详情防 SSE 广播膨胀）。

### 6. 可选：双独立沙箱 + 「手动单活总闸」（严禁自动切号）
- 默认**单节点开箱即用**；
- 若单人需要在同一台服务器隔离管理两个独立环境，可按 `examples/node2.env.example` 启动第二套独立系统用户 + 独立 `HOME` + 独立 `BindReadOnlyPaths` 随机 `/etc/machine-id` 沙箱，并在监控页自动解锁左右对称双卡与「切换至此号」按钮；
- **严格手动单活（Fail-Closed，绝不自动切号）**：
  - 同一时刻全站只启用用户手动选中的那 1 个节点，状态原子落盘至共享只读文件 `active-node.json`；
  - **撞限额、报错或节点不可达一律原样报回，绝不自动切换到另一个节点**；
  - 待命节点收到直连建会话请求会直接返回 **`409 Conflict (node_standby)`** 物理防误触双开；
  - 有任务运行中自动禁止切换，切换后自动释放旧空闲会话，工作电脑客户端无需修改任何配置。

---

## 快速开始（单节点 5 分钟上线）

### 1. 准备远端服务器
1. 创建受限系统用户（如 `agyremote`）并安装官方 `agy` CLI（登录一次完成官方 Google 授权）；
2. 克隆本仓库至 `/opt/agy-remote-acp`，复制配置模板并生成随机高强度访问令牌：
   ```bash
   sudo mkdir -p /etc/agy-remote /var/lib/agy-remote/workspace
   sudo cp examples/server.env.example /etc/agy-remote/server.env
   # 生成随机密钥并填入 /etc/agy-remote/server.env 的 AGY_MCP_TOKEN
   python3 -c 'import secrets; print("agy_" + secrets.token_urlsafe(32))'
   sudo chmod 0640 /etc/agy-remote/server.env
   ```
3. （可选）注册工作电脑反向代码桥扩展到官方 `agy`：
   ```bash
   sudo -u agyremote HOME=/var/lib/agy-remote /var/lib/agy-remote/.local/bin/agy mcp add workpc /usr/bin/python3 /opt/agy-remote-acp/local_mcp_bridge.py
   ```
4. 参考 `examples/agy-remote-acp.service.example` 启动 systemd 服务，并参考 `examples/Caddyfile.example` 配置 Caddy HTTPS 反向代理（务必保留 `flush_interval -1` 保证 SSE 零缓冲）。

### 2. 在任意电脑接入（只需 1 个脚本 + 1 个链接 + 1 个密钥）

无需 `pip install`，仅需本机已有 Python 3.9+（在监控页右上角点 **下载客户端脚本** 获取 `work_acp.py`）。**内置自动本地代码桥，无需再单独开第二个脚本或开机手动启动。**

#### 方式 A：接入 Alma / T3 Code / Zed 等 ACP 客户端（推荐）
在客户端的自定义 ACP Agent 设置中只填两项：
- **命令**：`python`（macOS / Linux 为 `python3`）
- **参数**：`["/path/to/work_acp.py"]`（若宿主界面无模型选择器，可追加 `["--model", "gemini-4-neon", "--effort", "xhigh"]`）
- **环境变量**（跟配普通 API 一样，只需 1 个链接 + 1 个密钥）：
  - `AGY_ACP_URL=https://agy.example.com`
  - `AGY_ACP_TOKEN=<你的访问密钥>`
> 发消息时自动挂载当前工作区目录并开放读写/命令工具；如需禁用命令可加 `--no-exec`，纯聊天不挂载目录可加 `--no-bridge`。

#### 方式 B：命令行直接当无头 ACP 子代理调用
```bash
export AGY_ACP_URL="https://agy.example.com"
export AGY_ACP_TOKEN="<你的访问密钥>"

# 自动挂载当前工作目录并调用远端模型
python3 work_acp.py --model gemini-4-neon --effort xhigh -p "检查当前项目的构建报错原因"

# 结构化 JSON 输出并支持 --session 多轮续聊
python3 work_acp.py --model gemini-4-carbon --effort high --json -p "总结架构风险"
```

#### （可选）仅用于跨电脑隔空控制的常驻桥接
若你希望在 A 电脑发消息、跨机操作未打开客户端的 B 电脑，可在 B 电脑后台常驻运行独立 `work_bridge.py`：
```bash
python3 work_bridge.py \
  --url https://agy.example.com \
  --token "<你的访问密钥>" \
  --name "win-work" \
  --root "/path/to/your/project"
```

---

## 集成到 Magpie（可选：统一概览额度 + 侧边栏监控）

如果同机运行 [Magpie](https://github.com/yetone/magpie)，可以直接把内置的 `magpie-plugin/` 注册为本地插件，无需再多开一个浏览器页签：

- **概览页原生额度卡片**：在 Magpie「观测 → 用量 → 概览」的额度墙中，与其它订阅并排展示单/双节点的 5 小时与本周官方额度、重置倒计时，并支持卡片内一键 **切换至此号** 与 **刷新额度**（只读缓存，不频刷上游）；
- **侧边栏实时监控台**：在 Magpie 左侧边栏直接查看实时任务时间线、流式正文、手动切号与用量统计，自动同步 Magpie 深浅色与壁纸；
- **严格合规边界**：插件注册的 Provider 模型列表为空（`models: {}`），绝不接管、代理或转发任何 Antigravity 模型请求，也不读取任何 Google OAuth 凭证。

```bash
# 安装本地插件并配置 agy-remote-acp 端口与访问密钥
magpie plugin add /path/to/agy-remote-acp/magpie-plugin
magpie plugin options /path/to/agy-remote-acp/magpie-plugin '{"port":8920,"token":"<你的访问密钥>"}'
```

---

## 常用环境变量

| 变量名 | 默认值 | 说明 |
|---|---|---|
| `AGY_MCP_HOST` / `AGY_MCP_PORT` | `127.0.0.1` / `8920` | 监听地址与端口（建议仅监听回环由 Caddy 反代） |
| `AGY_MCP_TOKEN` | 必填（>=24 字符） | Bearer 与监控台登录访问密钥 |
| `AGY_BIN` | `~/.local/bin/agy` | 未修改的官方 `agy` 可执行文件路径 |
| `AGY_ACP_THOUGHT_MAX_CHARS` | `-1` | 每段思考发给客户端的最大字数（`-1`=完整透传不截断，`0`=隐藏，正数=按字数截断） |
| `AGY_ACP_TOOL_MODE` | `compact` | 发给客户端的工具事件模式（`compact` / `all` / `none`） |
| `AGY_MAX_ACP_SESSIONS` | `3` | 单节点最大并发 ACP 会话数 |
| `AGY_ACP_IDLE_TIMEOUT_SEC` | `1800` | 空闲 ACP 会话自动回收秒数 |
| `AGY_JOB_RETENTION_DAYS` | `14` | 历史任务持久化保留天数（最多 `AGY_MAX_STORED_JOBS=200` 条） |
| `AGY_PEER_ACP_URL` | 空（单节点模式） | 可选对端沙箱回环地址，配置后自动启用双卡与手动单活总闸 |
| `AGY_PEER_MAGPIE_SESSIONS_DIR` | 空 | 可选对端只读会话统计镜像目录，主节点自动合并双节点用量给 Magpie（绝不含凭证） |
| `AGY_USAGE_USD_CNY_RATE` | `7.25` | 用量统计界面人民币参考估算汇率 |

---

## 本地测试

```bash
python3 -m py_compile server.py usage_tracker.py work_acp.py work_bridge.py local_mcp_bridge.py
python3 -m unittest discover -s tests -v
```

---

## 合规与安全提示

- 本项目仅供个人在合法订阅前提下自建远程工作流使用，请严格遵守 Google Antigravity 服务条款；
- 请勿将本服务改造为多人共享账号池、自动轮换切号或对外裸模型代理；
- 强烈建议在公网 HTTPS 前置鉴权、使用 >=32 位随机令牌，并对 `work_bridge.py` 始终限定最小化的 `--root` 项目目录（必要时开启 `--no-exec`）。

## License

MIT
