// Shared by mdBook editions and the library and book landing pages.
(() => {
  const main = document.querySelector("main");
  if (!main || window.top !== window || /\/(?:print|404)\.html$/.test(location.pathname)) return;

  document.addEventListener("nyx-ready", ({ detail: { host, z } }) => {
    host.registerTool({
      name: "read_page",
      description: "Read the current page's visible main text. Pass the returned nextOffset to continue.",
      parameters: z.object({ offset: z.number().int().nonnegative().optional() }),
      execute: ({ offset = 0 }) => {
        const text = main.innerText;
        const end = offset + 4000;
        return { ok: true, value: { text: text.slice(offset, end), nextOffset: end < text.length ? end : null } };
      },
    });
  });

  const widget = document.createElement("nyx-assistant");
  widget.setAttribute("appearance", "console");
  widget.dataset.instructions = "Use read_page for questions about this page. Answer in the reader's language. Preserve the book's distinctions between Lean verification, written proofs and open problems.";
  document.body.append(widget);

  const script = document.createElement("script");
  script.src = "https://cdn.jsdelivr.net/gh/ChronoAIProject/nyx-assistant-sdk@v0.2.7/browser/nyx-widget.js";
  script.integrity = "sha384-nCuRPJz6BBQ/SHU2uMjmSirf4gtAo9H21E/3rTjQK9eDaMKQ3QIiKH2uaHMImEcq";
  script.crossOrigin = "anonymous";
  document.head.append(script);
})();
