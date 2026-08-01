import AppKit

@main
struct ReaderApp {
    static func main() {
        let app = NSApplication.shared
        app.delegate = AppDelegate()
        app.setActivationPolicy(.regular)
        app.run()
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    var backendProcess: Process?
    var rpcClient: PythonRPCClient?

    func applicationDidFinishLaunching(_ n: Notification) {
        print("[app] Launching...")
        launchBackend()
        DispatchQueue.global().asyncAfter(deadline: .now() + 2) { [weak self] in
            self?.connectRPC()
        }
    }

    func applicationWillTerminate(_ n: Notification) {
        rpcClient?.sendShutdown()
        backendProcess?.terminate()
        backendProcess?.waitUntilExit()
    }

    private func launchBackend() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        p.arguments = ["python3", "-m", "backend.server"]
        p.currentDirectoryURL = URL(fileURLWithPath: NSHomeDirectory() + "/reader-app")
        p.standardOutput = FileHandle.standardOutput
        p.standardError = FileHandle.standardError
        try? p.run()
        backendProcess = p
    }

    private func connectRPC() {
        let c = PythonRPCClient()
        try? c.connect()
        rpcClient = c
    }
}
