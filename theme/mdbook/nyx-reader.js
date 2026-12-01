// Shared by mdBook editions and the library and book landing pages.
(() => {
  const main = document.querySelector("main");
  if (!main || window.top !== window || /\/(?:print|404)\.html$/.test(location.pathname)) return;

  const zh = document.documentElement.lang.toLowerCase().startsWith("zh");
  const widget = document.createElement("nyx-assistant");
  widget.setAttribute("appearance", "console");
  const icon = document.querySelector('link[rel~="icon"]');
  if (icon) widget.style.setProperty("--nyx-mark", "url(" + JSON.stringify(icon.href) + ")");
  widget.dataset.instructions = "You are the reading guide for this book library. Use the current page and its sources. Answer in the reader's language. Distinguish Lean-verified results, written proofs and open questions. Preserve hypotheses and cite the displayed evidence.";
  widget.dataset.pageGuide = "";
  widget.dataset.voiceName = "Alexandra";
  widget.dataset.instructions += " Use read_evidence for a result's status, mathematical notation and source.";
  widget.dataset.voiceInstructions = "Explain the symbols in everyday language and carry the hypotheses into your explanation.";
  for (const node of main.querySelectorAll(".tr-env[id]")) {
    node.dataset.nyxGuideTarget = node.querySelector(".tr-env-head")?.innerText.trim() || node.id;
  }
  for (const [label, prompt] of zh ? [
    ["讲解本页", "请结合当前页面的内容，解释它想回答的问题。"],
    ["带我导读", "请带我阅读这一页，先展示一个值得细看的段落，再说明它和下一个段落的联系。"],
  ] : [
    ["Explain this page", "Use this page to explain the question it addresses."],
    ["Guide me through", "Guide me through this page. Show me a passage worth reading and explain how it connects to the next one."],
  ]) {
    const button = document.createElement("button");
    button.type = "button";
    button.slot = "prompt";
    button.textContent = label;
    button.dataset.prompt = prompt;
    widget.append(button);
  }
  widget.addEventListener("nyx-ready", ({ detail: { host, z } }) => {
    host.registerTool({
      name: "read_evidence", description: "Read the displayed evidence badge and source links of a result at an exact guide target.",
      parameters: z.object({ target: z.string() }),
      execute: ({ target }) => {
        const node = document.getElementById(target);
        if (!main.contains(node) || !node?.matches(".tr-env")) {
          return { ok: false, code: "unavailable", message: "Choose a result from read_view." };
        }
        const badge = node.querySelector(".tr-env-head .tr-badge");
        const sources = [...node.querySelectorAll(".tr-env-head .tr-badge[href], .tr-env-lean a[href]")];
        const formulas = [...node.querySelectorAll(".katex[aria-label]")].map(el => el.getAttribute("aria-label"));
        const text = node.innerText;
        return { ok: true, value: { target, title: node.dataset.nyxGuideTarget, kind: node.dataset.kind,
          badge: badge?.innerText || null, status: badge?.title || null, formulas,
          statement: { text: text.slice(0, 4000), nextOffset: text.length > 4000 ? 4000 : null },
          sources: sources.map(a => ({ label: a.innerText.trim(), href: a.href })) } };
      },
    });
  });
  document.body.append(widget);

  const script = document.createElement("script");
  script.src = "https://cdn.jsdelivr.net/gh/ChronoAIProject/nyx-assistant-sdk@v0.3.0/browser/nyx-widget.js";
  script.integrity = "sha384-uUkMKRoEtC0/joFDJJ99aq6xc2pBnq53ZjIh+V5kFWk1zxcVbWX2JlbVv7eBb2aY";
  script.crossOrigin = "anonymous";
  document.head.append(script);
})();
