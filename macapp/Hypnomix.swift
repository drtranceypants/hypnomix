// Hypnomix.app: a window around the local hypnomix app (`hypnomix app`). No network beyond this computer.
// Build: ./build.sh   (needs the Swift compiler from Xcode's command line tools)
import AVFoundation
import Cocoa
import Darwin
import Speech
import WebKit

let explicitPort = Int(ProcessInfo.processInfo.environment["HYPNOMIX_PORT"] ?? "")
var port = explicitPort ?? 8791   // a test copy can run beside the real one; falls back if another app holds 8791
var home: URL { URL(string: "http://127.0.0.1:\(port)/")! }

/// True when nothing is listening on 127.0.0.1:candidate (SO_REUSEADDR intentionally left off).
func isLocalPortFree(_ candidate: Int) -> Bool {
    guard candidate > 0 && candidate <= 65535 else { return false }
    let fd = Darwin.socket(AF_INET, SOCK_STREAM, 0)
    guard fd >= 0 else { return true }
    defer { Darwin.close(fd) }
    var addr = sockaddr_in()
    addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
    addr.sin_family = sa_family_t(AF_INET)
    addr.sin_port = in_port_t(candidate).bigEndian
    addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))
    let rc = withUnsafePointer(to: &addr) { ptr in
        ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sa in
            Darwin.bind(fd, sa, socklen_t(MemoryLayout<sockaddr_in>.size))
        }
    }
    return rc == 0
}

/// The name macOS shows for this app in its privacy lists (CFBundleName: "HypnoDAW" or "HypnoMix").
func bundleBrand() -> String {
    if let n = Bundle.main.object(forInfoDictionaryKey: "CFBundleName") as? String, !n.isEmpty { return n }
    return "HypnoMix"
}

/// Where a privacy switch lives, worded for this macOS: System Settings → Privacy & Security on macOS 13 and later,
/// System Preferences → Security & Privacy → Privacy on macOS 12 Monterey (still supported).
func privacyPanePath(_ item: String) -> String {
    if ProcessInfo.processInfo.isOperatingSystemAtLeast(OperatingSystemVersion(majorVersion: 13, minorVersion: 0, patchVersion: 0)) {
        return "System Settings → Privacy & Security → \(item)"
    }
    return "System Preferences → Security & Privacy → Privacy → \(item)"
}

final class DropWebView: WKWebView {
    var onNativeDrop: (([String]) -> Void)?
    static let dropExts: Set<String> = [
        "ardour", "als", "logicx", "band", "dawproject", "rpp", "ptx", "aaf",
        "mid", "midi",
        "wav", "wave", "bwf", "aif", "aiff", "aifc", "flac", "mp3", "ogg", "oga", "caf", "w64", "rf64",
        "m4a", "m4b", "m4p", "aac", "opus", "wma", "alac", "mp4", "mov", "webm", "amr", "ac3", "wv", "ape", "mpc", "mka"
    ]
    static func supportedPaths(_ urls: [URL]) -> [String] {
        let fm = FileManager.default
        var out: [String] = []
        for u in urls where u.isFileURL {
            if dropExts.contains(u.pathExtension.lowercased()) {
                out.append(u.path)
                continue
            }
            var isDir: ObjCBool = false
            if fm.fileExists(atPath: u.path, isDirectory: &isDir), isDir.boolValue,
               let entries = try? fm.contentsOfDirectory(atPath: u.path),
               entries.contains(where: { $0.lowercased().hasSuffix(".ardour") }) {
                out.append(u.path)
            }
        }
        return out
    }
    override init(frame: CGRect, configuration: WKWebViewConfiguration) {
        super.init(frame: frame, configuration: configuration)
        registerForDraggedTypes([.fileURL])
    }
    required init?(coder: NSCoder) { super.init(coder: coder) }
    /// Audio drops are taken natively only in the DAW view (set in didFinish); on the other pages they reach the
    /// page's own drop zones. Sessions and projects are always taken natively.
    var interceptAudio = true
    static let projectExts: Set<String> = ["ardour", "als", "logicx", "band", "dawproject", "rpp", "ptx", "aaf", "mid", "midi"]
    private func droppedURLs(_ sender: NSDraggingInfo) -> [URL] {
        (sender.draggingPasteboard.readObjects(forClasses: [NSURL.self], options: [.urlReadingFileURLsOnly: true]) as? [URL]) ?? []
    }
    private func interceptedPaths(_ sender: NSDraggingInfo) -> [String] {
        let paths = Self.supportedPaths(droppedURLs(sender))
        if interceptAudio { return paths }
        let hasProject = paths.contains { p in
            let ext = URL(fileURLWithPath: p).pathExtension.lowercased()
            return ext.isEmpty || Self.projectExts.contains(ext)
        }
        return hasProject ? paths : []
    }
    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        interceptedPaths(sender).isEmpty ? super.draggingEntered(sender) : .copy
    }
    override func draggingUpdated(_ sender: NSDraggingInfo) -> NSDragOperation {
        interceptedPaths(sender).isEmpty ? super.draggingUpdated(sender) : .copy
    }
    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let paths = interceptedPaths(sender)
        if !paths.isEmpty {
            onNativeDrop?(paths)
            return true
        }
        return super.performDragOperation(sender)
    }
}

final class ClearDockTileView: NSView {
    override var isOpaque: Bool { false }
    override func draw(_ dirtyRect: NSRect) {
        NSColor.clear.setFill()
        dirtyRect.fill(using: .clear)
    }
}

final class NativeVoiceController {
    private var audioEngine: AVAudioEngine?
    private var request: SFSpeechAudioBufferRecognitionRequest?
    private var task: SFSpeechRecognitionTask?
    private var silenceTimer: Timer?
    private var authHintTimer: Timer?
    private var latestText: String = ""
    private var active: Bool = false
    private var currentSessionId: Int = 0
    private let emit: ([String: Any]) -> Void

    init(emit: @escaping ([String: Any]) -> Void) {
        self.emit = emit
    }

    private func emitEvent(_ payload: [String: Any], sessionId: Int) {
        var out = payload
        if sessionId > 0 { out["sessionId"] = sessionId }
        emit(out)
    }

    func start(lang: String, sessionId: Int = 0) {
        stop(deliver: false)
        let sid = sessionId > 0 ? sessionId : (currentSessionId + 1)
        currentSessionId = sid
        let locale = Locale(identifier: lang.isEmpty ? Locale.current.identifier : lang)
        authHintTimer?.invalidate()
        authHintTimer = Timer.scheduledTimer(withTimeInterval: 2.5, repeats: false) { [weak self] _ in
            guard let self = self, self.currentSessionId == sid, !self.active else { return }
            self.emitEvent([
                "type": "status",
                "text": "Waiting for macOS permission — check behind this window or allow \(bundleBrand()) in \(privacyPanePath("Speech Recognition")).",
            ], sessionId: sid)
        }
        SFSpeechRecognizer.requestAuthorization { [weak self] status in
            DispatchQueue.main.async {
                guard let self = self, self.currentSessionId == sid else { return }
                guard status == .authorized else {
                    self.authHintTimer?.invalidate()
                    self.authHintTimer = nil
                    self.currentSessionId = 0
                    self.emitEvent(["type": "error", "error": "Speech Recognition permission was denied. Allow \(bundleBrand()) in \(privacyPanePath("Speech Recognition"))."], sessionId: sid)
                    return
                }
                AVCaptureDevice.requestAccess(for: .audio) { granted in
                    DispatchQueue.main.async {
                        guard self.currentSessionId == sid else { return }
                        self.authHintTimer?.invalidate()
                        self.authHintTimer = nil
                        guard granted else {
                            self.currentSessionId = 0
                            self.emitEvent(["type": "error", "error": "Microphone permission was denied. Allow \(bundleBrand()) in \(privacyPanePath("Microphone"))."], sessionId: sid)
                            return
                        }
                        self.beginCapture(locale: locale, sessionId: sid)
                    }
                }
            }
        }
    }

    private func beginCapture(locale: Locale, sessionId: Int) {
        guard self.currentSessionId == sessionId else { return }
        guard let recognizer = SFSpeechRecognizer(locale: locale) ?? SFSpeechRecognizer() else {
            currentSessionId = 0
            emitEvent(["type": "error", "error": "Apple Speech Recognition is not available for this language."], sessionId: sessionId)
            return
        }
        guard recognizer.isAvailable else {
            currentSessionId = 0
            emitEvent(["type": "error", "error": "Speech Recognition is temporarily unavailable. Check macOS Dictation settings and try again."], sessionId: sessionId)
            return
        }
        let engine = AVAudioEngine()
        let req = SFSpeechAudioBufferRecognitionRequest()
        req.shouldReportPartialResults = true
        let inputNode = engine.inputNode
        let format = inputNode.outputFormat(forBus: 0)
        guard format.channelCount > 0 && format.sampleRate > 0 else {
            currentSessionId = 0
            emitEvent(["type": "error", "error": "No microphone input device is available."], sessionId: sessionId)
            return
        }
        inputNode.removeTap(onBus: 0)
        inputNode.installTap(onBus: 0, bufferSize: 1024, format: format) { buffer, _ in
            req.append(buffer)
        }
        engine.prepare()
        do {
            try engine.start()
        } catch {
            inputNode.removeTap(onBus: 0)
            currentSessionId = 0
            emitEvent(["type": "error", "error": "Could not start microphone: \(error.localizedDescription)"], sessionId: sessionId)
            return
        }
        self.audioEngine = engine
        self.request = req
        self.latestText = ""
        self.active = true
        self.authHintTimer?.invalidate()
        self.authHintTimer = nil
        self.emitEvent(["type": "ready"], sessionId: sessionId)
        self.resetSilenceTimer(seconds: 8.0, sessionId: sessionId)
        self.task = recognizer.recognitionTask(with: req) { [weak self] result, err in
            DispatchQueue.main.async {
                guard let self = self, self.active, self.currentSessionId == sessionId else { return }
                if let result = result {
                    let txt = result.bestTranscription.formattedString.trimmingCharacters(in: .whitespacesAndNewlines)
                    if !txt.isEmpty {
                        self.latestText = txt
                        self.emitEvent(["type": "partial", "text": txt], sessionId: sessionId)
                        self.resetSilenceTimer(seconds: 1.6, sessionId: sessionId)
                    }
                    if result.isFinal {
                        self.finish(deliver: true)
                        return
                    }
                }
                if let err = err {
                    if !self.latestText.isEmpty {
                        self.finish(deliver: true)
                    } else {
                        let ns = err as NSError
                        if ns.code != 216 && ns.code != 301 {
                            self.emitEvent(["type": "error", "error": err.localizedDescription], sessionId: sessionId)
                        }
                        self.finish(deliver: false)
                    }
                }
            }
        }
    }

    private func resetSilenceTimer(seconds: TimeInterval, sessionId: Int) {
        silenceTimer?.invalidate()
        silenceTimer = Timer.scheduledTimer(withTimeInterval: seconds, repeats: false) { [weak self] _ in
            guard let self = self, self.currentSessionId == sessionId else { return }
            self.finish(deliver: true)
        }
    }

    private func finish(deliver: Bool) {
        let wasActive = active
        let sid = currentSessionId
        let finalStr = latestText
        active = false
        currentSessionId = 0
        silenceTimer?.invalidate()
        silenceTimer = nil
        authHintTimer?.invalidate()
        authHintTimer = nil
        request?.endAudio()
        if let engine = audioEngine {
            engine.inputNode.removeTap(onBus: 0)
            engine.stop()
        }
        task?.cancel()
        audioEngine = nil
        request = nil
        task = nil
        latestText = ""
        guard wasActive else { return }
        if deliver && !finalStr.isEmpty {
            emitEvent(["type": "final", "text": finalStr], sessionId: sid)
        } else {
            emitEvent(["type": "end"], sessionId: sid)
        }
    }

    func stop(deliver: Bool) {
        finish(deliver: deliver)
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSMenuItemValidation, NSMenuDelegate, WKUIDelegate, WKNavigationDelegate, WKScriptMessageHandler {
    var window: NSWindow!
    var pageTitle: NSKeyValueObservation?
    var web: DropWebView!
    var secondaryWindows: [NSWindow] = []
    var secondaryWebs: [DropWebView] = []
    var voice: NativeVoiceController?
    var server: Process?
    var tries = 0
    var quitting = false       // a quit is under way (the question asked, the server being stopped)
    var forceQuit = false      // SIGTERM: the updater's helper (it refused while the session was unsaved), a logout, `kill`
    var terminateReplyPending = false   // applicationShouldTerminate answered .terminateLater and AppKit waits for the reply
    var testDir: String?
    var testTimer: Timer?
    var testErrors: [String] = []
    var testBusy = false
    var pendingOpenPaths: [String] = []   // documents macOS handed over before the page was up (a cold start from Finder)
    var appPageLoaded = false             // the app's own page has finished loading at least once
    var openRedirects = 0                 // DAW-view loads made to hand files over (capped, so a redirect never loops)

    /// Edition-aware product brand: "HypnoDAW" when the DAW engine is bundled (or Info.plist says HypnoDAW), else "HypnoMix".
    lazy var appBrand: String = {
        if let disp = Bundle.main.object(forInfoDictionaryKey: "CFBundleDisplayName") as? String,
           disp == "HypnoDAW" || disp == "HypnoMix" {
            return disp
        }
        if let res = Bundle.main.resourceURL,
           FileManager.default.isExecutableFile(atPath: res.appendingPathComponent("engine/bin/hypnomix-engine").path) {
            return "HypnoDAW"
        }
        return "HypnoMix"
    }()

    func spiralIconURL() -> URL? {
        if let u = Bundle.main.url(forResource: "HypnoMixSpiral", withExtension: "icns") { return u }
        if let res = Bundle.main.resourceURL,
           let files = try? FileManager.default.contentsOfDirectory(at: res, includingPropertiesForKeys: nil),
           let match = files.first(where: { $0.lastPathComponent.lowercased() == "hypnomixspiral.icns" }) {
            return match
        }
        return Bundle.main.url(forResource: "Hypnomix.icns", withExtension: nil)
    }

    func applySpiralAppIcon() {
        guard let iconURL = spiralIconURL(), let iconImg = NSImage(contentsOf: iconURL) else { return }
        iconImg.isTemplate = false
        NSApp.applicationIconImage = iconImg
        let tileSize = NSApp.dockTile.size
        let frame = NSRect(origin: .zero, size: tileSize.width > 0 && tileSize.height > 0 ? tileSize : NSSize(width: 128, height: 128))
        let wrapper = ClearDockTileView(frame: frame)
        wrapper.wantsLayer = false
        let iv = NSImageView(frame: wrapper.bounds)
        iv.wantsLayer = false
        iv.imageFrameStyle = .none
        iv.imageAlignment = .alignCenter
        iv.imageScaling = .scaleProportionallyUpOrDown
        iv.autoresizingMask = [.width, .height]
        iv.image = iconImg
        wrapper.addSubview(iv)
        NSApp.dockTile.contentView = wrapper
        NSApp.dockTile.display()
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        applySpiralAppIcon()
        buildMenu()
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "hxPickPath")
        cfg.userContentController.add(self, name: "hxWindowChrome")
        cfg.userContentController.add(self, name: "hxVoice")
        let macFlagScript = "(function(){ var s=function(){ try{ if(document.documentElement){ document.documentElement.dataset.macApp='1'; document.documentElement.dataset.macVoice='1'; } }catch(e){} }; s(); document.addEventListener('DOMContentLoaded', s); })()"
        cfg.userContentController.addUserScript(WKUserScript(source: macFlagScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        cfg.userContentController.addUserScript(WKUserScript(source: macFlagScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        let env = ProcessInfo.processInfo.environment
        if let td = env["HYPNOMIX_TEST_DIR"], !td.isEmpty {
            testDir = td
            cfg.userContentController.add(self, name: "hxTestLog")
            let hook = """
            (function(){
              var send = function(m){ try { window.webkit.messageHandlers.hxTestLog.postMessage(String(m)); } catch(e){} };
              window.addEventListener('error', function(e){
                if (e && e.message && String(e.message).indexOf('ResizeObserver loop') >= 0) return;
                send('onerror: ' + (e && e.message ? e.message : e) + ' @ ' + (e && e.filename || '') + ':' + (e && e.lineno || 0));
              });
              window.addEventListener('unhandledrejection', function(e){
                send('unhandledrejection: ' + (e && e.reason ? (e.reason.stack || e.reason.message || e.reason) : e));
              });
            })();
            """
            cfg.userContentController.addUserScript(WKUserScript(source: hook, injectionTime: .atDocumentStart, forMainFrameOnly: false))
        }
        web = DropWebView(frame: .zero, configuration: cfg)
        web.onNativeDrop = { [weak self] paths in self?.handleNativeDrop(paths) }
        if #available(macOS 13.3, *), (env["HYPNOMIX_INSPECT"] == "1" || testDir != nil) {
            web.isInspectable = true
        }
        web.uiDelegate = self
        web.navigationDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1040, height: 800),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView], backing: .buffered, defer: false)
        window.title = appBrand
        /* The page's title names the open song: macOS shows it in the Window menu, in the Dock and in Mission Control */
        pageTitle = web.observe(\.title) { [weak self] page, _ in
            guard let self = self else { return }
            self.window.title = (page.title ?? "").isEmpty ? self.appBrand : page.title!
        }
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.contentView = web
        window.center()
        window.setFrameAutosaveName("HypnomixMain")
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        NSApp.dockTile.display()
        message("Starting \(appBrand)…")
        if testDir != nil { startTestBridge() }
        isUp { up in
            if up { self.web.load(self.authorizedRequest(self.startURL)) } else { self.startServer() }
        }
    }

    static func jsonValue(_ value: Any) -> String {
        if let data = try? JSONSerialization.data(withJSONObject: [value]),
           var str = String(data: data, encoding: .utf8), str.count >= 2 {
            str.removeFirst()
            str.removeLast()
            return str
        }
        return "null"
    }

    func windowWillClose(_ notification: Notification) {
        guard let closing = notification.object as? NSWindow else { return }
        if let idx = secondaryWindows.firstIndex(of: closing) {
            secondaryWindows.remove(at: idx)
            if idx < secondaryWebs.count { secondaryWebs.remove(at: idx) }
        }
    }

    func makeWebConfiguration(includeTestHook: Bool = false) -> WKWebViewConfiguration {
        let cfg = WKWebViewConfiguration()
        cfg.userContentController.add(self, name: "hxPickPath")
        cfg.userContentController.add(self, name: "hxWindowChrome")
        cfg.userContentController.add(self, name: "hxVoice")
        let macFlagScript = "(function(){ var s=function(){ try{ if(document.documentElement){ document.documentElement.dataset.macApp='1'; document.documentElement.dataset.macVoice='1'; } }catch(e){} }; s(); document.addEventListener('DOMContentLoaded', s); })()"
        cfg.userContentController.addUserScript(WKUserScript(source: macFlagScript, injectionTime: .atDocumentStart, forMainFrameOnly: true))
        cfg.userContentController.addUserScript(WKUserScript(source: macFlagScript, injectionTime: .atDocumentEnd, forMainFrameOnly: true))
        let env = ProcessInfo.processInfo.environment
        if includeTestHook, let td = env["HYPNOMIX_TEST_DIR"], !td.isEmpty {
            testDir = td
            cfg.userContentController.add(self, name: "hxTestLog")
            let hook = """
            (function(){
              var send = function(m){ try { window.webkit.messageHandlers.hxTestLog.postMessage(String(m)); } catch(e){} };
              window.addEventListener('error', function(e){
                if (e && e.message && String(e.message).indexOf('ResizeObserver loop') >= 0) return;
                send('onerror: ' + (e && e.message ? e.message : e) + ' @ ' + (e && e.filename || '') + ':' + (e && e.lineno || 0));
              });
              window.addEventListener('unhandledrejection', function(e){
                send('unhandledrejection: ' + (e && e.reason ? (e.reason.stack || e.reason.message || e.reason) : e));
              });
            })();
            """
            cfg.userContentController.addUserScript(WKUserScript(source: hook, injectionTime: .atDocumentStart, forMainFrameOnly: false))
        }
        return cfg
    }

    @objc func openSecondWindow() {
        if let existing = secondaryWindows.first {
            existing.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            return
        }
        let cfg = makeWebConfiguration(includeTestHook: false)
        let secondWeb = DropWebView(frame: .zero, configuration: cfg)
        secondWeb.onNativeDrop = { [weak self] paths in self?.handleNativeDrop(paths) }
        let env = ProcessInfo.processInfo.environment
        if #available(macOS 13.3, *), (env["HYPNOMIX_INSPECT"] == "1" || testDir != nil) {
            secondWeb.isInspectable = true
        }
        secondWeb.uiDelegate = self
        secondWeb.navigationDelegate = self
        let win = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1080, height: 760),
            styleMask: [.titled, .closable, .miniaturizable, .resizable, .fullSizeContentView],
            backing: .buffered,
            defer: false
        )
        win.title = "\(appBrand) — Session"
        win.titleVisibility = .hidden
        win.titlebarAppearsTransparent = true
        win.isReleasedWhenClosed = false
        win.delegate = self
        win.contentView = secondWeb
        win.center()
        win.setFrameAutosaveName("HypnoMixSecondWindow")
        if let bg = window?.backgroundColor { win.backgroundColor = bg }
        if let app = window?.appearance { win.appearance = app }
        secondaryWindows.append(win)
        secondaryWebs.append(secondWeb)
        let sessionURL = URL(string: "http://127.0.0.1:\(port)/daw/?view=session&popout=1") ?? home.appendingPathComponent("daw/")
        secondWeb.load(authorizedRequest(sessionURL))
        win.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    func windowDidEnterFullScreen(_ notification: Notification) {
        web?.evaluateJavaScript("try { document.documentElement.dataset.macFullscreen = '1'; } catch(e) {}", completionHandler: nil)
    }
    func windowDidExitFullScreen(_ notification: Notification) {
        web?.evaluateJavaScript("try { delete document.documentElement.dataset.macFullscreen; } catch(e) {}", completionHandler: nil)
    }

    static func parseCssColor(_ raw: String) -> NSColor? {
        let s = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        if s.hasPrefix("#") {
            let hex = String(s.dropFirst())
            var v: UInt64 = 0
            if hex.count == 6, Scanner(string: hex).scanHexInt64(&v) {
                return NSColor(srgbRed: CGFloat((v >> 16) & 0xff) / 255.0,
                               green: CGFloat((v >> 8) & 0xff) / 255.0,
                               blue: CGFloat(v & 0xff) / 255.0, alpha: 1.0)
            }
        } else if s.hasPrefix("rgb") {
            let nums = s.components(separatedBy: CharacterSet(charactersIn: "0123456789.").inverted).compactMap { Double($0) }
            if nums.count >= 3 {
                return NSColor(srgbRed: CGFloat(nums[0]) / 255.0,
                               green: CGFloat(nums[1]) / 255.0,
                               blue: CGFloat(nums[2]) / 255.0, alpha: 1.0)
            }
        }
        return nil
    }

    func userContentController(_ ucc: WKUserContentController, didReceive message: WKScriptMessage) {
        if message.name == "hxTestLog" { testErrors.append(String(describing: message.body)); return }
        if message.name == "hxWindowChrome" {
            let body = message.body as? [String: Any] ?? [:]
            DispatchQueue.main.async {
                if body["openSecondWindow"] as? Bool == true {
                    self.openSecondWindow()
                    return
                }
                if body["drag"] as? Bool == true {
                    if let ev = NSApp.currentEvent {
                        let targetWin = message.webView?.window ?? self.window!
                        targetWin.performDrag(with: ev)
                    }
                    return
                }
                if body["doubleClickTitlebar"] as? Bool == true {
                    let targetWin = message.webView?.window ?? self.window!
                    targetWin.performZoom(nil)
                    return
                }
                if let bg = body["bg"] as? String, let col = Self.parseCssColor(bg) {
                    self.window.backgroundColor = col
                    for w in self.secondaryWindows { w.backgroundColor = col }
                }
                if let isLight = body["light"] as? Bool {
                    let app = NSAppearance(named: isLight ? .aqua : .darkAqua)
                    self.window.appearance = app
                    for w in self.secondaryWindows { w.appearance = app }
                }
            }
            return
        }
        if message.name == "hxVoice" {
            guard message.frameInfo.isMainFrame else { return }
            let body = message.body as? [String: Any] ?? [:]
            let op = (body["op"] as? String) ?? ""
            let lang = (body["lang"] as? String) ?? ""
            let sid = (body["sessionId"] as? Int) ?? (body["sessionId"] as? NSNumber)?.intValue ?? 0
            DispatchQueue.main.async {
                if self.voice == nil {
                    self.voice = NativeVoiceController { [weak self] payload in
                        guard let self = self,
                              let data = try? JSONSerialization.data(withJSONObject: payload),
                              let json = String(data: data, encoding: .utf8) else { return }
                        self.web?.evaluateJavaScript("window.HXVoice && window.HXVoice._onNative(\(json));", completionHandler: nil)
                    }
                }
                if op == "start" { self.voice?.start(lang: lang, sessionId: sid) }
                else if op == "abort" { self.voice?.stop(deliver: false) }
                else { self.voice?.stop(deliver: true) }
            }
            return
        }
        if message.name == "hxPickPath" {
            let body = message.body as? [String: Any] ?? [:]
            let reqId = body["id"] ?? ""
            let mode = (body["mode"] as? String) ?? "open"
            DispatchQueue.main.async { self.openNativePicker(reqId: reqId, mode: mode) }
        }
    }

    func openNativePicker(reqId: Any, mode: String) {
        let panel = NSOpenPanel()
        panel.allowsMultipleSelection = false
        switch mode {
        case "import":
            panel.title = "Choose Project to Import (.als, .logicx, .band, .dawproject, .rpp, .mid)"
            panel.prompt = "Import"
            panel.canChooseFiles = true
            panel.canChooseDirectories = true
            panel.treatsFilePackagesAsDirectories = false
        case "folder", "export_folder":
            panel.title = mode == "export_folder" ? "Choose Export Output Folder" : "Choose Folder"
            panel.prompt = "Choose"
            panel.canChooseFiles = false
            panel.canChooseDirectories = true
            panel.canCreateDirectories = true
        case "audio":
            panel.title = "Choose Audio or MIDI File"
            panel.prompt = "Choose"
            panel.canChooseFiles = true
            panel.canChooseDirectories = false
            panel.treatsFilePackagesAsDirectories = false
        default:
            panel.title = "Open Session or Project (.ardour, .als, .band, .logicx, .rpp, .dawproject, .mid)"
            panel.prompt = "Open"
            panel.canChooseFiles = true
            panel.canChooseDirectories = true
            panel.treatsFilePackagesAsDirectories = false
        }
        let finish: (NSApplication.ModalResponse) -> Void = { resp in
            let idJson = Self.jsonValue(reqId)
            let pathJson = (resp == .OK ? panel.url?.path : nil).map { Self.jsonValue($0) } ?? "null"
            self.web.evaluateJavaScript("window.HX && HX._onNativePickResult && HX._onNativePickResult(\(idJson), \(pathJson))")
        }
        if let win = NSApp.keyWindow ?? self.window {
            panel.beginSheetModal(for: win, completionHandler: finish)
        } else {
            NSApp.activate(ignoringOtherApps: true)
            finish(panel.runModal())
        }
    }

    func handleNativeDrop(_ paths: [String]) {
        guard !paths.isEmpty,
              let data = try? JSONSerialization.data(withJSONObject: paths),
              let pathsJson = String(data: data, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.HX && HX.onNativeFileDrop ? (HX.onNativeFileDrop(\(pathsJson)), true) : false") { ok, _ in
            if (ok as? Bool) == true { self.openRedirects = 0; return }
            guard let first = paths.first else { return }
            let onDaw = self.web.url?.host == "127.0.0.1" && self.web.url?.path.hasPrefix("/daw") == true
            if !self.engineThere {
                let name = URL(fileURLWithPath: first).lastPathComponent
                self.alert("Opening \(name) needs the DAW. Add HypnoDAW from Setup (Help → Guided Setup Wizard…), then open it again.")
                return
            }
            if !onDaw && self.openRedirects < 2 {             // the DAW view takes the files once it has loaded (didFinish)
                self.openRedirects += 1
                self.pendingOpenPaths = paths + self.pendingOpenPaths
                self.web.load(self.authorizedRequest(home.appendingPathComponent("daw/")))
                return
            }
            self.openRedirects = 0
            let ext = URL(fileURLWithPath: first).pathExtension.lowercased()
            let importExts: Set<String> = ["als", "logicx", "band", "dawproject", "rpp", "mid", "midi", "ptx", "ptf", "pts", "aaf"]
            if ext == "ardour" || ext.isEmpty {
                self.sendSession(["op": "open", "path": first])
            } else if importExts.contains(ext) {
                self.sendSession(["op": "import", "path": first, "allow_outside": "0"])
            } else {
                self.alert("The DAW view is not ready yet: drop the file again in a moment.")
            }
        }
    }

    func startTestBridge() {
        testTimer = Timer.scheduledTimer(withTimeInterval: 0.05, repeats: true) { [weak self] _ in
            self?.pollTestCommand()
        }
    }

    func writeTestResult(_ dict: [String: Any]) {
        guard let dir = testDir else { return }
        let tmp = "\(dir)/res.tmp.json"
        let dst = "\(dir)/res.json"
        if let data = try? JSONSerialization.data(withJSONObject: dict, options: []) {
            try? data.write(to: URL(fileURLWithPath: tmp))
            try? FileManager.default.removeItem(atPath: dst)
            try? FileManager.default.moveItem(atPath: tmp, toPath: dst)
        }
        testBusy = false
    }

    func pollTestCommand() {
        guard let dir = testDir, !testBusy else { return }
        let cmdPath = "\(dir)/cmd.json"
        guard FileManager.default.fileExists(atPath: cmdPath),
              let data = try? Data(contentsOf: URL(fileURLWithPath: cmdPath)),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let op = obj["op"] as? String else { return }
        try? FileManager.default.removeItem(atPath: cmdPath)
        testBusy = true
        let id = obj["id"] as? String ?? ""
        switch op {
        case "ping":
            writeTestResult(["id": id, "ok": true, "url": web.url?.absoluteString ?? ""])
        case "errors":
            let errs = testErrors
            if (obj["clear"] as? Bool) == true { testErrors.removeAll() }
            writeTestResult(["id": id, "ok": true, "errors": errs, "url": web.url?.absoluteString ?? ""])
        case "activate":
            window.makeKeyAndOrderFront(nil)
            NSApp.activate(ignoringOtherApps: true)
            writeTestResult(["id": id, "ok": true])
        case "resize":
            let w = (obj["width"] as? NSNumber)?.doubleValue ?? 1440
            let h = (obj["height"] as? NSNumber)?.doubleValue ?? 900
            window.setContentSize(NSSize(width: w, height: h))
            window.center()
            writeTestResult(["id": id, "ok": true, "width": w, "height": h])
        case "navigate":
            let path = obj["path"] as? String ?? "/"
            let trimmed = path.hasPrefix("/") ? String(path.dropFirst()) : path
            let target = URL(string: "http://127.0.0.1:\(port)/\(trimmed)") ?? home
            var req = authorizedRequest(target)
            req.cachePolicy = .reloadIgnoringLocalCacheData
            web.load(req)
            writeTestResult(["id": id, "ok": true, "url": target.absoluteString])
        case "snapshot":
            let outPath = obj["path"] as? String ?? "\(dir)/shot.png"
            web.takeSnapshot(with: nil) { img, err in
                if let err = err {
                    self.writeTestResult(["id": id, "ok": false, "error": err.localizedDescription])
                    return
                }
                guard let img = img,
                      let tiff = img.tiffRepresentation,
                      let rep = NSBitmapImageRep(data: tiff),
                      let png = rep.representation(using: .png, properties: [:]) else {
                    self.writeTestResult(["id": id, "ok": false, "error": "PNG encode failed"])
                    return
                }
                do {
                    try png.write(to: URL(fileURLWithPath: outPath))
                    self.writeTestResult(["id": id, "ok": true, "path": outPath, "width": rep.pixelsWide, "height": rep.pixelsHigh])
                } catch {
                    self.writeTestResult(["id": id, "ok": false, "error": error.localizedDescription])
                }
            }
        case "eval":
            let js = obj["js"] as? String ?? "null"
            web.evaluateJavaScript(js) { val, err in
                if let err = err {
                    self.writeTestResult(["id": id, "ok": false, "error": err.localizedDescription])
                } else {
                    var safe: Any = NSNull()
                    if let v = val {
                        if JSONSerialization.isValidJSONObject(["v": v]) { safe = v }
                        else { safe = String(describing: v) }
                    }
                    self.writeTestResult(["id": id, "ok": true, "value": safe])
                }
            }
        default:
            writeTestResult(["id": id, "ok": false, "error": "unknown op: \(op)"])
        }
    }

    // ---- the server
    // the installer's copy: Python, hypnomix and ffmpeg inside the app (packaging/mac/build_dmg.sh)
    var bundled: String? {
        guard let res = Bundle.main.resourcePath else { return nil }
        let py = "\(res)/python/bin/python3"
        return FileManager.default.isExecutableFile(atPath: py) ? py : nil
    }

    func pythonPath() -> String? {
        if let b = bundled { return b }
        var candidates: [String] = []
        if let saved = UserDefaults.standard.string(forKey: "HypnomixPython") { candidates.append(saved) }
        if let baked = Bundle.main.object(forInfoDictionaryKey: "HypnomixPython") as? String, !baked.isEmpty { candidates.append(baked) }
        let h = NSHomeDirectory()
        candidates += ["\(h)/hypnomix/.venv/bin/python", "\(h)/Documents/hypnomix/.venv/bin/python", "\(h)/Developer/hypnomix/.venv/bin/python"]
        return candidates.first { FileManager.default.isExecutableFile(atPath: $0) }
    }

    func startServer() {
        guard let py = pythonPath() else { askForFolder(); return }
        // If another unrelated app (e.g. a local dev server) already holds 8791 and isUp() returned false,
        // automatically pick the next free loopback port instead of failing startup.
        if explicitPort == nil && !isLocalPortFree(port) {
            for candidate in (port + 1)...(port + 24) {
                if isLocalPortFree(candidate) {
                    port = candidate
                    break
                }
            }
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: py)
        p.arguments = ["-m", "hypnomix.cli", "app", "--no-open", "--port", "\(port)"] + (dawMode ? ["--daw"] : [])
        p.environment = serverEnv()
        p.standardOutput = FileHandle.nullDevice
        p.standardError = FileHandle.nullDevice
        do { try p.run() } catch {
            message("Could not start \(appBrand): \(error.localizedDescription)")
            return
        }
        server = p
        waitForServer()
    }

    // DAW mode, for a TEST build only: a kit placed in Contents/Resources/engine (macapp/build.sh --daw KIT) makes the app
    // open on the DAW view, and the server's supervisor (hypnomix/app/daw.py) finds Contents/Resources/engine/bin/hypnomix-engine
    // by itself. The installer no longer carries the engine: people add HypnoDAW from Setup (hypnomix/app/engine_addon.py),
    // and the Studio tab then appears like any other. This switch is found for one more version, and nothing depends on it.
    // HYPNOMIX_DAW=1 only opens the DAW view first (a developer's switch).
    var dawMode: Bool {
        let env = ProcessInfo.processInfo.environment
        if env["HYPNOMIX_DAW"] == "0" { return false }
        if env["HYPNOMIX_DAW"] == "1" { return true }
        return engineThere
    }

    var startURL: URL { dawMode ? home.appendingPathComponent("daw/") : home }

    func serverEnv() -> [String: String] {
        var env = ProcessInfo.processInfo.environment
        var path = "/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin:/usr/sbin:/sbin")   // ffmpeg, rubberband
        if bundled != nil, let res = Bundle.main.resourcePath {
            path = "\(res)/bin:" + path                   // the bundled ffmpeg first
            env["PYTHONDONTWRITEBYTECODE"] = "1"          // compiled at build time; never write inside the signed app
            env["PYTHONNOUSERSITE"] = "1"                 // the user's own pip packages stay out of it
        }
        env["PATH"] = path
        if let td = env["TMPDIR"], !td.isEmpty {
            var isDir: ObjCBool = false
            if !FileManager.default.fileExists(atPath: td, isDirectory: &isDir) || !isDir.boolValue {
                env["TMPDIR"] = NSTemporaryDirectory()
            }
        }
        // a developer build (macapp/build.sh --daw KIT) runs the checkout's Python, which can't see the kit from where
        // it is: name it. The installer's copy needs nothing (the server finds Contents/Resources/engine by itself).
        let kit = Bundle.main.bundlePath + "/Contents/Resources/engine/bin/hypnomix-engine"
        if bundled == nil, env["HYPNOMIX_ENGINE"] == nil, FileManager.default.isExecutableFile(atPath: kit) { env["HYPNOMIX_ENGINE"] = kit }
        return env
    }

    func tokenValue() -> String? {
        let env = ProcessInfo.processInfo.environment
        let root = env["HYPNOMIX_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? (NSHomeDirectory() + "/.hypnomix")
        let name = port == 8791 ? "app-token" : "app-token-\(port)"
        guard let raw = try? String(contentsOfFile: "\(root)/\(name)", encoding: .utf8) else { return nil }
        let tok = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        return tok.isEmpty ? nil : tok
    }

    func authorizedRequest(_ url: URL) -> URLRequest {
        var req = URLRequest(url: url, cachePolicy: .reloadIgnoringLocalCacheData)
        if let tok = tokenValue() { req.setValue(tok, forHTTPHeaderField: "X-Hypnomix") }
        return req
    }

    func waitForServer() {
        tries += 1
        isUp { up in
            if up { self.web.load(self.authorizedRequest(self.startURL)); return }
            if self.tries > 60 || self.server?.isRunning == false {
                self.message(self.bundled != nil
                    ? "\(self.appBrand) did not start. Quit and open it again; if it still fails, download the installer again from \(self.appBrand == "HypnoDAW" ? "hypnodaw" : "hypnomix").bradfieldenterprises.org."
                    : "\(self.appBrand) did not start. In Terminal, run: hypnomix app   and read what it says.")
                return
            }
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) { self.waitForServer() }
        }
    }

    func isUp(_ done: @escaping (Bool) -> Void) {
        var req = authorizedRequest(home.appendingPathComponent("api/state"))
        req.timeoutInterval = 1
        URLSession.shared.dataTask(with: req) { _, resp, _ in
            let ok = (resp as? HTTPURLResponse)?.statusCode == 200
            DispatchQueue.main.async { done(ok) }
        }.resume()
    }

    func askForFolder() {
        let a = NSAlert()
        a.messageText = "Where is HypnoMix installed?"
        a.informativeText = "Choose the HypnoMix folder (the one you cloned or unzipped, after running the install steps in it)."
        a.addButton(withTitle: "Choose folder…")
        a.addButton(withTitle: "Quit")
        if a.runModal() != .alertFirstButtonReturn { NSApp.terminate(nil); return }
        let panel = NSOpenPanel()
        panel.canChooseDirectories = true
        panel.canChooseFiles = false
        if panel.runModal() == .OK, let dir = panel.url {
            let py = dir.appendingPathComponent(".venv/bin/python").path
            if FileManager.default.isExecutableFile(atPath: py) {
                UserDefaults.standard.set(py, forKey: "HypnomixPython")
                startServer()
                return
            }
            message("No .venv/bin/python in that folder. Run the install steps there first (uv venv && uv pip install -e .).")
        } else { NSApp.terminate(nil) }
    }

    func message(_ text: String) {
        let safe = text.replacingOccurrences(of: "<", with: "&lt;")
        web.loadHTMLString("<body style='font:16px system-ui;padding:40px;color:#555'>\(safe)</body>", baseURL: nil)
    }

    // ---- quitting (⌘Q, closing the window, the Dock's Quit)
    // When the DAW is in use the session in the engine may have changes nobody saved, and stopping the server stops the engine.
    // So: ask the server (GET /api/daw/state "dirty"); if it is, offer Save / Don't Save / Cancel; then stop the server
    // and WAIT for it to exit (it stops the engine first, up to about 15 s) before the app itself quits.
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        let stop = { self.stopServer { self.replyTerminate(true) } }
        let cancel = { self.replyTerminate(false) }
        if forceQuit {                                                         // SIGTERM: no question, stop the server and go
            guard let p = server, p.isRunning, !terminateReplyPending else { return terminateReplyPending ? .terminateCancel : .terminateNow }
            quitting = true; terminateReplyPending = true
            stop(); return .terminateLater
        }
        if quitting { return .terminateCancel }
        guard let p = server, p.isRunning else { return .terminateNow }        // a server this app did not start is left running
        quitting = true
        terminateReplyPending = true
        // HypnoDAW is an add-on, so the engine can be running in any window of this app: ask the server every time.
        // A test build that carries the engine (dawMode) also asks when the server does not answer; an ordinary window does not nag.
        // Every step re-checks forceQuit: a SIGTERM that lands while a question is on screen takes the quit over (forceTerminate).
        serverIsDirty { dirty in
            if self.forceQuit { return }
            if dirty == nil {                                                  // no answer is not "nothing unsaved"
                let go = !self.dawMode || self.askQuitUnchecked()
                if self.forceQuit { return }
                if go { stop() } else { cancel() }
                return
            }
            if dirty == false { stop(); return }
            let answer = self.askToSave()
            if self.forceQuit { return }
            switch answer {
            case .save:
                self.saveSession { error in
                    if self.forceQuit { return }
                    if error == nil { stop(); return }
                    let go = self.askQuitAnyway(error ?? "")
                    if self.forceQuit { return }
                    if go { stop() } else { cancel() }
                }
            case .discard: stop()
            case .cancel: cancel()
            }
        }
        return .terminateLater
    }

    /// Answers a pending .terminateLater once (AppKit ignores or misreads a second answer); false ends the quit attempt.
    func replyTerminate(_ ok: Bool) {
        if !ok { quitting = false }
        guard terminateReplyPending else { return }
        terminateReplyPending = false
        NSApp.reply(toApplicationShouldTerminate: ok)
    }

    /// Closes whatever holds the app in a modal loop: an NSAlert or open panel run with runModal (the quit question
    /// "Save / Don't Save / Cancel" among them) and any sheet on any window. AppKit will not quit while one is up.
    func dismissModalUI() {
        if NSApp.modalWindow != nil {
            NSApp.abortModal()
            // the modal loop only notices the abort when it next wakes: give it an event to wake for
            if let wake = NSEvent.otherEvent(with: .applicationDefined, location: .zero, modifierFlags: [], timestamp: 0,
                                             windowNumber: 0, context: nil, subtype: 0, data1: 0, data2: 0) {
                NSApp.postEvent(wake, atStart: true)
            }
        }
        for w in NSApp.windows {
            var guardCount = 0
            while let sheet = w.attachedSheet, guardCount < 8 {
                w.endSheet(sheet, returnCode: .abort)
                guardCount += 1
            }
        }
    }

    /// SIGTERM (the updater's helper, a logout, `kill`): quit now, whatever is on screen. An earlier ⌘Q may still be
    /// showing "Save the session before quitting?": that question is taken down (no answer is taken from it), the server
    /// is stopped (it stops the engine), and the app ends. Without this the app stayed open behind the question after
    /// its server had gone, and the updater could not swap the app.
    func forceTerminate() {
        if forceQuit { return }                // a second SIGTERM: the first is already ending the app (the deadline below holds)
        forceQuit = true
        quitting = true
        DispatchQueue.global().asyncAfter(deadline: .now() + 35) { exit(0) }   // stopServer kills the server at 25 s; never hang past this
        dismissModalUI()
        voice?.stop(deliver: false)
        stopServer { self.finishForcedQuit(attempt: 0) }
    }

    func finishForcedQuit(attempt: Int) {
        if NSApp.modalWindow != nil || NSApp.windows.contains(where: { $0.attachedSheet != nil }) {
            dismissModalUI()                   // still unwinding: try again shortly
            if attempt < 20 {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.1) { self.finishForcedQuit(attempt: attempt + 1) }
                return
            }
        }
        if terminateReplyPending { replyTerminate(true) } else { NSApp.terminate(nil) }
        DispatchQueue.main.asyncAfter(deadline: .now() + 3) { exit(0) }       // AppKit refused (a modal it would not leave): end anyway
    }

    // ---- documents from Finder (double-click, Open With), the Dock icon and `open -a Hypnomix.app song.ardour`.
    // Without this handler macOS answers "The document could not be opened". The Info.plist names the types
    // (CFBundleDocumentTypes, written by packaging/mac/build_dmg.sh and macapp/build.sh). On a cold start macOS hands
    // the files over before applicationDidFinishLaunching, so they wait in pendingOpenPaths until the page is up.
    func application(_ sender: NSApplication, open urls: [URL]) {
        let fileURLs = urls.filter { $0.isFileURL }
        let paths = DropWebView.supportedPaths(fileURLs)
        let refused = fileURLs.filter { !paths.contains($0.path) }.map { $0.lastPathComponent }
        if !refused.isEmpty {
            DispatchQueue.main.async {
                self.alert("\(self.appBrand) can't open \(refused.joined(separator: ", ")). It opens sessions (.ardour), projects from other DAWs, MIDI and audio files.")
            }
        }
        guard !paths.isEmpty else { return }
        pendingOpenPaths.append(contentsOf: paths)
        flushOpenPaths()
    }

    /// Hand the waiting documents to the page once it is up (the same path as a drop on the window).
    func flushOpenPaths() {
        guard appPageLoaded, web != nil, !quitting, !pendingOpenPaths.isEmpty else { return }
        let paths = pendingOpenPaths
        pendingOpenPaths.removeAll()
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        handleNativeDrop(paths)
    }

    func applicationWillTerminate(_ note: Notification) { voice?.stop(deliver: false); server?.terminate() }
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag { window?.makeKeyAndOrderFront(nil) }
        return true
    }

    /// Ends the server this app started and calls `done` on the main queue once it has exited (after 25 s it is killed).
    func stopServer(_ done: @escaping () -> Void) {
        // always answered later on the main queue: applicationShouldTerminate must return .terminateLater before the reply
        guard let p = server, p.isRunning else { DispatchQueue.main.async { done() }; return }
        p.terminate()
        DispatchQueue.global().async {
            let end = Date().addingTimeInterval(25)
            while p.isRunning && Date() < end { Thread.sleep(forTimeInterval: 0.1) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
            DispatchQueue.main.async { done() }
        }
    }

    /// true / false as the server says; nil when it could not be asked (timeout, connection error, not a 200 with a "dirty" answer).
    func serverIsDirty(_ done: @escaping (Bool?) -> Void) {
        var req = authorizedRequest(home.appendingPathComponent("api/daw/state"))
        req.timeoutInterval = 3
        URLSession.shared.dataTask(with: req) { data, resp, _ in
            var dirty: Bool? = nil
            if (resp as? HTTPURLResponse)?.statusCode == 200, let d = data,
               let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] { dirty = j["dirty"] as? Bool }
            DispatchQueue.main.async { done(dirty) }
        }.resume()
    }

    enum SaveAnswer { case save, discard, cancel }

    func askToSave() -> SaveAnswer {
        let a = NSAlert()
        a.messageText = "Save the session before quitting?"
        a.informativeText = "It has changes that are not saved. If you don't save, they are lost."
        a.addButton(withTitle: "Save")
        a.addButton(withTitle: "Cancel")
        a.addButton(withTitle: "Don't Save")
        switch a.runModal() {
        case .alertFirstButtonReturn: return .save
        case .alertThirdButtonReturn: return .discard
        default: return .cancel
        }
    }

    func askQuitUnchecked() -> Bool {
        let a = NSAlert()
        a.messageText = "Could not check for unsaved changes"
        a.informativeText = "The session did not answer. If it has changes that are not saved, quitting now loses them."
        a.addButton(withTitle: "Don't Quit")
        a.addButton(withTitle: "Quit Anyway")
        return a.runModal() == .alertSecondButtonReturn
    }

    func askQuitAnyway(_ why: String) -> Bool {
        let a = NSAlert()
        a.messageText = "The session could not be saved"
        a.informativeText = "\(why)\n\nQuit anyway and lose the unsaved changes?"
        a.addButton(withTitle: "Don't Quit")
        a.addButton(withTitle: "Quit Without Saving")
        return a.runModal() == .alertSecondButtonReturn
    }

    /// POST /api/daw/save with the page's own token (the page holds it: HX_TOKEN in the DAW view, TOKEN in the other pages).
    /// `done` gets nil when the server answered ok and the session is clean, otherwise the reason in words.
    func saveSession(_ done: @escaping (String?) -> Void) {
        web.evaluateJavaScript("typeof HX_TOKEN !== 'undefined' ? HX_TOKEN : (typeof TOKEN !== 'undefined' ? TOKEN : '')") { tok, _ in
            guard let token = tok as? String, !token.isEmpty else { done("The window does not hold the page's key right now."); return }
            var req = URLRequest(url: home.appendingPathComponent("api/daw/save"))
            req.httpMethod = "POST"
            req.timeoutInterval = 60
            req.setValue(token, forHTTPHeaderField: "X-Hypnomix")
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = Data("{}".utf8)
            URLSession.shared.dataTask(with: req) { data, resp, err in
                var why: String? = "No answer from the engine."
                if let err = err { why = err.localizedDescription }
                else if let d = data, let j = try? JSONSerialization.jsonObject(with: d) as? [String: Any] {
                    if (resp as? HTTPURLResponse)?.statusCode == 200, (j["dirty"] as? Bool) == false { why = nil }
                    else { why = (j["error"] as? String) ?? "The engine did not confirm the save." }
                }
                DispatchQueue.main.async { done(why) }
            }.resume()
        }
    }

    // ---- the page's alert() and confirm()
    func webView(_ w: WKWebView, runJavaScriptAlertPanelWithMessage msg: String, initiatedByFrame f: WKFrameInfo, completionHandler done: @escaping () -> Void) {
        let a = NSAlert(); a.messageText = msg; a.runModal(); done()
    }
    func webView(_ w: WKWebView, runJavaScriptConfirmPanelWithMessage msg: String, initiatedByFrame f: WKFrameInfo, completionHandler done: @escaping (Bool) -> Void) {
        let a = NSAlert(); a.messageText = msg
        a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        done(a.runModal() == .alertFirstButtonReturn)
    }
    func webView(_ w: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame f: WKFrameInfo, completionHandler done: @escaping (String?) -> Void) {
        let a = NSAlert(); a.messageText = prompt
        a.addButton(withTitle: "OK"); a.addButton(withTitle: "Cancel")
        let field = NSTextField(frame: NSRect(x: 0, y: 0, width: 300, height: 24))
        field.stringValue = defaultText ?? ""
        a.accessoryView = field
        a.window.initialFirstResponder = field
        field.selectText(nil)
        done(a.runModal() == .alertFirstButtonReturn ? field.stringValue : nil)
    }
    // links with target=_blank (the setup's "get a key" links): the browser, not a new window
    func webView(_ w: WKWebView, createWebViewWith c: WKWebViewConfiguration, for action: WKNavigationAction, windowFeatures f: WKWindowFeatures) -> WKWebView? {
        if let u = action.request.url { NSWorkspace.shared.open(u) }
        return nil
    }
    // links that leave the app open in the browser
    func webView(_ w: WKWebView, decidePolicyFor action: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        if let u = action.request.url, let host = u.host, host != "127.0.0.1", action.navigationType == .linkActivated {
            NSWorkspace.shared.open(u); decisionHandler(.cancel); return
        }
        decisionHandler(.allow)
    }

    @objc func reload() { web.reload() }

    // ---- File → New Session… / Open Session… (DAW mode): a file panel here, then the DAW view asks the app's
    // supervisor (POST /api/daw/new or /api/daw/open, with the page's own token) through HX.menuSession
    var pendingSession: [String: String]?
    var pendingMenuSelector: String?
    var recentSessionsMenu: NSMenu?
    var recoverySessionsMenu: NSMenu?

    /// HypnoDAW is there: added from Setup (<HypnoMix home>/engine/<version>/bin/hypnomix-engine), or inside a test build.
    /// Looked up each time the File menu opens, so the items come alive as soon as the add-on is in, with no restart.
    var engineThere: Bool {
        let fm = FileManager.default
        let kit = Bundle.main.bundlePath + "/Contents/Resources/engine/bin/hypnomix-engine"
        if fm.isExecutableFile(atPath: kit) { return true }
        let env = ProcessInfo.processInfo.environment
        if let custom = env["HYPNOMIX_ENGINE"], !custom.isEmpty, fm.isExecutableFile(atPath: custom) { return true }
        let root = (env["HYPNOMIX_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? NSHomeDirectory() + "/.hypnomix") + "/engine"
        for v in (try? fm.contentsOfDirectory(atPath: root)) ?? [] where fm.isExecutableFile(atPath: "\(root)/\(v)/bin/hypnomix-engine") { return true }
        return false
    }

    func validateMenuItem(_ item: NSMenuItem) -> Bool {
        if item.action == #selector(newSession) || item.action == #selector(openSession) || item.action == #selector(importProject) || item.action == #selector(openRecentItem(_:)) || item.action == #selector(openRecoveryItem(_:)) { return engineThere }
        return true                                            // (run in the DAW view, which is there only with the engine)
    }

    private func format12hDate(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        if Calendar.current.isDateInToday(date) {
            f.dateFormat = "h:mm a"
        } else {
            f.dateFormat = "MMM d, h:mm a"
        }
        return f.string(from: date)
    }

    private func hypnoSessionScanRoots() -> [URL] {
        let fm = FileManager.default
        let env = ProcessInfo.processInfo.environment
        var roots: [URL] = []
        if let music = fm.urls(for: .musicDirectory, in: .userDomainMask).first {
            roots.append(music.appendingPathComponent("HypnoMix", isDirectory: true))
        }
        let hmHome = env["HYPNOMIX_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? (NSHomeDirectory() + "/.hypnomix")
        roots.append(URL(fileURLWithPath: hmHome + "/sessions", isDirectory: true))
        return roots
    }

    private func readDawJsonConf() -> [String: Any] {
        let env = ProcessInfo.processInfo.environment
        let hmHome = env["HYPNOMIX_HOME"].flatMap { $0.isEmpty ? nil : $0 } ?? (NSHomeDirectory() + "/.hypnomix")
        let p = hmHome + "/daw.json"
        guard let data = try? Data(contentsOf: URL(fileURLWithPath: p)),
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return [:] }
        return obj
    }

    func menuNeedsUpdate(_ menu: NSMenu) {
        if menu === recentSessionsMenu {
            populateRecentMenu(menu)
        } else if menu === recoverySessionsMenu {
            populateRecoveryMenu(menu)
        }
    }

    private func isAutosaveOrBackupName(_ lowerName: String) -> Bool {
        return lowerName.hasSuffix(".bak")
            || lowerName.hasSuffix(".pending")
            || lowerName.hasSuffix(".tmp")
            || lowerName.hasSuffix(".autosave.ardour")
            || lowerName.hasSuffix(".pre-recover.ardour")
            || lowerName.hasSuffix(".bak.ardour")
    }

    private func stripCISuffix(_ s: String, _ suffix: String) -> String {
        if s.lowercased().hasSuffix(suffix.lowercased()) {
            return String(s.dropLast(suffix.count))
        }
        return s
    }

    private func populateRecentMenu(_ menu: NSMenu) {
        menu.removeAllItems()
        let fm = FileManager.default
        struct Entry { let path: String; let name: String; let ts: TimeInterval }
        var byPath: [String: Entry] = [:]
        let conf = readDawJsonConf()
        if let rec = conf["recent"] as? [[String: Any]] {
            for item in rec {
                guard let path = item["path"] as? String, fm.fileExists(atPath: path) else { continue }
                let u = URL(fileURLWithPath: path).resolvingSymlinksInPath()
                let lname = u.lastPathComponent.lowercased()
                if isAutosaveOrBackupName(lname) { continue }
                let opened = (item["opened_at"] as? Double) ?? 0
                let attrs = try? fm.attributesOfItem(atPath: u.path)
                let mtime = (attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
                let name = (item["name"] as? String).flatMap { $0.isEmpty ? nil : $0 } ?? u.deletingPathExtension().lastPathComponent
                byPath[u.path] = Entry(path: u.path, name: name, ts: max(opened, mtime))
            }
        }
        if let last = conf["last"] as? String, fm.fileExists(atPath: last) {
            let u = URL(fileURLWithPath: last).resolvingSymlinksInPath()
            if byPath[u.path] == nil {
                let attrs = try? fm.attributesOfItem(atPath: u.path)
                let mtime = (attrs?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
                byPath[u.path] = Entry(path: u.path, name: u.deletingPathExtension().lastPathComponent, ts: max(0.1, mtime))
            }
        }
        func scan(_ dir: URL, depth: Int) {
            guard depth <= 2, let kids = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.isDirectoryKey, .contentModificationDateKey], options: [.skipsHiddenFiles]) else { return }
            var ardours: [(URL, TimeInterval)] = []
            var subdirs: [URL] = []
            let skip = Set(["backup", "peaks", "interchange", "export", "dead", "auto_scenes"])
            for k in kids {
                let rv = try? k.resourceValues(forKeys: [.isDirectoryKey, .contentModificationDateKey])
                if rv?.isDirectory == true {
                    if !skip.contains(k.lastPathComponent.lowercased()) { subdirs.append(k) }
                } else if k.pathExtension.lowercased() == "ardour" && !isAutosaveOrBackupName(k.lastPathComponent.lowercased()) {
                    let mt = rv?.contentModificationDate?.timeIntervalSince1970 ?? 0
                    ardours.append((k, mt))
                }
            }
            if !ardours.isEmpty {
                let primary = ardours.first(where: { $0.0.deletingPathExtension().lastPathComponent == dir.lastPathComponent })
                    ?? ardours.sorted(by: { $0.1 > $1.1 }).first!
                let rp = primary.0.resolvingSymlinksInPath().path
                if let existing = byPath[rp] {
                    byPath[rp] = Entry(path: rp, name: existing.name, ts: max(existing.ts, primary.1))
                } else {
                    byPath[rp] = Entry(path: rp, name: primary.0.deletingPathExtension().lastPathComponent, ts: primary.1)
                }
            }
            for sd in subdirs { scan(sd, depth: depth + 1) }
        }
        for root in hypnoSessionScanRoots() { scan(root, depth: 0) }
        let sorted = byPath.values.sorted { $0.ts > $1.ts }.prefix(12)
        if sorted.isEmpty {
            let empty = NSMenuItem(title: "No Recent Sessions in ~/Music/HypnoMix", action: nil, keyEquivalent: "")
            empty.isEnabled = false
            menu.addItem(empty)
            return
        }
        for e in sorted {
            let tStr = e.ts > 1 ? "  —  " + format12hDate(Date(timeIntervalSince1970: e.ts)) : ""
            let mi = NSMenuItem(title: e.name + tStr, action: #selector(openRecentItem(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = e.path
            mi.toolTip = e.path
            menu.addItem(mi)
        }
    }

    private func populateRecoveryMenu(_ menu: NSMenu) {
        menu.removeAllItems()
        let fm = FileManager.default
        struct RecItem { let path: String; let name: String; let kind: String; let badge: String; let ts: TimeInterval }
        var found: [String: RecItem] = [:]
        func scan(_ dir: URL, depth: Int) {
            guard depth <= 2, let kids = try? fm.contentsOfDirectory(at: dir, includingPropertiesForKeys: [.isDirectoryKey, .contentModificationDateKey], options: [.skipsHiddenFiles]) else { return }
            var ardours: [(URL, TimeInterval)] = []
            var subdirs: [URL] = []
            let skip = Set(["backup", "peaks", "interchange", "export", "dead", "auto_scenes"])
            for k in kids {
                let rv = try? k.resourceValues(forKeys: [.isDirectoryKey, .contentModificationDateKey])
                let lname = k.lastPathComponent.lowercased()
                let mt = rv?.contentModificationDate?.timeIntervalSince1970 ?? 0
                if rv?.isDirectory == true {
                    if !skip.contains(lname) { subdirs.append(k) }
                } else if lname.hasSuffix(".pending") {
                    let rp = k.resolvingSymlinksInPath().path
                    let base = stripCISuffix(stripCISuffix(k.lastPathComponent, ".pending"), ".ardour")
                    found[rp] = RecItem(path: rp, name: base.isEmpty ? dir.lastPathComponent : base, kind: "recovery", badge: "Crash Recovery", ts: mt)
                } else if lname.hasSuffix(".ardour.bak") || lname.hasSuffix(".autosave.ardour") {
                    let rp = k.resolvingSymlinksInPath().path
                    let base = stripCISuffix(stripCISuffix(k.lastPathComponent, ".ardour.bak"), ".autosave.ardour")
                    found[rp] = RecItem(path: rp, name: base.isEmpty ? dir.lastPathComponent : base, kind: "autosave", badge: "Autosave", ts: mt)
                } else if lname.hasSuffix(".ardour") && !isAutosaveOrBackupName(lname) {
                    ardours.append((k, mt))
                }
            }
            if ardours.count > 1 {
                for (a, mt) in ardours where a.deletingPathExtension().lastPathComponent != dir.lastPathComponent {
                    let rp = a.resolvingSymlinksInPath().path
                    found[rp] = RecItem(path: rp, name: a.deletingPathExtension().lastPathComponent, kind: "snapshot", badge: "Snapshot", ts: mt)
                }
            }
            for sd in subdirs { scan(sd, depth: depth + 1) }
        }
        for root in hypnoSessionScanRoots() { scan(root, depth: 0) }
        let sorted = found.values.sorted {
            let p0 = $0.kind == "recovery" ? 1 : 0
            let p1 = $1.kind == "recovery" ? 1 : 0
            if p0 != p1 { return p0 > p1 }
            return $0.ts > $1.ts
        }.prefix(12)
        if sorted.isEmpty {
            let empty = NSMenuItem(title: "No Autosaved or Recovery Sessions Found", action: nil, keyEquivalent: "")
            empty.isEnabled = false
            menu.addItem(empty)
            return
        }
        for item in sorted {
            let tStr = item.ts > 1 ? "  —  " + format12hDate(Date(timeIntervalSince1970: item.ts)) : ""
            let mi = NSMenuItem(title: "[\(item.badge)] \(item.name)\(tStr)", action: #selector(openRecoveryItem(_:)), keyEquivalent: "")
            mi.target = self
            mi.representedObject = ["path": item.path, "kind": item.kind]
            mi.toolTip = item.path
            menu.addItem(mi)
        }
    }

    @objc func openRecentItem(_ sender: NSMenuItem) {
        guard let path = sender.representedObject as? String, !path.isEmpty else { return }
        sendSession(["op": "open", "path": path])
    }

    @objc func openRecoveryItem(_ sender: NSMenuItem) {
        guard let info = sender.representedObject as? [String: String], let path = info["path"], !path.isEmpty else { return }
        sendSession(["op": "recover", "path": path, "kind": info["kind"] ?? ""])
    }

    @objc func newSession() {
        let panel = NSSavePanel()
        panel.title = "New Session"
        panel.message = "Name the new session. HypnoMix makes a folder of that name here, with the session inside it."
        panel.prompt = "Create"
        panel.nameFieldStringValue = "New Song"
        panel.canCreateDirectories = true
        panel.directoryURL = FileManager.default.urls(for: .musicDirectory, in: .userDomainMask).first
        guard panel.runModal() == .OK, let url = panel.url else { return }
        sendSession(["op": "new", "folder": url.deletingLastPathComponent().path, "name": url.lastPathComponent])
    }

    @objc func openSession() {
        let panel = NSOpenPanel()
        panel.title = "Open Session"
        panel.message = "Choose a session (.ardour or folder) or a project to import (.als, .band, .logicx, .rpp, .dawproject, .mid)."
        panel.prompt = "Open"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.treatsFilePackagesAsDirectories = false
        panel.allowsMultipleSelection = false
        guard panel.runModal() == .OK, let url = panel.url else { return }
        sendSession(["op": "open", "path": url.path])
    }

    // File → Import Project…: a project from another DAW becomes a NEW session beside it (the DAW view runs the
    // import through POST /api/daw/import and offers to open the result). A .logicx/.band project is a package: allowed whole.
    @objc func importProject() {
        let panel = NSOpenPanel()
        panel.title = "Import Project"
        panel.message = "Choose a project from another DAW: a .als set, a .band project package, a .logicx project, a .dawproject file, a .rpp project, or a .mid file (.ptx/.aaf with the HypnoDAW add-on). It is only read."
        panel.prompt = "Import"
        panel.canChooseFiles = true
        panel.canChooseDirectories = true
        panel.treatsFilePackagesAsDirectories = false
        panel.allowsMultipleSelection = false
        let outside = NSButton(checkboxWithTitle: "Also copy audio from outside the project", target: nil, action: nil)
        outside.state = .off
        panel.accessoryView = outside
        panel.isAccessoryViewDisclosed = true
        guard panel.runModal() == .OK, let url = panel.url else { return }
        sendSession(["op": "import", "path": url.path, "allow_outside": outside.state == .on ? "1" : "0"])
    }

    func sendSession(_ req: [String: String]) {
        if web.url?.host == "127.0.0.1", web.url?.path.hasPrefix("/daw") == true { callMenu(req); return }
        pendingSession = req                                   // another page (or still starting): the DAW view first
        web.load(authorizedRequest(home.appendingPathComponent("daw/")))
    }

    func callMenu(_ req: [String: String]) {
        guard let data = try? JSONSerialization.data(withJSONObject: req), let json = String(data: data, encoding: .utf8) else { return }
        web.evaluateJavaScript("window.HX && HX.menuSession ? (HX.menuSession(\(json)), true) : false") { ok, _ in
            if (ok as? Bool) != true { self.alert("The DAW view is not ready yet: try again in a moment.") }
        }
    }

    func webView(_ w: WKWebView, didFinish nav: WKNavigation!) {
        (w as? DropWebView)?.interceptAudio = w.url?.host != "127.0.0.1" || w.url?.path.hasPrefix("/daw") == true
        if w === web, w.url?.host == "127.0.0.1" {
            appPageLoaded = true
            if !pendingOpenPaths.isEmpty {
                DispatchQueue.main.asyncAfter(deadline: .now() + 0.6) { self.flushOpenPaths() }   // its scripts set HX up first
            }
        }
        if let req = pendingSession, w.url?.path.hasPrefix("/daw") == true {
            pendingSession = nil
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.callMenu(req) }   // its scripts set HX up first
        }
        if let sel = pendingMenuSelector, w.url?.path.hasPrefix("/daw") == true {
            pendingMenuSelector = nil
            DispatchQueue.main.asyncAfter(deadline: .now() + 0.5) { self.execMenuSelector(sel) }
        }
    }

    /// Fire a Studio DOM menu item (even when hidden in .appbar on macOS) or navigate to a top-level HypnoMix tab.
    func execMenuSelector(_ target: String) {
        if target.hasPrefix("nav:") {
            let path = String(target.dropFirst(4))
            let jPath = Self.jsonValue(path)
            let js = """
            (function() {
              var p = \(jPath);
              var a = document.querySelector('#appNav a[href="' + p + '"]');
              if (a) { a.click(); return true; }
              if (window.HX && typeof window.HX.openAppOverlay === 'function' && p.indexOf('/#') === 0) {
                window.HX.openAppOverlay(p.slice(2));
                return true;
              }
              window.location.href = p;
              return true;
            })()
            """
            web.evaluateJavaScript(js, completionHandler: nil)
            return
        }
        let jSel = Self.jsonValue(target)
        let js = """
        (function() {
          var sel = \(jSel);
          if (window.HX && typeof window.HX.triggerNativeMenu === 'function') {
            return window.HX.triggerNativeMenu(sel);
          }
          var el = document.querySelector(sel);
          if (!el || el.disabled) return false;
          el.click();
          return true;
        })()
        """
        web.evaluateJavaScript(js, completionHandler: nil)
    }

    @objc func runMenuAction(_ sender: NSMenuItem) {
        guard let target = sender.representedObject as? String, !target.isEmpty else { return }
        if target.hasPrefix("nav:") {
            execMenuSelector(target)
            return
        }
        if web.url?.host == "127.0.0.1", web.url?.path.hasPrefix("/daw") == true {
            execMenuSelector(target)
            return
        }
        pendingMenuSelector = target
        web.load(authorizedRequest(home.appendingPathComponent("daw/")))
    }

    func alert(_ text: String) { let a = NSAlert(); a.messageText = text; a.runModal() }

    // Route Edit menu shortcuts (⌘C/⌘X/⌘V/⌘A/⌘Z/⇧⌘Z) to Studio when not typing or selecting page text,
    // because AppKit/WKWebView otherwise disables Copy/Cut on Canvas clips and swallows keydown before JS sees it.
    func dispatchEdit(_ op: String, native: Selector) {
        let js = """
        (function() {
          var el = document.activeElement;
          var typing = !!(el && (/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName) || el.isContentEditable));
          if (typing) return 'native';
          var op = '\(op)';
          if (op === 'copy' || op === 'cut') {
            var sel = window.getSelection && window.getSelection();
            if (sel && !sel.isCollapsed && String(sel).length > 0) return 'native';
          }
          if (window.HX && typeof window.HX.menuEdit === 'function' && window.HX.menuEdit(op)) return 'handled';
          return 'native';
        })()
        """
        web.evaluateJavaScript(js) { res, _ in
            if (res as? String) != "handled" {
                NSApp.sendAction(native, to: self.web, from: nil)
            }
        }
    }

    @objc func editUndo() { dispatchEdit("undo", native: Selector(("undo:"))) }
    @objc func editRedo() { dispatchEdit("redo", native: Selector(("redo:"))) }
    @objc func editCut() { dispatchEdit("cut", native: #selector(NSText.cut(_:))) }
    @objc func editCopy() { dispatchEdit("copy", native: #selector(NSText.copy(_:))) }
    @objc func editPaste() { dispatchEdit("paste", native: #selector(NSText.paste(_:))) }
    @objc func editSelectAll() { dispatchEdit("selectAll", native: #selector(NSText.selectAll(_:))) }

    func addMenuAction(_ menu: NSMenu, title: String, selector target: String, key: String = "", mods: NSEvent.ModifierFlags = [.command]) {
        let item = menu.addItem(withTitle: title, action: #selector(runMenuAction(_:)), keyEquivalent: key)
        if !key.isEmpty { item.keyEquivalentModifierMask = mods }
        item.target = self
        item.representedObject = target
    }

    func buildMenu() {
        let main = NSMenu()

        // ── App Menu ──
        let app = NSMenuItem(); main.addItem(app)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "About \(appBrand)", action: #selector(NSApplication.orderFrontStandardAboutPanel(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        addMenuAction(appMenu, title: "Settings…", selector: "#btnSettings", key: ",")
        addMenuAction(appMenu, title: "AI Mix Preferences…", selector: "nav:/#prefs")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Hide \(appBrand)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        appMenu.addItem(withTitle: "Quit \(appBrand)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        app.submenu = appMenu

        // ── File Menu ──
        do {
            let file = NSMenuItem(); main.addItem(file)
            let fileMenu = NSMenu(title: "File")
            let n = fileMenu.addItem(withTitle: "New Session…", action: #selector(newSession), keyEquivalent: "n"); n.target = self
            let o = fileMenu.addItem(withTitle: "Open Session…", action: #selector(openSession), keyEquivalent: "o"); o.target = self
            let recItem = NSMenuItem(title: "Open Recent", action: nil, keyEquivalent: "")
            let recMenu = NSMenu(title: "Open Recent")
            recMenu.delegate = self
            recentSessionsMenu = recMenu
            recItem.submenu = recMenu
            fileMenu.addItem(recItem)
            let autoItem = NSMenuItem(title: "Autosaved & Recovery Sessions", action: nil, keyEquivalent: "")
            let autoMenu = NSMenu(title: "Autosaved & Recovery Sessions")
            autoMenu.delegate = self
            recoverySessionsMenu = autoMenu
            autoItem.submenu = autoMenu
            fileMenu.addItem(autoItem)
            addMenuAction(fileMenu, title: "Open EDM Demo Set (AI Banger)", selector: "#btnFileDemoEdm")
            fileMenu.addItem(.separator())
            let i = fileMenu.addItem(withTitle: "Import Project (.als / Stems)…", action: #selector(importProject), keyEquivalent: "i"); i.target = self
            addMenuAction(fileMenu, title: "New from Template…", selector: "#btnTemplates")
            fileMenu.addItem(.separator())
            addMenuAction(fileMenu, title: "Save", selector: "#btnSave", key: "s")
            addMenuAction(fileMenu, title: "Save As…", selector: "#btnSaveAs", key: "S", mods: [.command, .shift])
            addMenuAction(fileMenu, title: "Collect All & Save", selector: "#btnCollectAll")
            addMenuAction(fileMenu, title: "Reveal Current Set in Finder", selector: "#btnRevealSession")
            fileMenu.addItem(.separator())
            addMenuAction(fileMenu, title: "Export Audio / Stems…", selector: "#btnExport", key: "R", mods: [.command, .shift])
            file.submenu = fileMenu
        }

        // ── Edit Menu ──
        let edit = NSMenuItem(); main.addItem(edit)
        let editMenu = NSMenu(title: "Edit")
        let u = editMenu.addItem(withTitle: "Undo", action: #selector(editUndo), keyEquivalent: "z"); u.target = self
        let rd = editMenu.addItem(withTitle: "Redo", action: #selector(editRedo), keyEquivalent: "Z"); rd.keyEquivalentModifierMask = [.command, .shift]; rd.target = self
        editMenu.addItem(.separator())
        let cx = editMenu.addItem(withTitle: "Cut", action: #selector(editCut), keyEquivalent: "x"); cx.target = self
        let cc = editMenu.addItem(withTitle: "Copy", action: #selector(editCopy), keyEquivalent: "c"); cc.target = self
        let cv = editMenu.addItem(withTitle: "Paste", action: #selector(editPaste), keyEquivalent: "v"); cv.target = self
        let ca = editMenu.addItem(withTitle: "Select All", action: #selector(editSelectAll), keyEquivalent: "a"); ca.target = self
        editMenu.addItem(.separator())
        addMenuAction(editMenu, title: "Split Clip at Playhead", selector: "#btnEditSplit", key: "e")
        addMenuAction(editMenu, title: "Duplicate Selected Clip", selector: "#btnEditDuplicate", key: "d")
        addMenuAction(editMenu, title: "Delete Selected Clip", selector: "#btnEditDelete")
        editMenu.addItem(.separator())
        addMenuAction(editMenu, title: "Insert / Cut / Duplicate Time…", selector: "#btnEditTimeOps")
        edit.submenu = editMenu

        // ── Create Menu ──
        let create = NSMenuItem(); main.addItem(create)
        let createMenu = NSMenu(title: "Create")
        addMenuAction(createMenu, title: "Insert Audio Track", selector: "#btnCreateAudio", key: "t")
        addMenuAction(createMenu, title: "Insert MIDI Track", selector: "#btnCreateMidi", key: "T", mods: [.command, .shift])
        addMenuAction(createMenu, title: "Insert Return Bus", selector: "#btnCreateBus", key: "t", mods: [.command, .option])
        addMenuAction(createMenu, title: "Group Selected Tracks", selector: "#btnCreateGroup", key: "g")
        createMenu.addItem(.separator())
        addMenuAction(createMenu, title: "Add Locator at Playhead", selector: "#btnCreateLocator")
        addMenuAction(createMenu, title: "AI Compose / Add Instrument Part…", selector: "#btnCreateAiPart")
        addMenuAction(createMenu, title: "AI Jam Track (HypnoJam)…", selector: "#btnCreateHypnoJam")
        addMenuAction(createMenu, title: "Open Modular Rack…", selector: "#btnCreateModular")
        addMenuAction(createMenu, title: "Browse Instruments & Effects", selector: "#btnCreateBrowse", key: "f")
        create.submenu = createMenu

        // ── View Menu ──
        let view = NSMenuItem(); main.addItem(view)
        let viewMenu = NSMenu(title: "View")
        addMenuAction(viewMenu, title: "Arrange View", selector: "[data-view-menu=\"arrange\"]", key: "1")
        addMenuAction(viewMenu, title: "Session View", selector: "[data-view-menu=\"session\"]", key: "2")
        addMenuAction(viewMenu, title: "Mixer View", selector: "[data-view-menu=\"mixer\"]", key: "3")
        addMenuAction(viewMenu, title: "Review View", selector: "[data-view-menu=\"review\"]", key: "4")
        addMenuAction(viewMenu, title: "Record View", selector: "[data-view-menu=\"record\"]", key: "5")
        addMenuAction(viewMenu, title: "DJ View", selector: "[data-view-menu=\"dj\"]", key: "6")
        addMenuAction(viewMenu, title: "Modular Rack", selector: "[data-view-menu=\"modular\"]", key: "8")
        addMenuAction(viewMenu, title: "Loop Station", selector: "[data-view-menu=\"looper\"]", key: "9")
        addMenuAction(viewMenu, title: "Control Surface Companion", selector: "[data-view-menu=\"controller\"]")
        viewMenu.addItem(.separator())
        addMenuAction(viewMenu, title: "Toggle Library Browser", selector: "#btnViewToggleBrowser", key: "b", mods: [.command, .option])
        addMenuAction(viewMenu, title: "Toggle Bottom Device Rack", selector: "#btnViewToggleDevices", key: "p", mods: [.command, .option])
        addMenuAction(viewMenu, title: "Toggle Push 3 Pedalboard LCD", selector: "#btnViewTogglePush3")
        addMenuAction(viewMenu, title: "Toggle AI Assistant", selector: "#btnViewToggleAssistant", key: "a", mods: [.command, .option])
        addMenuAction(viewMenu, title: "Float / Dock Assistant Window", selector: "#btnViewFloatAssistant")
        addMenuAction(viewMenu, title: "Fold / Unfold All Groups", selector: "#btnViewFoldGroups")
        viewMenu.addItem(.separator())
        addMenuAction(viewMenu, title: "Theme & Colors…", selector: "#btnViewTheme")
        addMenuAction(viewMenu, title: "DAW Emulator Mode…", selector: "#btnViewEmulator", key: "E", mods: [.command, .shift])
        addMenuAction(viewMenu, title: "UI Zoom: Reset to 100%", selector: "#btnViewZoomReset", key: "0")
        viewMenu.addItem(.separator())
        let r = viewMenu.addItem(withTitle: "Reload", action: #selector(reload), keyEquivalent: "r"); r.target = self
        view.submenu = viewMenu

        // ── Options Menu ──
        let options = NSMenuItem(); main.addItem(options)
        let optionsMenu = NSMenu(title: "Options")
        addMenuAction(optionsMenu, title: "Metronome", selector: "#btnOptMetro")
        addMenuAction(optionsMenu, title: "Loop Playback", selector: "#btnOptLoop")
        addMenuAction(optionsMenu, title: "Follow Playhead", selector: "#btnOptFollow")
        addMenuAction(optionsMenu, title: "Low-Latency Monitoring", selector: "#btnOptLowLatency")
        addMenuAction(optionsMenu, title: "Mix A/B Bypass", selector: "#btnOptMixAB")
        addMenuAction(optionsMenu, title: "Master Mono Check", selector: "#btnOptMono")
        optionsMenu.addItem(.separator())
        let autosaveItem = NSMenuItem(title: "Crash Autosave", action: nil, keyEquivalent: "")
        let autosaveMenu = NSMenu(title: "Crash Autosave")
        addMenuAction(autosaveMenu, title: "Every 30 seconds", selector: "#btnOptAutosave30")
        addMenuAction(autosaveMenu, title: "Every 1 minute (Recommended)", selector: "#btnOptAutosave60")
        addMenuAction(autosaveMenu, title: "Every 2 minutes", selector: "#btnOptAutosave120")
        addMenuAction(autosaveMenu, title: "Off", selector: "#btnOptAutosave0")
        autosaveItem.submenu = autosaveMenu
        optionsMenu.addItem(autosaveItem)
        optionsMenu.addItem(.separator())
        addMenuAction(optionsMenu, title: "Audio, MIDI & Plug-In Settings…", selector: "#btnOptSettings")
        options.submenu = optionsMenu

        // ── Window Menu ──
        let win = NSMenuItem(); main.addItem(win)
        let winMenu = NSMenu(title: "Window")
        let secondWin = winMenu.addItem(withTitle: "Second Window", action: #selector(openSecondWindow), keyEquivalent: "W")
        secondWin.keyEquivalentModifierMask = [.command, .shift]
        secondWin.target = self
        winMenu.addItem(.separator())
        // Use ⌥⌘M for Minimize so plain ⌘M passes straight into WKWebView JS for Studio MIDI Map Mode.
        let minItem = winMenu.addItem(withTitle: "Minimize", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        minItem.keyEquivalentModifierMask = [.command, .option]
        winMenu.addItem(withTitle: "Close", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        win.submenu = winMenu

        // ── Help Menu ──
        let help = NSMenuItem(); main.addItem(help)
        let helpMenu = NSMenu(title: "Help")
        addMenuAction(helpMenu, title: "Guided Interactive Tour", selector: "#btnHelpTour")
        addMenuAction(helpMenu, title: "Guided Setup Wizard…", selector: "#btnHelpSetup")
        addMenuAction(helpMenu, title: "Command Palette…", selector: "#btnHelpCmdPalette", key: "P", mods: [.command, .shift])
        addMenuAction(helpMenu, title: "Keyboard Shortcuts", selector: "#btnHelpShortcuts")
        addMenuAction(helpMenu, title: "Load EDM Demo Song (AI Banger)", selector: "#btnHelpEdmDemo")
        addMenuAction(helpMenu, title: "Restart Audio Engine", selector: "#btnHelpRestartEngine")
        addMenuAction(helpMenu, title: "Remote Support…", selector: "#btnHelpRemoteSupport")
        helpMenu.addItem(.separator())
        addMenuAction(helpMenu, title: "Production Wiki", selector: "#btnHelpWiki")
        addMenuAction(helpMenu, title: "Step-by-Step Teacher", selector: "#btnHelpTeacher")
        help.submenu = helpMenu

        NSApp.mainMenu = main
        NSApp.windowsMenu = winMenu
        NSApp.helpMenu = helpMenu
    }
}

let app = NSApplication.shared
let delegate = AppDelegate()
app.delegate = delegate
// SIGTERM (the updater's helper, a logout, `kill`) quits like ⌘Q: the server is told to stop, and it stops the engine
signal(SIGTERM, SIG_IGN)
let quitOnTerm = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
quitOnTerm.setEventHandler { delegate.forceTerminate() }   // no question here (the updater refuses while unsaved); takes down any open question
quitOnTerm.resume()
app.setActivationPolicy(.regular)
app.run()
