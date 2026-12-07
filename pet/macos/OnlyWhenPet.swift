// OnlyWhenPet — Lightweight transparent always-on-top macOS floating companion
// Uses a non-activating NSPanel + transparent WKWebView with native screen-space dragging.
// Build: swiftc -O OnlyWhenPet.swift -framework Cocoa -framework WebKit -o OnlyWhenPet

import Cocoa
import WebKit

final class FloatingPetPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class PetAppDelegate: NSObject, NSApplicationDelegate, WKScriptMessageHandler {
    private var panel: FloatingPetPanel!
    private var webView: WKWebView!
    private let targetURL: URL
    private let authToken: String

    private var dragStartMouse: NSPoint?
    private var dragStartOrigin: NSPoint?

    init(targetURL: URL, authToken: String) {
        self.targetURL = targetURL
        self.authToken = authToken
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        let width: CGFloat = 310
        let height: CGFloat = 310
        let screen = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1440, height: 900)

        let defaults = UserDefaults.standard
        let origin: NSPoint
        if defaults.object(forKey: "petOriginX") != nil && defaults.object(forKey: "petOriginY") != nil {
            origin = NSPoint(
                x: CGFloat(defaults.double(forKey: "petOriginX")),
                y: CGFloat(defaults.double(forKey: "petOriginY"))
            )
        } else {
            origin = NSPoint(x: screen.maxX - width - 24, y: screen.minY + 24)
        }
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
        panel.isMovableByWindowBackground = false
        panel.hidesOnDeactivate = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary]

        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "petBridge")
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

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "petBridge",
              let dict = message.body as? [String: Any],
              let kind = dict["type"] as? String else {
            return
        }
        switch kind {
        case "dragStart":
            dragStartMouse = NSEvent.mouseLocation
            dragStartOrigin = panel.frame.origin
        case "dragMove":
            guard let startMouse = dragStartMouse, let startOrigin = dragStartOrigin else { return }
            let cur = NSEvent.mouseLocation
            let next = NSPoint(
                x: startOrigin.x + (cur.x - startMouse.x),
                y: startOrigin.y + (cur.y - startMouse.y)
            )
            panel.setFrameOrigin(next)
        case "dragEnd":
            dragStartMouse = nil
            dragStartOrigin = nil
            let origin = panel.frame.origin
            UserDefaults.standard.set(Double(origin.x), forKey: "petOriginX")
            UserDefaults.standard.set(Double(origin.y), forKey: "petOriginY")
        default:
            break
        }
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
