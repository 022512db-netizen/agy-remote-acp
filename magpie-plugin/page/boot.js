(async () => {
  const titleEl = document.getElementById("title");
  const descEl = document.getElementById("desc");
  const retryBtn = document.getElementById("retryBtn");

  async function enter() {
    retryBtn.style.display = "none";
    titleEl.textContent = "正在连接 Antigravity 远程代理…";
    descEl.textContent = "正在加载实时监控与用量统计界面";
    try {
      await window.magpie.ready;
      let target = (window.magpie.service || "").trim();
      if (!target) {
        let port = 8920;
        try {
          const opts = await window.magpie.options.get();
          const parsed = Number(opts && opts.port);
          if (Number.isInteger(parsed) && parsed >= 1 && parsed <= 65535) {
            port = parsed;
          }
        } catch (_) {}
        target = `http://127.0.0.1:${port}/`;
      }
      const sep = target.includes("?") ? "&" : "?";
      window.location.replace(target + sep + "embed=magpie");
    } catch (err) {
      titleEl.textContent = "暂无法连接到监控服务";
      descEl.textContent = String(err && err.message ? err.message : "请确认本地 agy-remote-acp 服务运行正常");
      retryBtn.style.display = "inline-block";
    }
  }

  retryBtn.addEventListener("click", enter);
  enter();
})();
