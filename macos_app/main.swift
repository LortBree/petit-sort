import Cocoa
import Foundation
import WebKit

final class AppDelegate: NSObject, NSApplicationDelegate, WKNavigationDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private let baseURL = URL(string: "http://127.0.0.1:47821")!

    func applicationDidFinishLaunching(_ notification: Notification) {
        if let icon = NSImage(named: "AppIcon") {
            NSApp.applicationIconImage = icon
        }
        setupMenus()
        ensureDaemonRunning()

        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()

        webView = WKWebView(frame: .zero, configuration: config)
        webView.navigationDelegate = self

        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1020, height: 740),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered,
            defer: false
        )
        window.title = "Petit Sort"
        window.backgroundColor = NSColor(red: 0.965, green: 0.953, blue: 0.925, alpha: 1.0)
        window.minSize = NSSize(width: 720, height: 560)
        window.center()
        window.contentView = webView
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)

        loadDashboard()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        return true
    }

    private func readToken() -> String {
        let tokenURL = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent(".local/share/petitsort/api.token")
        return (try? String(contentsOf: tokenURL, encoding: .utf8))?
            .trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    }

    private func isHealthy() -> Bool {
        guard let url = URL(string: "http://127.0.0.1:47821/api/health") else { return false }
        let sem = DispatchSemaphore(value: 0)
        var ok = false
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData, timeoutInterval: 1.0)
        req.httpMethod = "GET"
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            if let http = resp as? HTTPURLResponse, http.statusCode == 200 {
                ok = true
            }
            sem.signal()
        }.resume()
        _ = sem.wait(timeout: .now() + 1.2)
        return ok
    }

    private func ensureDaemonRunning() {
        if isHealthy() { return }
        let fm = FileManager.default
        let home = fm.homeDirectoryForCurrentUser
        let proc = Process()

        let bundledBin = Bundle.main.resourceURL?.appendingPathComponent("server/petitsort-server").path
        let devDir = Bundle.main.object(forInfoDictionaryKey: "PetitSortProjectDir") as? String
        let devPy = devDir.map { URL(fileURLWithPath: $0).appendingPathComponent(".venv/bin/python").path }

        if let bin = bundledBin, fm.isExecutableFile(atPath: bin) {
            let logDir = home.appendingPathComponent(".local/share/petitsort")
            try? fm.createDirectory(at: logDir, withIntermediateDirectories: true)
            let outUrl = logDir.appendingPathComponent("daemon.out.log")
            let errUrl = logDir.appendingPathComponent("daemon.err.log")
            if !fm.fileExists(atPath: outUrl.path) { fm.createFile(atPath: outUrl.path, contents: nil) }
            if !fm.fileExists(atPath: errUrl.path) { fm.createFile(atPath: errUrl.path, contents: nil) }
            proc.executableURL = URL(fileURLWithPath: bin)
            proc.arguments = ["serve"]
            var env = ProcessInfo.processInfo.environment
            let extraPath = "\(home.path)/.local/bin:/usr/local/bin:/usr/bin:/bin"
            env["PATH"] = env["PATH"].map { "\(extraPath):\($0)" } ?? extraPath
            proc.environment = env
            proc.standardInput = FileHandle.nullDevice
            proc.standardOutput = (try? FileHandle(forWritingTo: outUrl)) ?? FileHandle.nullDevice
            proc.standardError = (try? FileHandle(forWritingTo: errUrl)) ?? FileHandle.nullDevice
            do {
                try proc.run()
                let pidUrl = logDir.appendingPathComponent("daemon.pid")
                try? "\(proc.processIdentifier)\n".write(to: pidUrl, atomically: true, encoding: .utf8)
            } catch {
                return
            }
        } else if let dir = devDir, let py = devPy, fm.isExecutableFile(atPath: py) {
            let logDir = home.appendingPathComponent(".local/share/petitsort")
            try? fm.createDirectory(at: logDir, withIntermediateDirectories: true)
            let outUrl = logDir.appendingPathComponent("daemon.out.log")
            let errUrl = logDir.appendingPathComponent("daemon.err.log")
            if !fm.fileExists(atPath: outUrl.path) { fm.createFile(atPath: outUrl.path, contents: nil) }
            if !fm.fileExists(atPath: errUrl.path) { fm.createFile(atPath: errUrl.path, contents: nil) }
            proc.executableURL = URL(fileURLWithPath: py)
            proc.arguments = ["-m", "petitsort", "serve"]
            proc.currentDirectoryURL = URL(fileURLWithPath: dir)
            var env = ProcessInfo.processInfo.environment
            env["PYTHONPATH"] = dir
            let extraPath = "\(home.path)/.local/bin:/usr/local/bin:/usr/bin:/bin"
            env["PATH"] = env["PATH"].map { "\(extraPath):\($0)" } ?? extraPath
            proc.environment = env
            proc.standardInput = FileHandle.nullDevice
            proc.standardOutput = (try? FileHandle(forWritingTo: outUrl)) ?? FileHandle.nullDevice
            proc.standardError = (try? FileHandle(forWritingTo: errUrl)) ?? FileHandle.nullDevice
            do {
                try proc.run()
                let pidUrl = logDir.appendingPathComponent("daemon.pid")
                try? "\(proc.processIdentifier)\n".write(to: pidUrl, atomically: true, encoding: .utf8)
            } catch {
                return
            }
        } else {
            let ctl = home.appendingPathComponent(".local/bin/petitsort-ctl").path
            guard fm.isExecutableFile(atPath: ctl) else { return }
            proc.executableURL = URL(fileURLWithPath: ctl)
            proc.arguments = ["start"]
            try? proc.run()
        }
        for _ in 0..<75 {
            if isHealthy() { break }
            Thread.sleep(forTimeInterval: 0.2)
        }
    }

    private func loadDashboard() {
        let tok = readToken()
        var comps = URLComponents(url: baseURL, resolvingAgainstBaseURL: false)!
        if !tok.isEmpty {
            comps.queryItems = [URLQueryItem(name: "token", value: tok)]
        }
        webView.load(URLRequest(url: comps.url!))
    }

    func webView(
        _ webView: WKWebView,
        decidePolicyFor navigationAction: WKNavigationAction,
        decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
    ) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.cancel)
            return
        }
        if url.scheme == "about" || (url.host == "127.0.0.1" && url.port == 47821) {
            decisionHandler(.allow)
        } else {
            decisionHandler(.cancel)
        }
    }

    @objc private func reloadPage() {
        webView.reload()
    }

    private func setupMenus() {
        let mainMenu = NSMenu()

        let appItem = NSMenuItem()
        mainMenu.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "Quit Petit Sort", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let editItem = NSMenuItem()
        mainMenu.addItem(editItem)
        let editMenu = NSMenu(title: "Edit")
        editMenu.addItem(withTitle: "Cut", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Copy", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Paste", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Select All", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editItem.submenu = editMenu

        let viewItem = NSMenuItem()
        mainMenu.addItem(viewItem)
        let viewMenu = NSMenu(title: "View")
        viewMenu.addItem(withTitle: "Reload", action: #selector(reloadPage), keyEquivalent: "r")
        viewItem.submenu = viewMenu

        NSApp.mainMenu = mainMenu
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let delegate = AppDelegate()
app.delegate = delegate
app.run()
