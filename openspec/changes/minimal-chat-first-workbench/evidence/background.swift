// Run beside the copied app and compiled desktop-shell probe, in a fresh temporary directory.
import AppKit

let dir = URL(fileURLWithPath: FileManager.default.currentDirectoryPath).resolvingSymlinksInPath()
let app = dir.appendingPathComponent("MemCanvas.app")
let home = dir.appendingPathComponent("probe-home")
guard dir.path.hasPrefix(FileManager.default.temporaryDirectory.resolvingSymlinksInPath().path + "/"),
      app.resolvingSymlinksInPath().path == app.path,
      !FileManager.default.fileExists(atPath: home.path) else { exit(1) }
try FileManager.default.createDirectory(at: home, withIntermediateDirectories: false)
let config = NSWorkspace.OpenConfiguration()
config.activates = false
config.createsNewApplicationInstance = true
config.promptsUserIfNeeded = false
config.environment = [
    "HOME": home.path, "CFFIXED_USER_HOME": home.path, "MEMCANVAS_SEED_DEMO": "1",
    "MEMCANVAS_PROVIDERS_TOML": home.path + "/.memcanvas/providers.toml",
    "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"
]
NSWorkspace.shared.openApplication(at: app, configuration: config) { running, error in
    guard let running, running.bundleURL?.resolvingSymlinksInPath().path == app.path else {
        print(String(describing: error))
        exit(2)
    }
    let probe = Process()
    probe.executableURL = dir.appendingPathComponent("probe")
    probe.arguments = [String(running.processIdentifier), "inspect"]
    probe.terminationHandler = { child in
        running.terminate()
        exit(child.terminationStatus)
    }
    do {
        try probe.run()
    } catch {
        print(error)
        running.terminate()
        exit(3)
    }
}
RunLoop.main.run()
