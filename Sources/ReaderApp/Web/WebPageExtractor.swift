import Darwin
import Foundation
import WebKit

enum WebExtractionError: Error, LocalizedError {
    case invalidURL
    case privateAddress
    case alreadyLoading
    case loadFailed(String)
    case extractionFailed(String)
    case emptyArticle
    case timedOut

    var errorDescription: String? {
        switch self {
        case .invalidURL:
            return "请输入完整的 http 或 https 网页地址"
        case .privateAddress:
            return "公开网页入口不能访问本机或局域网地址"
        case .alreadyLoading:
            return "已有网页正在读取"
        case .loadFailed(let message):
            return "网页加载失败：\(message)"
        case .extractionFailed(let message):
            return "正文提取失败：\(message)"
        case .emptyArticle:
            return "没有从该网页提取到可朗读正文"
        case .timedOut:
            return "网页加载超时"
        }
    }
}

@MainActor
final class WebPageExtractor: NSObject, WKNavigationDelegate {
    private let webView: WKWebView
    private var completion: ((Result<ContentSnapshot, Error>) -> Void)?
    private var timeoutWorkItem: DispatchWorkItem?
    private var requestedURL: URL?

    override init() {
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = .nonPersistent()
        configuration.defaultWebpagePreferences.allowsContentJavaScript = true
        webView = WKWebView(
            frame: CGRect(x: 0, y: 0, width: 1200, height: 12000),
            configuration: configuration
        )
        super.init()
        webView.navigationDelegate = self
    }

    func extract(
        urlText: String,
        completion: @escaping (Result<ContentSnapshot, Error>) -> Void
    ) {
        guard self.completion == nil else {
            completion(.failure(WebExtractionError.alreadyLoading))
            return
        }
        guard let url = Self.normalizedPublicURL(urlText) else {
            completion(.failure(WebExtractionError.invalidURL))
            return
        }
        guard !Self.isPrivateAddress(url.host ?? "") else {
            completion(.failure(WebExtractionError.privateAddress))
            return
        }

        self.completion = completion
        requestedURL = url
        let timeout = DispatchWorkItem { [weak self] in
            self?.finish(.failure(WebExtractionError.timedOut))
        }
        timeoutWorkItem = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 20, execute: timeout)
        webView.load(URLRequest(
            url: url,
            cachePolicy: .reloadIgnoringLocalCacheData,
            timeoutInterval: 15
        ))
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url,
              Self.normalizedPublicURL(url.absoluteString) != nil,
              !Self.isPrivateAddress(url.host ?? "")
        else {
            decisionHandler(.cancel)
            if navigationAction.targetFrame?.isMainFrame != false {
                finish(.failure(WebExtractionError.privateAddress))
            }
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        timeoutWorkItem?.cancel()
        let timeout = DispatchWorkItem { [weak self] in
            self?.finish(.failure(WebExtractionError.timedOut))
        }
        timeoutWorkItem = timeout
        DispatchQueue.main.asyncAfter(deadline: .now() + 36, execute: timeout)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.35) { [weak self] in
            self?.extractRenderedDocument()
        }
    }

    func webView(
        _ webView: WKWebView,
        didFail navigation: WKNavigation!,
        withError error: Error
    ) {
        finish(.failure(WebExtractionError.loadFailed(error.localizedDescription)))
    }

    func webView(
        _ webView: WKWebView,
        didFailProvisionalNavigation navigation: WKNavigation!,
        withError error: Error
    ) {
        finish(.failure(WebExtractionError.loadFailed(error.localizedDescription)))
    }

    private func extractRenderedDocument() {
        let readabilityScript: String
        do {
            readabilityScript = try Self.loadReadabilityJavaScript()
        } catch {
            finish(.failure(WebExtractionError.extractionFailed(
                "缺少 Mozilla Readability：\(error.localizedDescription)"
            )))
            return
        }
        webView.evaluateJavaScript(readabilityScript) { [weak self] _, error in
            guard let self else { return }
            if let error {
                self.finish(.failure(
                    WebExtractionError.extractionFailed(
                        "Readability 加载失败：\(error.localizedDescription)"
                    )
                ))
                return
            }
            self.evaluateExtractedSnapshot()
        }
    }

    private func evaluateExtractedSnapshot() {
        webView.callAsyncJavaScript(
            Self.extractionJavaScript,
            arguments: [:],
            in: nil,
            in: .page
        ) { [weak self] result in
            guard let self else { return }
            let value: Any
            switch result {
            case .success(let extractedValue):
                value = extractedValue
            case .failure(let error):
                self.finish(.failure(
                    WebExtractionError.extractionFailed(error.localizedDescription)
                ))
                return
            }
            guard let json = value as? String, let data = json.data(using: .utf8) else {
                self.finish(.failure(WebExtractionError.extractionFailed("返回格式无效")))
                return
            }
            do {
                let payload = try JSONDecoder().decode(WebExtractionPayload.self, from: data)
                if getenv("READER_WEB_EXTRACTION_SMOKE_TEST") != nil,
                   let diagnostics = payload.diagnostics {
                    print(
                        "[web-smoke] extraction virtual=\(diagnostics.virtualized) "
                        + "initial_blocks=\(diagnostics.initialBlockCount) "
                        + "candidates=\(diagnostics.scrollCandidateCount) "
                        + "steps=\(diagnostics.steps) "
                        + "start_height=\(diagnostics.initialScrollHeight) "
                        + "final_height=\(diagnostics.finalScrollHeight) "
                        + "max_top=\(diagnostics.maximumScrollTop) "
                        + "collected=\(diagnostics.collectedBlockCount) "
                        + "stable_end=\(diagnostics.reachedStableEnd)"
                    )
                    fflush(stdout)
                }
                if payload.scanIncomplete == true {
                    throw WebExtractionError.extractionFailed(
                        "网页正文过长，未能在时限内完整加载，请重试"
                    )
                }
                guard payload.blocks.contains(where: {
                    !$0.spokenText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                }) else {
                    throw WebExtractionError.emptyArticle
                }
                let snapshot = SnapshotBuilder.make(
                    title: payload.title,
                    sourceURL: payload.url ?? self.requestedURL?.absoluteString,
                    language: payload.language ?? "und",
                    blocks: payload.blocks
                )
                self.finish(.success(snapshot))
            } catch {
                self.finish(.failure(error))
            }
        }
    }

    private static func loadReadabilityJavaScript() throws -> String {
        if let bundled = Bundle.main.url(
            forResource: "Readability",
            withExtension: "js"
        ) {
            return try String(contentsOf: bundled, encoding: .utf8)
        }
        let developmentCopy = URL(
            fileURLWithPath: "/Users/hna/reader-app/Resources/Web/Readability.js"
        )
        return try String(contentsOf: developmentCopy, encoding: .utf8)
    }

    private func finish(_ result: Result<ContentSnapshot, Error>) {
        guard let completion else { return }
        timeoutWorkItem?.cancel()
        timeoutWorkItem = nil
        self.completion = nil
        requestedURL = nil
        webView.stopLoading()
        completion(result)
    }

    private static func normalizedPublicURL(_ text: String) -> URL? {
        let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let components = URLComponents(string: trimmed),
              let scheme = components.scheme?.lowercased(),
              scheme == "http" || scheme == "https",
              components.user == nil,
              components.password == nil,
              let host = components.host,
              !host.isEmpty
        else {
            return nil
        }
        return components.url
    }

    private static func isPrivateAddress(_ host: String) -> Bool {
        let normalized = host.lowercased().trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        if normalized == "localhost" || normalized.hasSuffix(".localhost") || normalized.hasSuffix(".local") {
            return true
        }

        var ipv4 = in_addr()
        if inet_pton(AF_INET, normalized, &ipv4) == 1 {
            let value = UInt32(bigEndian: ipv4.s_addr)
            let a = (value >> 24) & 0xff
            let b = (value >> 16) & 0xff
            return a == 0 || a == 10 || a == 127 ||
                (a == 169 && b == 254) ||
                (a == 172 && (16...31).contains(b)) ||
                (a == 192 && b == 168) || a >= 224
        }

        var ipv6 = in6_addr()
        if inet_pton(AF_INET6, normalized, &ipv6) == 1 {
            let bytes = withUnsafeBytes(of: &ipv6) { Array($0) }
            let isLoopback = bytes.dropLast().allSatisfy { $0 == 0 } && bytes.last == 1
            let isUniqueLocal = (bytes[0] & 0xfe) == 0xfc
            let isLinkLocal = bytes[0] == 0xfe && (bytes[1] & 0xc0) == 0x80
            return isLoopback || isUniqueLocal || isLinkLocal
        }
        return false
    }

    private static let extractionJavaScript = #"""
    return await (async () => {
      const clean = value => (value || "").replace(/\s+/g, " ").trim();
      const delay = milliseconds => new Promise(resolve => setTimeout(resolve, milliseconds));
      const maximumBlocks = 5000;
      const maximumCharacters = 1500000;

      const extractStaticDocument = () => {
        let readabilityArticle = null;
        try {
          readabilityArticle = new Readability(document.cloneNode(true), {
            charThreshold: 100,
            maxElemsToParse: 20000,
            keepClasses: false
          }).parse();
        } catch (_) {}

        let root;
        if (readabilityArticle && readabilityArticle.content) {
          root = document.createElement("article");
          root.innerHTML = readabilityArticle.content;
        } else {
          const roots = [
            ...document.querySelectorAll("article"),
            ...document.querySelectorAll("[role='main']"),
            ...document.querySelectorAll("main")
          ].filter((node, index, all) => all.indexOf(node) === index);
          root = roots.sort((a, b) => clean(b.innerText).length - clean(a.innerText).length)[0] || document.body;
        }
        const clone = root.cloneNode(true);
        clone.querySelectorAll([
          "script", "style", "noscript", "template", "svg", "canvas", "video", "audio",
          "nav", "header", "footer", "aside", "form", "button", "input", "textarea", "select",
          "[aria-hidden='true']", "[hidden]", "[role='navigation']", "[role='banner']",
          "[role='contentinfo']", "[role='complementary']", ".advertisement", ".ads", ".ad",
          ".recommend", ".recommendation", ".related", ".comments", ".comment", ".share",
          ".social", ".cookie", ".modal", ".popup"
        ].join(",")).forEach(node => node.remove());

        const blocks = [];
        const seen = new Set();
        let totalCharacters = 0;
        const push = block => {
          if (blocks.length >= maximumBlocks || totalCharacters >= maximumCharacters) return;
          const keyText = clean(block.content || block.alt || (block.items || []).join(" "));
          if (keyText && seen.has(block.type + ":" + keyText)) return;
          if (keyText) seen.add(block.type + ":" + keyText);
          totalCharacters += keyText.length;
          block.index = blocks.length;
          blocks.push(block);
        };

        clone.querySelectorAll("h1,h2,h3,h4,h5,h6,p,blockquote,pre,ul,ol,table,figure,img").forEach(node => {
          const tag = node.tagName.toLowerCase();
          if (/^h[1-6]$/.test(tag)) {
            const content = clean(node.innerText).slice(0, 12000);
            if (content) push({type: "heading", content, level: Number(tag.slice(1))});
            return;
          }
          if (tag === "ul" || tag === "ol") {
            if (node.parentElement?.closest("ul,ol") !== null) return;
            const items = [...node.children]
              .filter(child => child.tagName.toLowerCase() === "li")
              .map(child => clean(child.innerText).slice(0, 4000))
              .filter(Boolean);
            if (items.length) push({type: "list", items, ordered: tag === "ol"});
            return;
          }
          if (tag === "table") {
            const allRows = [...node.querySelectorAll("tr")].slice(0, 200).map(row =>
              [...row.querySelectorAll(":scope > th, :scope > td")].map(cell => clean(cell.innerText).slice(0, 2000))
            ).filter(row => row.some(Boolean));
            if (allRows.length) {
              const headerCells = [...node.querySelectorAll("tr:first-child > th")];
              const hasHeader = headerCells.length > 0;
              const headers = hasHeader ? allRows[0] : allRows[0].map((_, i) => `第${i + 1}列`);
              push({type: "table", headers, rows: hasHeader ? allRows.slice(1) : allRows});
            }
            return;
          }
          if (tag === "figure") {
            const image = node.querySelector("img");
            if (!image) return;
            const alt = clean(node.querySelector("figcaption")?.innerText || image.alt).slice(0, 2000);
            const src = image.currentSrc || image.src || "";
            if (src) push({type: "image", alt, url: src});
            return;
          }
          if (tag === "img") {
            if (node.closest("figure")) return;
            const alt = clean(node.alt).slice(0, 2000);
            const src = node.currentSrc || node.src || "";
            const width = Number(node.getAttribute("width") || 0);
            const height = Number(node.getAttribute("height") || 0);
            if (src && (alt || width >= 120 || height >= 80)) push({type: "image", alt, url: src});
            return;
          }
          if (node.parentElement?.closest("p,blockquote,pre") !== null) return;
          const content = clean(node.innerText).slice(0, 12000);
          if (content) push({type: "text", content});
        });

        if (!blocks.length) {
          const content = clean(clone.innerText).slice(0, maximumCharacters);
          if (content) push({type: "text", content});
        }

        return {
          title: clean(readabilityArticle?.title || document.title) || null,
          url: location.href,
          language: readabilityArticle?.lang || document.documentElement.lang || null,
          blocks,
          scanIncomplete: false,
          diagnostics: {
            virtualized: false,
            initialBlockCount: 0,
            scrollCandidateCount: 0,
            steps: 0,
            initialScrollHeight: 0,
            finalScrollHeight: 0,
            maximumScrollTop: 0,
            collectedBlockCount: blocks.length,
            reachedStableEnd: true
          }
        };
      };

      const extractVirtualDocument = async () => {
        const blockSelector = "[data-block-type][data-record-id]";
        let visibleBlocks = [...document.querySelectorAll(blockSelector)];
        for (let attempt = 0; attempt < 6 && visibleBlocks.length < 2; attempt += 1) {
          await delay(100);
          visibleBlocks = [...document.querySelectorAll(blockSelector)];
        }
        const virtualDocumentShell = document.querySelector(
          "[data-slate-editor], [data-content-editable-root], .docx-in-wiki"
        );
        if (visibleBlocks.length < 2 && virtualDocumentShell) {
          for (let attempt = 0; attempt < 34 && visibleBlocks.length < 2; attempt += 1) {
            await delay(100);
            visibleBlocks = [...document.querySelectorAll(blockSelector)];
          }
        }
        if (visibleBlocks.length < 2) return null;

        const scrollCandidates = [
          document.scrollingElement,
          ...document.querySelectorAll("body *")
        ].filter((node, index, all) =>
          node && all.indexOf(node) === index &&
          node.clientHeight > 100 &&
          node.scrollHeight > node.clientHeight + 200 &&
          visibleBlocks.some(block => node === document.scrollingElement || node.contains(block))
        );
        const scrollTarget = scrollCandidates.sort((a, b) =>
          (b.scrollHeight - b.clientHeight) - (a.scrollHeight - a.clientHeight)
        )[0];
        if (!scrollTarget) return null;

        const collected = new Map();
        let totalCharacters = 0;
        let collectionSequence = 0;
        const collectVisibleBlocks = () => {
          const scrollTargetTop = scrollTarget.getBoundingClientRect().top;
          const nodes = [...scrollTarget.querySelectorAll(blockSelector)].filter(node => {
            const blockType = (node.getAttribute("data-block-type") || "").toLowerCase();
            const isMedia = blockType.includes("image") ||
              blockType.includes("diagram") || blockType.includes("chart");
            return isMedia || node.querySelector(blockSelector) == null;
          });
          for (const node of nodes) {
            if (collected.size >= maximumBlocks || totalCharacters >= maximumCharacters) break;
            const recordID = node.getAttribute("data-record-id") || "";
            if (!recordID || collected.has(recordID)) continue;

            const blockType = (node.getAttribute("data-block-type") || "text").toLowerCase();
            const content = clean(node.innerText).slice(0, 12000);
            const image = node.querySelector("img");
            let block = null;
            if (blockType.includes("image") || blockType.includes("diagram") || blockType.includes("chart")) {
              const alt = clean(image?.alt || content).slice(0, 2000);
              const url = image?.currentSrc || image?.src || "";
              block = {
                type: blockType.includes("chart") || blockType.includes("diagram") ? "chart" : "image",
                alt,
                url
              };
            } else if (blockType.includes("table")) {
              if (content) block = {type: "table", content};
            } else if (blockType.includes("heading") || /^h[1-6]$/i.test(node.tagName)) {
              const matchedLevel = blockType.match(/[1-6]/)?.[0];
              const tagLevel = /^h[1-6]$/i.test(node.tagName) ? node.tagName.slice(1) : null;
              if (content) block = {type: "heading", content, level: Number(matchedLevel || tagLevel || 2)};
            } else if (content) {
              block = {type: "text", content};
            }
            if (!block) continue;

            totalCharacters += clean(block.content || block.alt).length;
            const position = scrollTarget.scrollTop +
              node.getBoundingClientRect().top - scrollTargetTop;
            collected.set(recordID, {
              block,
              position,
              sequence: collectionSequence
            });
            collectionSequence += 1;
          }
        };

        const titleNode = document.querySelector("h1.page-block-content, h1");
        const pageTitle = clean(titleNode?.innerText).slice(0, 12000);
        if (pageTitle) {
          collected.set("__reader_page_title__", {
            block: {
              type: "heading",
              content: pageTitle,
              level: 1
            },
            position: -1,
            sequence: collectionSequence
          });
          collectionSequence += 1;
          totalCharacters += pageTitle.length;
        }

        const originalScrollTop = scrollTarget.scrollTop;
        const initialScrollHeight = scrollTarget.scrollHeight;
        const scanStartedAt = Date.now();
        let stableEndPasses = 0;
        let stableContentPasses = 0;
        let reachedStableEnd = false;
        let steps = 0;
        let maximumScrollTop = 0;
        scrollTarget.scrollTop = 0;
        await delay(100);

        while (steps < 300 && Date.now() - scanStartedAt < 25000) {
          collectVisibleBlocks();
          maximumScrollTop = Math.max(maximumScrollTop, scrollTarget.scrollTop);
          if (collected.size >= maximumBlocks || totalCharacters >= maximumCharacters) break;

          const currentMaximum = Math.max(0, scrollTarget.scrollHeight - scrollTarget.clientHeight);
          const atEnd = scrollTarget.scrollTop >= currentMaximum - 3;
          if (atEnd) {
            const blocksBeforeEndProbe = collected.size;
            if (stableEndPasses < 2) {
              scrollTarget.scrollTop = Math.max(0, currentMaximum - 24);
              await delay(30);
              scrollTarget.scrollTop = currentMaximum;
            }
            await delay(360);
            collectVisibleBlocks();
            const expandedMaximum = Math.max(0, scrollTarget.scrollHeight - scrollTarget.clientHeight);
            if (expandedMaximum <= currentMaximum + 3) {
              stableEndPasses += 1;
              if (collected.size === blocksBeforeEndProbe) {
                stableContentPasses += 1;
              } else {
                stableContentPasses = 0;
              }
            } else {
              stableEndPasses = 0;
              stableContentPasses = 0;
            }
            if (stableEndPasses >= 6) {
              reachedStableEnd = true;
              break;
            }
          } else {
            stableEndPasses = 0;
            stableContentPasses = 0;
          }

          const nextMaximum = Math.max(0, scrollTarget.scrollHeight - scrollTarget.clientHeight);
          const stepSize = Math.max(360, Math.floor(scrollTarget.clientHeight * 0.72));
          const nextTop = Math.min(nextMaximum, scrollTarget.scrollTop + stepSize);
          if (nextTop <= scrollTarget.scrollTop + 1 && nextMaximum > 0) {
            scrollTarget.scrollTop = nextMaximum;
          } else {
            scrollTarget.scrollTop = nextTop;
          }
          await delay(80);
          steps += 1;
        }

        collectVisibleBlocks();
        if (reachedStableEnd) {
          let reconciliationHeight = scrollTarget.scrollHeight;
          let reconciliationComplete = false;
          for (let round = 0; round < 3; round += 1) {
            const reconciliationStep = Math.max(
              360,
              Math.floor(scrollTarget.clientHeight * 0.72)
            );
            scrollTarget.scrollTop = Math.max(
              0,
              scrollTarget.scrollHeight - scrollTarget.clientHeight
            );
            await delay(80);
            collectVisibleBlocks();

            let reverseTop = scrollTarget.scrollTop;
            let reverseSteps = 0;
            while (reverseTop > 0 && reverseSteps < 300) {
              reverseTop = Math.max(0, reverseTop - reconciliationStep);
              scrollTarget.scrollTop = reverseTop;
              await delay(80);
              collectVisibleBlocks();
              reverseSteps += 1;
            }

            let forwardTop = 0;
            let forwardSteps = 0;
            while (forwardSteps < 300) {
              const forwardMaximum = Math.max(
                0,
                scrollTarget.scrollHeight - scrollTarget.clientHeight
              );
              if (forwardTop >= forwardMaximum - 3) break;
              forwardTop = Math.min(
                forwardMaximum,
                forwardTop + reconciliationStep
              );
              scrollTarget.scrollTop = forwardTop;
              await delay(80);
              collectVisibleBlocks();
              forwardSteps += 1;
            }

            const expandedHeight = scrollTarget.scrollHeight;
            if (expandedHeight <= reconciliationHeight + 3) {
              reconciliationComplete = true;
              break;
            }
            reconciliationHeight = expandedHeight;
          }
          reachedStableEnd = reconciliationComplete;
        }
        scrollTarget.scrollTop = originalScrollTop;
        const blocks = [...collected.values()]
          .sort((a, b) => a.position - b.position || a.sequence - b.sequence)
          .map((entry, index) => ({...entry.block, index}));
        if (!blocks.length) return null;
        return {
          title: clean(document.title) || pageTitle || null,
          url: location.href,
          language: document.documentElement.lang || null,
          blocks,
          scanIncomplete: !reachedStableEnd,
          diagnostics: {
            virtualized: true,
            initialBlockCount: visibleBlocks.length,
            scrollCandidateCount: scrollCandidates.length,
            steps,
            initialScrollHeight,
            finalScrollHeight: scrollTarget.scrollHeight,
            maximumScrollTop,
            collectedBlockCount: blocks.length,
            reachedStableEnd
          }
        };
      };

      const virtualDocument = await extractVirtualDocument();
      return JSON.stringify(virtualDocument || extractStaticDocument());
    })();
    """#
}

private struct WebExtractionPayload: Decodable {
    let title: String?
    let url: String?
    let language: String?
    let blocks: [ContentBlock]
    let scanIncomplete: Bool?
    let diagnostics: WebExtractionDiagnostics?
}

private struct WebExtractionDiagnostics: Decodable {
    let virtualized: Bool
    let initialBlockCount: Int
    let scrollCandidateCount: Int
    let steps: Int
    let initialScrollHeight: Int
    let finalScrollHeight: Int
    let maximumScrollTop: Int
    let collectedBlockCount: Int
    let reachedStableEnd: Bool
}
