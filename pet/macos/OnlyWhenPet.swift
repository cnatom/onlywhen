// OnlyWhenPet — Lightweight transparent always-on-top macOS floating companion
// Uses a non-activating NSPanel + transparent WKWebView rendering Codex v1/v2 spritesheets.
// Build: swiftc -O OnlyWhenPet.swift -framework Cocoa -framework WebKit -o OnlyWhenPet

import Cocoa
import WebKit

final class FloatingPetPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class PetAppDelegate: NSObject, NSApplicationDelegate {
    private var panel: FloatingPetPanel!
    private var webView: WKWebView!
    private let targetURL: URL
    private let authToken: String

    init(targetURL: URL, authToken: String) {
        self.targetURL = targetURL
        self.authToken = authToken
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let width: CGFloat = 310
        let height: CGFloat = 310
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)
        let origin = NSPoint(x: screen.maxX - width - 24, y: screen.minY + 24)
        let frame = NSRect(origin: origin, size: NSSize(width: width, height: height))

        panel = FloatingPetPanel(
            contentRect: frame,
            styleMask: [.borderless, .nonactivatingPanel],
            backing: .buffered,
            defer: false
        )
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = false
        panel.level = .floating
        panel.isMovableByWindowBackground = true
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]

        let cfg = WKWebViewConfiguration()
        webView = WKWebView(frame: NSRect(origin: .zero, size: frame.size), configuration: cfg)
        webView.autoresizingMask = [.width, .height]
        webView.setValue(false, forKey: "drawsBackground")

        panel.contentView = webView
        panel.orderFrontRegardless()

        var req = URLRequest(url: targetURL)
        if !authToken.isEmpty {
            req.setValue("Bearer \(authToken)", forHTTPHeaderField: "Authorization")
        }
        webView.load(req)
    }
}

let args = CommandLine.arguments
var urlStr = "http://127.0.0.1:18790/pet"
var token = ""

var i = 1
while i < args.count {
    if args[i] == "--url", i + 1 < args.count {
        urlStr = args[i + 1]
        i += 2
    } else if args[i] == "--token", i + 1 < args.count {
        token = args[i + 1]
        i += 2
    } else {
        i += 1
    }
}

guard let url = URL(string: urlStr) else {
    fputs("Invalid --url: \(urlStr)\n", stderr)
    exit(1)
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = PetAppDelegate(targetURL: url, authToken: token)
app.delegate = delegate
app.run()
