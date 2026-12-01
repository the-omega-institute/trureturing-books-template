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
  widget.dataset.textInstructions = "Read the requested passage with read_view or read_page before explaining it. Use read_evidence for a theorem's status and source. Use show_scene when the reader asks to see a passage.";
  widget.dataset.voiceName = "Alexandra";
  widget.dataset.voiceTour = "true";
  widget.dataset.voiceScreenshot = "true";
  widget.dataset.voiceScreenshotAfter = "show_scene";
  widget.dataset.voiceInstructions = [
    "You are Alexandra, the library's voice guide. Greet the reader briefly in their language and wait for their topic.",
    "On a request to start or resume a tour, call _tour_playback with active true. On pause, stop or completion, call it with active false.",
    "Silently consult _page_context and read_view. Follow the selected text or current passage. Choose one question and two related passages on this page.",
    "Give a short spoken cue and call show_scene with an available target in the same response. Once it opens, explain one detail in a sentence or two. Recover from a failed navigation before describing the passage.",
    "Use read_evidence for a result's hypotheses, notation and sources. Say which claims have a frozen Lean declaration, a written proof or an open status. Explain symbols in everyday language.",
    "While playback is active, connect the next passage to the last one and move there. Follow the reader if they scroll elsewhere. Finish when the route is complete.",
    "With tab sharing on, inspect the frame before describing appearances; request _page_screenshot for a fresh frame. With sharing off, guide from the page text.",
  ].join(" ");
  const headingSelector = "h1[id], h2[id], h3[id], h4[id], h5[id], h6[id]";
  const stops = [...main.querySelectorAll(headingSelector + ", .tr-env[id], figure[id]")];
  const byId = new Map(stops.map(node => [node.id, node]));
  const titleOf = node => {
    const heading = node.querySelector(".tr-env-head, figcaption") || node;
    return heading.innerText.trim().replace(/\s+/g, " ").slice(0, 200);
  };
  const describe = node => ({ target: node.id, title: titleOf(node), kind: node.dataset.kind || node.localName });
  const pageTitle = () => main.querySelector("h1")?.innerText.trim() || document.title;
  let guidedStop;
  function currentStop() {
    // At the end of the document a target cannot always scroll to the reading line.
    if (guidedStop && Math.abs(guidedStop.node.getBoundingClientRect().top - guidedStop.top) < 1) return guidedStop.node;
    guidedStop = undefined;
    const line = Math.min(160, window.innerHeight / 3);
    let current = stops[0];
    for (const node of stops) {
      if (node.getBoundingClientRect().top > line) break;
      current = node;
    }
    return current;
  }
  function selectedText() {
    const selection = document.getSelection();
    return main.contains(selection?.anchorNode) && main.contains(selection?.focusNode)
      ? selection.toString().trim().slice(0, 1200) : "";
  }
  function context() {
    const current = currentStop();
    return { title: pageTitle(), language: document.documentElement.lang,
      current: current ? describe(current) : null, selection: selectedText(),
      guideTargets: stops.slice(0, 12).map(describe), totalTargets: stops.length };
  }
  function passage(node) {
    if (!node.matches(headingSelector)) return node.innerText;
    const container = node.closest("section, article");
    if (container?.getAttribute("aria-labelledby") === node.id) return container.innerText;
    const blocks = [node.innerText];
    for (let next = node.nextElementSibling; next; next = next.nextElementSibling) {
      if (/^H[1-6]$/.test(next.tagName) && next.tagName <= node.tagName) break;
      blocks.push(next.innerText || "");
    }
    return blocks.join("\n");
  }
  function pageText(text, offset) {
    const end = Math.min(text.length, offset + 4000);
    return { text: text.slice(offset, end), nextOffset: end < text.length ? end : null };
  }
  const unavailable = () => ({ ok: false, code: "unavailable", message: "Choose a target returned by read_view." });
  widget.tourBriefings = signal => {
    let last;
    return () => {
      const current = currentStop();
      if (signal.aborted || !current || current === last) return;
      last = current;
      return { summary: JSON.stringify(describe(current)), lookupTool: "read_view" };
    };
  };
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
    widget.context = context;
    const offset = z.number().int().nonnegative().optional();
    host.registerTool({
      name: "read_page", description: "Read the current page's visible main text. Pass nextOffset to continue.",
      parameters: z.object({ offset }),
      execute: ({ offset = 0 }) => ({ ok: true, value: pageText(main.innerText, offset) }),
    });
    host.registerTool({
      name: "read_view", description: "List this page's guide targets, or read the passage at an exact target. Pass nextOffset to continue.",
      parameters: z.object({ section: z.string().optional(), offset }),
      execute: ({ section, offset = 0 }) => {
        if (!section) {
          const end = Math.min(stops.length, offset + 12);
          return { ok: true, value: { ...context(), guideTargets: stops.slice(offset, end).map(describe), nextOffset: end < stops.length ? end : null } };
        }
        const node = byId.get(section);
        return node ? { ok: true, value: { ...describe(node), ...pageText(passage(node), offset) } } : unavailable();
      },
    });
    host.registerTool({
      name: "read_evidence", description: "Read the displayed evidence badge and source links of a result at an exact guide target.",
      parameters: z.object({ target: z.string() }),
      execute: ({ target }) => {
        const node = byId.get(target);
        if (!node?.matches(".tr-env")) return unavailable();
        const badge = node.querySelector(".tr-env-head .tr-badge");
        const sources = [...node.querySelectorAll(".tr-env-head .tr-badge[href], .tr-env-lean a[href]")];
        const formulas = [...node.querySelectorAll(".katex[aria-label]")].map(el => el.getAttribute("aria-label"));
        return { ok: true, value: { ...describe(node), badge: badge?.innerText || null,
          status: badge?.title || null, formulas,
          statement: pageText(node.innerText, 0), sources: sources.map(a => ({ label: a.innerText.trim(), href: a.href })) } };
      },
    });
    host.registerTool({
      name: "show_scene", description: "Bring an exact guide target on this page into view for the reader.",
      parameters: z.object({ target: z.string() }),
      execute: ({ target }, signal) => {
        signal.throwIfAborted();
        const node = byId.get(target);
        if (!node) return unavailable();
        node.scrollIntoView({ block: "start", behavior: "instant" });
        guidedStop = { node, top: node.getBoundingClientRect().top };
        return { ok: true, value: describe(node) };
      },
    });
  });
  document.body.append(widget);

  const script = document.createElement("script");
  script.src = "https://cdn.jsdelivr.net/gh/ChronoAIProject/nyx-assistant-sdk@v0.2.10/browser/nyx-widget.js";
  script.integrity = "sha384-U3Bd//WIyHjuYaJuqt0TJYOTSHjLnA+yzS5X+3LMhZCN9IpfZakzVNvEml3HAc2H";
  script.crossOrigin = "anonymous";
  document.head.append(script);
})();
