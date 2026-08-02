// Reader App — MV3 service worker.
// Permissions: activeTab (user gesture), scripting, contextMenus, nativeMessaging.
// Content is extracted as a text-only structured snapshot in the page, then
// handed to the local app through Native Messaging.

importScripts("content_extract.js");

const NATIVE_HOST = "com.readerapp.native";

// ---------------------------------------------------------------- commands
chrome.runtime.onInstalled.addListener(() => {
  chrome.contextMenus.create({
    id: "read-selection",
    title: "朗读选中文字",
    contexts: ["selection"]
  });
});

chrome.action.onClicked.addListener(tab => {
  readPage(tab);
});

chrome.commands.onCommand.addListener((command, tab) => {
  if (!tab || tab.id === undefined) return;
  if (command === "read-page") readPage(tab);
  if (command === "read-selection") readSelection(tab);
});

chrome.contextMenus.onClicked.addListener((info, tab) => {
  if (info.menuItemId === "read-selection" && tab) {
    readSelection(tab, info.selectionText);
  }
});

// ---------------------------------------------------------------- actions
async function readPage(tab) {
  if (tab.id === undefined) return;
  try {
    const results = await chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: extractSnapshot,
      args: [{ mode: "page" }]
    });
    const snapshot = results && results[0] && results[0].result;
    if (!snapshot || !Array.isArray(snapshot.blocks) || snapshot.blocks.length === 0) {
      console.warn("[reader] 未提取到可朗读内容");
      return;
    }
    await sendToNative({ source: "chromeTab", snapshot });
  } catch (error) {
    console.warn("[reader] 提取失败:", error);
  }
}

async function readSelection(tab, preselectedText) {
  if (tab.id === undefined) return;
  try {
    let text = preselectedText || "";
    let title = null;
    let url = "";
    let language = null;
    if (!text) {
      const results = await chrome.scripting.executeScript({
        target: { tabId: tab.id },
        func: extractSnapshot,
        args: [{ mode: "selection" }]
      });
      const extracted = results && results[0] && results[0].result;
      if (extracted) {
        text = extracted.selectionText || "";
        title = extracted.title || null;
        url = extracted.url || "";
        language = extracted.language || null;
      }
    }
    text = (text || "").trim();
    if (!text) return;
    const snapshot = {
      title,
      url,
      language,
      blocks: [{ type: "text", index: 0, content: text.slice(0, 5000) }],
      capturedAt: new Date().toISOString()
    };
    await sendToNative({ source: "selection", snapshot });
  } catch (error) {
    console.warn("[reader] 选中文字失败:", error);
  }
}

// ------------------------------------------------------------ native bridge
function sendToNative(payload) {
  return new Promise((resolve, reject) => {
    let port;
    try {
      port = chrome.runtime.connectNative(NATIVE_HOST);
    } catch (error) {
      reject(error);
      return;
    }
    const onMessage = message => {
      port.onMessage.removeListener(onMessage);
      port.onDisconnect.removeListener(onDisconnect);
      port.disconnect();
      resolve(message);
    };
    const onDisconnect = () => {
      port.onMessage.removeListener(onMessage);
      port.onDisconnect.removeListener(onDisconnect);
      reject(new Error(chrome.runtime.lastError ? chrome.runtime.lastError.message : "native host 断开"));
    };
    port.onMessage.addListener(onMessage);
    port.onDisconnect.addListener(onDisconnect);
    port.postMessage({
      type: "snapshot",
      version: 1,
      source: payload.source,
      snapshot: payload.snapshot
    });
  });
}
