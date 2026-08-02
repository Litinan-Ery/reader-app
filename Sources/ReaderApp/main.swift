import AppKit
import SwiftUI

final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow?
    private var model: DocumentSessionController?
    private var keyMonitor: Any?

    func applicationDidFinishLaunching(_ notification: Notification) {
        start()
    }

    func start() {
        guard model == nil else { return }
        if isSmokeTestProcess() { smokeLog("[smoke] application start") }
        let model = DocumentSessionController()
        self.model = model
        installKeyMonitor()
        let window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 648, height: 351),
            styleMask: [.borderless],
            backing: .buffered,
            defer: false
        )
        window.title = "Reader App"
        window.backgroundColor = .clear
        window.isOpaque = false
        window.hasShadow = true
        window.isMovableByWindowBackground = true
        window.minSize = NSSize(width: 648, height: 351)
        window.maxSize = NSSize(width: 648, height: 351)
        window.setFrame(NSRect(x: 0, y: 0, width: 648, height: 351), display: false)
        window.center()
        window.contentView = NSHostingView(rootView: ReaderView(model: model))
        window.makeKeyAndOrderFront(nil)
        self.window = window
        NSApplication.shared.activate(ignoringOtherApps: true)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        true
    }

    func applicationWillTerminate(_ notification: Notification) {
        if let keyMonitor {
            NSEvent.removeMonitor(keyMonitor)
            self.keyMonitor = nil
        }
        model?.shutdown()
    }

    private func installKeyMonitor() {
        guard keyMonitor == nil else { return }
        keyMonitor = NSEvent.addLocalMonitorForEvents(matching: .keyDown) { [weak self] event in
            guard event.keyCode == 53,
                  let model = self?.model,
                  model.showTTSSettings else {
                return event
            }
            model.settings.close()
            model.showTTSSettings = false
            return nil
        }
    }
}

enum ReaderError: Error, LocalizedError {
    case emptyDocument
    case backendUnavailable
    case ttsUnavailable(String)
    case cancelled

    var errorDescription: String? {
        switch self {
        case .emptyDocument: return "文档没有可朗读内容"
        case .backendUnavailable: return "本地朗读服务未启动"
        case .ttsUnavailable(let message): return message
        case .cancelled: return "任务已取消"
        }
    }
}

let application = NSApplication.shared
let applicationDelegate = AppDelegate()
if isSmokeTestProcess() {
    smokeLog("[smoke] main configured")
}
application.delegate = applicationDelegate
application.setActivationPolicy(.regular)
application.finishLaunching()
applicationDelegate.start()
if isSmokeTestProcess() {
    smokeLog("[smoke] finishLaunching returned")
}
withExtendedLifetime(applicationDelegate) {
    application.run()
}
