// 第 05 章 AC-040、042。窗口只操作原工作台。服务控制不暴露给网页。
import AppKit
import UserNotifications
import WebKit

let args = CommandLine.arguments
// Finder 只负责启动同目录的入口。子进程按锁检查依赖，完成握手后独立运行。
// 仅接受正常的重新打开事件，外部 URL 和文档参数不能改变启动配置。
if args.count == 1 || (args.count == 2 && args[1].hasPrefix("-psn_")) {
  let root = Bundle.main.bundleURL.deletingLastPathComponent()
  let script = root.appendingPathComponent("Vibe Engineering.command")
  let runner = Process()
  runner.executableURL = URL(fileURLWithPath: "/bin/zsh")
  runner.currentDirectoryURL = root
  runner.arguments = ["-f", script.path]
  let output = Pipe()
  runner.standardOutput = output
  runner.standardError = output
  var detail = "请保留应用旁的 Vibe Engineering.command 与完整的源码目录。"
  do {
    if FileManager.default.isReadableFile(atPath: script.path) {
      try runner.run()
      let text = output.fileHandleForReading.readDataToEndOfFile()
      runner.waitUntilExit()
      if runner.terminationStatus == 0 { exit(0) }
      detail = String(String(decoding: text, as: UTF8.self).suffix(900))
    }
  } catch {}
  MainActor.assumeIsolated {
    let app = NSApplication.shared
    app.setActivationPolicy(.regular)
    app.activate(ignoringOtherApps: true)
    let panel = NSAlert()
    panel.messageText = "未能启动 Vibe Engineering CE"
    panel.informativeText = detail
    panel.runModal()
  }
  exit(1)
}
guard args.count == 5, (1...65535).contains(Int(args[1]) ?? 0),
  (Int32(args[4]) ?? 0) > 2
else { exit(2) }
let windowLock = Int32(args[4])!
let port = Int(args[1])!
let base = URL(string: "http://127.0.0.1:\(port)/")!
let testing = args[3] == "test"

@MainActor
final class Desktop: NSObject, NSApplicationDelegate, NSWindowDelegate,
  WKUIDelegate, WKNavigationDelegate, WKDownloadDelegate, UNUserNotificationCenterDelegate
{
  let window = NSWindow(
    contentRect: NSMakeRect(0, 0, 1440, 900),
    styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
  let item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
  let info = NSMenuItem(title: "正在核对本机作业…", action: nil, keyEquivalent: "")
  let pause = NSMenuItem(title: "暂停派发", action: #selector(pauseDispatch), keyEquivalent: "")
  let notify = NSMenuItem(title: "后台失败提醒", action: #selector(toggleNotification), keyEquivalent: "")
  var main: WKWebView!
  var busy = false, online = false, active = false, exiting = false, quitApproved = false,
    saving = false
  var checkingDraft = false
  var checkingFocus = false
  var focusEvents: DispatchSourceFileSystemObject!
  var disconnected = false
  var previousFailures: Int?
  let channel = DispatchQueue(label: "ve.desktop")
  var downloads = Set<WKDownload>()

  func applicationDidFinishLaunching(_ notice: Notification) {
    signal(SIGPIPE, SIG_IGN)
    let menu = NSMenu()
    menu.autoenablesItems = false
    info.isEnabled = false
    pause.isEnabled = false
    menu.addItem(info)
    menu.addItem(.separator())
    menu.addItem(withTitle: "显示工作台", action: #selector(show), keyEquivalent: "")
    menu.addItem(withTitle: "查看作业", action: #selector(jobs), keyEquivalent: "")
    menu.addItem(pause)
    menu.addItem(notify)
    menu.addItem(.separator())
    menu.addItem(
      withTitle: "退出 Vibe Engineering CE…", action: #selector(closeHost), keyEquivalent: "")
    for entry in menu.items { entry.target = self }
    item.menu = menu
    item.button?.title = "VE"
    UNUserNotificationCenter.current().delegate = self
    let bar = NSMenu()
    let file = NSMenu()
    file.addItem(withTitle: "收起至菜单栏", action: #selector(showOrHide), keyEquivalent: "w").target =
      self
    file.addItem(withTitle: "退出…", action: #selector(closeHost), keyEquivalent: "q").target = self
    let fileItem = NSMenuItem()
    bar.addItem(fileItem)
    fileItem.submenu = file
    let edit = NSMenu(title: "编辑")
    for (title, selector, key) in [
      ("撤销", "undo:", "z"), ("剪切", "cut:", "x"), ("复制", "copy:", "c"), ("粘贴", "paste:", "v"),
      ("全选", "selectAll:", "a"),
    ] {
      edit.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
    }
    let editItem = NSMenuItem()
    bar.addItem(editItem)
    editItem.submenu = edit
    NSApp.mainMenu = bar
    let config = WKWebViewConfiguration()
    config.userContentController.addUserScript(
      WKUserScript(
        source: "window.__VE_MAC__=true", injectionTime: .atDocumentStart, forMainFrameOnly: true))
    if testing { config.websiteDataStore = .nonPersistent() }
    main = WKWebView(frame: window.contentView!.bounds, configuration: config)
    main.navigationDelegate = self
    main.uiDelegate = self
    window.title = "Vibe Engineering CE"
    window.contentView = main
    window.delegate = self
    window.isReleasedWhenClosed = false
    window.minSize = NSMakeSize(820, 560)
    window.center()
    focusEvents = DispatchSource.makeFileSystemObjectSource(
      fileDescriptor: windowLock, eventMask: .write, queue: .main)
    focusEvents.setEventHandler { [weak self] in
      guard let self = self else { return }
      self.show()
      if testing && self.checkingFocus {
        guard self.window.isVisible else { exit(10) }
        self.checkingFocus = false
        self.checkingDraft = true
        self.saveAndQuit()
      }
    }
    focusEvents.resume()
    request("status")
    Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { [weak self] _ in
      Task { @MainActor in self?.request("status") }
    }
    if testing {
      DispatchQueue.main.asyncAfter(deadline: .now() + 30) { exit(3) }
    }
  }

  func request(_ op: String) {
    if disconnected || exiting || (op == "status" && busy) { return }
    busy = true
    if op == "quit" { exiting = true }
    channel.async {
      do {
        try FileHandle.standardOutput.write(contentsOf: Data((op + "\n").utf8))
        if let text = readLine() {
          DispatchQueue.main.async { self.receive(text, op) }
          return
        }
      } catch {}
      DispatchQueue.main.async {
        if testing { exit(4) }
        self.disconnected = true
        self.receive(#"{"error":"桌面控制连接中断，请先在工作台保存草稿。"}"#, op)
      }
    }
  }
  func receive(_ text: String, _ op: String) {
    if exiting && op != "quit" && !disconnected { return }
    busy = false
    let row = (try? JSONSerialization.jsonObject(with: Data(text.utf8))) as? [String: Any] ?? [:]
    if op == "quit" && row["closed"] as? Bool == true {
      quitApproved = true
      NSApp.terminate(nil)
      return
    }
    exiting = false
    if let error = row["error"] as? String {
      window.ignoresMouseEvents = false
      main.evaluateJavaScript("if(document.body) document.body.inert=false")
      info.title = error
      online = false
      pause.isEnabled = false
      if op == "quit" { _ = prompt(error, ["返回"]) }
      return
    }
    guard let running = row["running"] as? Int, let queued = row["queued"] as? Int,
      let failures = row["failed"] as? Int, let unknown = row["unknown"] as? Int
    else { return }
    let pressure = row["pressure"] as? Bool == true
    let paused = row["paused"] as? Bool == true
    active = running + queued > 0 || (row["writing"] as? Int ?? 0) > 0
    pause.isEnabled = row["configured"] as? Bool == true && !paused
    item.button?.title = paused ? "VE Ⅱ" : running > 0 ? "VE · \(running)" : "VE"
    let problems = failures < 0 ? "记录待核实" : "\(failures) 失败 · \(unknown) 待核实"
    info.title =
      "\(running) 运行 · \(queued) 排队 · " + problems
      + (pressure ? " · 内存超量，已暂停" : (paused ? " · 已暂停" : ""))
    if let previous = previousFailures, failures > previous, notify.state == .on,
      !window.isKeyWindow
    {
      let content = UNMutableNotificationContent()
      content.title = "Vibe Engineering CE"
      content.body = "新增 \(failures-previous) 个失败或输出不完整的作业。请核对原票据。"
      UNUserNotificationCenter.current().add(
        UNNotificationRequest(
          identifier: UUID().uuidString, content: content, trigger: nil))
    }
    if failures >= 0 { previousFailures = failures }
    online = true
    if main.url == nil && !main.isLoading {
      main.load(URLRequest(url: base))
      if !testing { show() }
    }
  }

  @objc func toggleNotification() {
    if notify.state == .on {
      notify.state = .off
      return
    }
    UNUserNotificationCenter.current().requestAuthorization(options: [.alert]) { ok, _ in
      DispatchQueue.main.async { self.notify.state = ok ? .on : .off }
    }
  }
  nonisolated func userNotificationCenter(
    _ center: UNUserNotificationCenter, didReceive response: UNNotificationResponse,
    withCompletionHandler done: @escaping () -> Void
  ) {
    Task { @MainActor in
      self.jobs()
      done()
    }
  }
  @objc func show() {
    if window.isMiniaturized { window.deminiaturize(nil) }
    if testing {
      window.orderBack(nil)
      return
    }
    NSApp.activate(ignoringOtherApps: true)
    window.makeKeyAndOrderFront(nil)
  }
  func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool
  {
    show()
    return false
  }
  @objc func showOrHide() { if window.isVisible { window.orderOut(nil) } else { show() } }
  @objc func jobs() {
    show()
    main.evaluateJavaScript("if(window.VE?.s && !VE.jobsShown) VE.jobs()")
  }
  @objc func pauseDispatch() {
    if !online { return }
    main.callAsyncJavaScript(
      """
      const s=window.VE?.scheduler, current=await s?.refresh()
      if (!current) return false
      if (!current.paused) await s.apply({token:current.token,paused:true,max_running:current.max_running})
      return true
      """, arguments: [:], in: nil, in: .page
    ) { result in
      if (try? result.get() as? Bool) != true { _ = self.prompt("未能暂停派发，请在本机作业中核对。", ["返回"]) }
      self.request("status")
    }
  }
  func prompt(_ message: String, _ buttons: [String]) -> Int {
    let panel = NSAlert()
    panel.messageText = message
    for title in buttons { panel.addButton(withTitle: title) }
    return panel.runModal().rawValue - NSApplication.ModalResponse.alertFirstButtonReturn.rawValue
  }
  func windowShouldClose(_ sender: NSWindow) -> Bool {
    if active {
      switch prompt("仍有作业或写入。停止前须逐项核对原票据。", ["收起至菜单栏继续运行", "查看并停止作业…", "返回"]) {
      case 0: window.orderOut(nil)
      case 1: jobs()
      default: break
      }
    } else {
      window.orderOut(nil)
    }
    return false
  }
  func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
    if quitApproved { return .terminateNow }
    closeHost()
    return .terminateCancel
  }
  @objc func closeHost() {
    if exiting || testing || saving { return }
    if !downloads.isEmpty {
      _ = prompt("文件正在导出，请等待完成。", ["返回"])
      return
    }
    if !online {
      if prompt("原服务暂不可核实。仅关闭窗口会丢失未保存的草稿，后台任务可能仍在运行。", ["返回", "仅关闭窗口"]) == 1 {
        quitApproved = true
        NSApp.terminate(nil)
      }
      return
    }
    if active {
      _ = windowShouldClose(window)
      return
    }
    if prompt("保存工程并退出？请先处理未应用的表单和仅本次会话保留的草稿。", ["返回", "保存并退出"]) != 1 { return }
    saveAndQuit()
  }
  func saveAndQuit() {
    saving = true
    window.ignoresMouseEvents = true
    main.callAsyncJavaScript(
      """
      const v=window.VE,session=v?.session,state=v?.s
      if(!state && document.querySelector('#shell>[role=alert]')?.textContent.startsWith('未打开工作台。'))return 'empty'
      const safe=()=>state&&v.s===state&&v.session===session&&session?.workspace===workspace&&
         !state.cadDirty&&!v.hasCaeEdits?.()&&!document.querySelector('dialog[open],.s-eh [data-s=apply].pending')
      if(!safe())return 'dirty'
      document.body.inert=true
      // SolidCraft 的编辑可能还在 iframe 内，工程快照不会主动读取它们。
      try {
        for(const node of state.nodes){
          if(!v.hasCAD(node.id))continue
          if(await v.flushCAD(node.id)!==true)return 'cad'
          if(!safe())return 'dirty'
        }
      } catch {return 'cad'}
      return await session.flush() && safe() ? 'saved':'dirty'
      """, arguments: ["workspace": args[2]], in: nil, in: .page
    ) { result in
      self.saving = false
      let state = (try? result.get()) as? String
      if testing && self.checkingDraft {
        guard state == "dirty" else { exit(7) }
        self.checkingDraft = false
        self.main.evaluateJavaScript("document.getElementById('ve-exit-probe').remove()") {
          _, error in
          if error != nil { exit(8) }
          self.saveAndQuit()
        }
        return
      }
      if state == "saved" && !self.disconnected && self.downloads.isEmpty {
        self.request("quit")
        return
      }
      self.window.ignoresMouseEvents = false
      self.main.evaluateJavaScript("if(document.body) document.body.inert=false")
      if state == "empty" && !testing {
        if self.prompt("工作台未能打开，没有可保存的工程会话。退出空闲服务？", ["返回", "退出"]) == 1 { self.request("quit") }
      } else if testing {
        exit(5)
      } else {
        self.show()
        let message =
          state == "cad"
          ? "原生 CAD 草稿未能保存，已取消退出。请检查工作区，必要时先下载原生文档。"
          : "请先关闭对话框、处理草稿并核对保存状态。"
        _ = self.prompt(message, ["返回"])
      }
    }
  }
  func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
    if testing {
      main.callAsyncJavaScript(
        """
        for(let i=0;i<80;i++){
          if(window.VE?.s&&document.querySelector('.ve-nav')) {
            const probe=document.createElement('dialog')
            probe.id='ve-exit-probe'
            document.body.append(probe)
            probe.showModal()
            return true
          }
          await new Promise(r=>setTimeout(r,100))
        }
        return false
        """, arguments: [:], in: nil, in: .page
      ) { result in
        guard (try? result.get() as? Bool) == true, self.item.button != nil else { exit(6) }
        self.window.orderBack(nil)
        self.window.orderOut(nil)
        guard !self.window.isVisible else { exit(9) }
        self.checkingFocus = true
        FileHandle.standardOutput.write(Data("focus\n".utf8))
      }
    }
  }
  func webView(
    _ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
    decisionHandler: @escaping (WKNavigationActionPolicy) -> Void
  ) {
    guard let url = action.request.url else {
      decisionHandler(.cancel)
      return
    }
    let local = url.scheme == "http" && url.host == "127.0.0.1" && url.port == port
    if action.shouldPerformDownload && (local || url.scheme == "blob") {
      decisionHandler(.download)
      return
    }
    let frame =
      action.targetFrame?.isMainFrame == false
      && ["about", "blob", "data"].contains(url.scheme ?? "")
    decisionHandler((local || frame) ? .allow : .cancel)
  }
  func webView(
    _ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload
  ) {
    downloads.insert(download)
    download.delegate = self
  }
  func download(
    _ download: WKDownload, decideDestinationUsing response: URLResponse,
    suggestedFilename: String, completionHandler: @escaping (URL?) -> Void
  ) {
    let dialog = NSSavePanel()
    dialog.nameFieldStringValue = (suggestedFilename as NSString).lastPathComponent
    if dialog.runModal() == .OK {
      completionHandler(dialog.url)
    } else {
      downloads.remove(download)
      completionHandler(nil)
    }
  }
  func downloadDidFinish(_ download: WKDownload) { downloads.remove(download) }
  func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
    downloads.remove(download)
    _ = prompt("文件导出未完成。", ["返回"])
  }
  func webView(
    _ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void
  ) {
    let panel = NSOpenPanel()
    panel.allowsMultipleSelection = parameters.allowsMultipleSelection
    panel.canChooseDirectories = parameters.allowsDirectories
    completionHandler(panel.runModal() == .OK ? panel.urls : nil)
  }
  func webView(
    _ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void
  ) {
    _ = prompt(message, ["确定"])
    completionHandler()
  }
  func webView(
    _ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String,
    initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void
  ) {
    completionHandler(prompt(message, ["确定", "取消"]) == 0)
  }
  func webView(
    _ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt message: String,
    defaultText: String?, initiatedByFrame frame: WKFrameInfo,
    completionHandler: @escaping (String?) -> Void
  ) {
    let panel = NSAlert()
    panel.messageText = message
    panel.addButton(withTitle: "确定")
    panel.addButton(withTitle: "取消")
    let text = NSTextField(frame: NSMakeRect(0, 0, 320, 24))
    text.stringValue = defaultText ?? ""
    panel.accessoryView = text
    completionHandler(panel.runModal() == .alertFirstButtonReturn ? text.stringValue : nil)
  }
}
MainActor.assumeIsolated {
  let app = NSApplication.shared
  let delegate = Desktop()
  app.delegate = delegate
  app.setActivationPolicy(.regular)
  app.run()
}
