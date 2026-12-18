import AppKit

// Finder запускает пакет из произвольного каталога. Проект лежит рядом с .app.
let root = Bundle.main.bundleURL.deletingLastPathComponent()
let home = URL(string: "http://127.0.0.1:5055/")!

final class Launcher: NSObject, NSApplicationDelegate {
    private var server: Process?
    private var item: NSStatusItem!
    private let state = NSMenuItem(title: "Запуск…", action: nil, keyEquivalent: "")
    private var ready = false
    private var stopping = false
    private var deadline = Date().addingTimeInterval(35)

    func applicationDidFinishLaunching(_ notification: Notification) {
        item = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        item.button?.title = "Searchlight"
        let menu = NSMenu()
        menu.addItem(state)
        menu.addItem(.separator())
        menu.addItem(withTitle: "Открыть в браузере", action: #selector(openPage), keyEquivalent: "o").target = self
        menu.addItem(withTitle: "Показать папку проекта", action: #selector(folder), keyEquivalent: "").target = self
        menu.addItem(.separator())
        menu.addItem(withTitle: "Завершить Searchlight", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        item.menu = menu
        probe()
    }

    @objc func folder() { NSWorkspace.shared.open(root) }
    @objc func openPage() {
        if ready && !NSWorkspace.shared.open(home) {
            fail("Откройте в браузере адрес " + home.absoluteString)
        }
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        openPage()
        return true
    }

    private func fail(_ message: String) {
        guard !stopping else { return }
        stopping = true
        let alert = NSAlert()
        alert.messageText = "Не удалось открыть Searchlight"
        alert.informativeText = message
        alert.addButton(withTitle: "Закрыть")
        alert.addButton(withTitle: "Показать папку")
        NSApp.activate(ignoringOtherApps: true)
        if alert.runModal() == .alertSecondButtonReturn { folder() }
        NSApp.terminate(nil)
    }

    private func start() {
        let python = root.appendingPathComponent(".venv/bin/python")
        guard FileManager.default.isExecutableFile(atPath: python.path),
              FileManager.default.fileExists(atPath: root.appendingPathComponent("app.py").path) else {
            fail("Оставьте Searchlight.app рядом с app.py и папкой .venv. Инструкции по установке есть в README.md.")
            return
        }
        let task = Process()
        task.executableURL = python
        task.currentDirectoryURL = root
        task.arguments = ["-u", "app.py"]
        let log = root.appendingPathComponent("searchlight.log")
        do {
            try Data().write(to: log, options: .atomic)
            let file = try FileHandle(forWritingTo: log)
            task.standardOutput = file
            task.standardError = file
            task.standardInput = FileHandle.nullDevice
            task.terminationHandler = { [weak self] _ in
                DispatchQueue.main.async {
                    self?.fail("Локальный сервер остановился. Проверьте searchlight.log в папке проекта.")
                }
            }
            try task.run()
            server = task
        } catch { fail(error.localizedDescription) }
    }

    private func probe() {
        var request = URLRequest(url: home.appendingPathComponent("_searchlight/ready"))
        request.cachePolicy = .reloadIgnoringLocalCacheData
        request.timeoutInterval = 2
        URLSession.shared.dataTask(with: request) { data, response, error in
            DispatchQueue.main.async {
                guard !self.stopping else { return }
                if let http = response as? HTTPURLResponse {
                    guard http.statusCode == 200, data == Data("Searchlight-local-v1".utf8) else {
                        self.fail("Порт 5055 занят другим сервером. Закройте его и повторите запуск.")
                        return
                    }
                    self.ready = true
                    self.state.title = self.server == nil ? "Сервер запущен отдельно" : "Сервер работает"
                    self.openPage()
                    return
                }
                if Date() > self.deadline {
                    self.fail("Сервер не ответил за 35 секунд. Проверьте searchlight.log.")
                    return
                }
                if self.server == nil { self.start() }
                DispatchQueue.main.asyncAfter(deadline: .now()+0.35) { self.probe() }
            }
        }.resume()
    }

    func applicationWillTerminate(_ notification: Notification) {
        stopping = true
        if let task = server, task.isRunning { task.terminate() }
    }
}

let app = NSApplication.shared
let launcher = Launcher()
app.delegate = launcher
app.setActivationPolicy(.accessory)
app.run()
