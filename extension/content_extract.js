// Reader App snapshot extraction (self-contained; runs in page context via
// chrome.scripting.executeScript). Produces text-only structured blocks —
// no HTML, scripts, or styles ever leave the page.

function extractSnapshot(args) {
  "use strict";
  const mode = (args && args.mode) || "page";
  const clean = value => (value || "").replace(/\s+/g, " ").trim();
  const MAX_BLOCKS = 2000;
  const MAX_CHARS = 1000000;
  const MAX_SELECTION_CHARS = 5000;
  const MAX_CONTENT = 12000;
  const MAX_CELL = 2000;

  if (mode === "selection") {
    const selection = window.getSelection ? window.getSelection() : null;
    const text = selection ? clean(selection.toString()) : "";
    return {
      selectionText: text.slice(0, MAX_SELECTION_CHARS),
      url: location.href,
      title: clean(document.title) || null,
      language: document.documentElement.lang || null,
      capturedAt: new Date().toISOString()
    };
  }

  const roots = Array.from(
    document.querySelectorAll("article, [role='main'], main")
  ).filter((node, index, all) => all.indexOf(node) === index);
  const root =
    roots.sort((a, b) => clean(b.innerText).length - clean(a.innerText).length)[0] ||
    document.body;
  const clone = root.cloneNode(true);

  const noiseSelector = [
    "script", "style", "noscript", "template", "svg", "canvas",
    "video", "audio", "nav", "header", "footer", "aside", "form",
    "button", "input", "textarea", "select",
    "[aria-hidden='true']", "[hidden]",
    "[role='navigation']", "[role='banner']", "[role='contentinfo']",
    "[role='complementary']", ".advertisement", ".ads", ".ad",
    ".recommend", ".recommendation", ".related", ".comments",
    ".comment", ".share", ".social", ".cookie", ".modal", ".popup"
  ].join(",");
  clone.querySelectorAll(noiseSelector).forEach(node => node.remove());

  const blocks = [];
  const seen = new Set();
  let totalCharacters = 0;
  const push = block => {
    const key = clean(block.content || block.alt || (block.items || []).join(" "));
    if (!key || blocks.length >= MAX_BLOCKS || totalCharacters >= MAX_CHARS) return;
    const dedupeKey = block.type + ":" + key;
    if (seen.has(dedupeKey)) return;
    seen.add(dedupeKey);
    totalCharacters += key.length;
    block.index = blocks.length;
    blocks.push(block);
  };

  clone.querySelectorAll("h1,h2,h3,h4,h5,h6,p,blockquote,pre,ul,ol,table,figure,img").forEach(node => {
    const tag = node.tagName.toLowerCase();

    if (/^h[1-6]$/.test(tag)) {
      const content = clean(node.innerText).slice(0, MAX_CONTENT);
      if (content) push({ type: "heading", content, level: Number(tag.slice(1)) });
      return;
    }
    if (tag === "ul" || tag === "ol") {
      if (node.parentElement && node.parentElement.closest("ul,ol") !== null) return;
      const items = Array.from(node.children)
        .filter(child => child.tagName.toLowerCase() === "li")
        .map(child => clean(child.innerText).slice(0, MAX_CONTENT))
        .filter(Boolean);
      if (items.length) push({ type: "list", items, ordered: tag === "ol" });
      return;
    }
    if (tag === "table") {
      const allRows = Array.from(node.querySelectorAll("tr"))
        .slice(0, 200)
        .map(row => Array.from(row.querySelectorAll(":scope > th, :scope > td"))
          .map(cell => clean(cell.innerText).slice(0, MAX_CELL)))
        .filter(row => row.some(Boolean));
      if (allRows.length) {
        const headerCells = Array.from(node.querySelectorAll("tr:first-child > th"));
        const hasHeader = headerCells.length > 0;
        const headers = hasHeader ? allRows[0] : allRows[0].map((_, i) => "第" + (i + 1) + "列");
        push({ type: "table", headers, rows: hasHeader ? allRows.slice(1) : allRows });
      }
      return;
    }
    if (tag === "figure") {
      const image = node.querySelector("img");
      if (!image) return;
      const alt = clean(node.querySelector("figcaption") ? node.querySelector("figcaption").innerText : image.alt).slice(0, 2000);
      const src = image.currentSrc || image.src || "";
      if (src) push({ type: "image", alt, url: src });
      return;
    }
    if (tag === "img") {
      if (node.closest("figure")) return;
      const alt = clean(node.alt).slice(0, 2000);
      const src = node.currentSrc || node.src || "";
      const width = Number(node.getAttribute("width") || 0);
      const height = Number(node.getAttribute("height") || 0);
      if (src && (alt || width >= 120 || height >= 80)) push({ type: "image", alt, url: src });
      return;
    }
    if (node.parentElement && node.parentElement.closest("p,blockquote,pre") !== null) return;
    const content = clean(node.innerText).slice(0, MAX_CONTENT);
    if (content) push({ type: "text", content });
  });

  // Virtualized documents (e.g. Feishu block editors): collect rendered blocks.
  if (blocks.length < 2) {
    const virtualBlocks = Array.from(
      document.querySelectorAll("[data-block-type][data-record-id]")
    ).slice(0, MAX_BLOCKS);
    virtualBlocks.forEach(node => {
      const content = clean(node.innerText).slice(0, MAX_CONTENT);
      if (content) push({ type: "text", content });
    });
  }

  if (!blocks.length) {
    const content = clean(clone.innerText).slice(0, MAX_CHARS);
    if (content) push({ type: "text", content });
  }

  return {
    title: clean(document.title) || null,
    url: location.href,
    language: document.documentElement.lang || null,
    blocks,
    capturedAt: new Date().toISOString()
  };
}
