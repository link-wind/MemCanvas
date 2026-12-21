import AppKit
import ApplicationServices
let legacy = CommandLine.arguments.last == "legacy"
let prompt = legacy ? "向 Agent 发送分析指令，⌘/Ctrl + Enter 发送..." : "任务描述"
let pid = pid_t(CommandLine.arguments[1])!
guard AXIsProcessTrusted() else { exit(1) }
let app = AXUIElementCreateApplication(pid)
func attr(_ item: AXUIElement, _ key: String) -> AnyObject? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(item, key as CFString, &value) == .success else { return nil }
    return value
}
func find(_ item: AXUIElement, _ role: String, _ title: String, _ level: Int = 0) -> AXUIElement? {
    if level > 28 { return nil }
    let r = attr(item,"AXRole") as? String
    if r == role && (attr(item,"AXTitle") as? String == title || attr(item,"AXDescription") as? String == title) { return item }
    for child in (attr(item,level == 0 ? "AXWindows" : "AXChildren") as? [AXUIElement]) ?? [] {
        if let match = find(child, role, title, level+1) { return match }
    }
    return nil
}
func waitFor(_ role: String,_ title: String) -> AXUIElement {
    let deadline = Date().addingTimeInterval(title == prompt ? 45 : 4)
    while Date() < deadline {
        if let item = find(app,role,title) {return item}
        Thread.sleep(forTimeInterval:0.01)
    }
    print("timeout",role,title)
    exit(2)
}
let start = Date()
while AXUIElementSetAttributeValue(app,"AXEnhancedUserInterface" as CFString,kCFBooleanTrue) != .success && Date().timeIntervalSince(start)<0.35 {
    Thread.sleep(forTimeInterval:0.01)
}
let input = waitFor("AXTextArea", prompt)
guard NSRunningApplication(processIdentifier: pid)?.bundleIdentifier == "ai.memcanvas.desktop" else { exit(1) }
let sample = "工作台输入测试"
AXUIElementSetAttributeValue(input,kAXFocusedAttribute as CFString,kCFBooleanTrue)
let result = AXUIElementSetAttributeValue(input,kAXValueAttribute as CFString,sample as CFString)
if result != .success || attr(input,"AXValue") as? String != sample {
    print("failed input",result.rawValue)
    exit(3)
}
print("input-ok")
fflush(stdout)
if CommandLine.arguments.last == "inspect" {
    let checkCanvas = ProcessInfo.processInfo.environment["MC_CHECK_BOT_CANVAS"] == "1"
    func press(_ key: CGKeyCode, _ flags: CGEventFlags = []) {
        for down in [true, false] {
            let event = CGEvent(keyboardEventSource: nil, virtualKey: key, keyDown: down)!
            event.flags = flags
            event.postToPid(pid)
        }
    }
    press(43,.maskCommand)
    _ = waitFor("AXButton", "关闭设置")
    print("cmd-comma-ok")
    if checkCanvas {
        let search = waitFor("AXTextField", "搜索设置")
        guard attr(search, "AXFocused") as? Bool == true else { exit(12) }
        press(8) // Type c into the focused search field.
        _ = waitFor("AXButton", "清除搜索")
        press(53)
        let deadline = Date().addingTimeInterval(2)
        while attr(search, "AXValue") as? String != "" && Date() < deadline {
            Thread.sleep(forTimeInterval: 0.01)
        }
        let cleared = waitFor("AXTextField", "搜索设置")
        guard attr(cleared, "AXValue") as? String == "" else { exit(13) }
        print("search-escape-clear-ok")
    }
    fflush(stdout)
    press(53)
    _ = waitFor("AXTextArea", "任务描述")
    press(40, [.maskCommand, .maskShift])
    _ = waitFor("AXHeading", "命令面板")
    press(53)
    _ = waitFor("AXTextArea", "任务描述")
    print("cmd-shift-k-ok")
    let settings = waitFor("AXButton", "设置")
    guard AXUIElementPerformAction(settings, kAXPressAction as CFString) == .success else { exit(4) }
    let close = waitFor("AXButton", "关闭设置")
    guard AXUIElementPerformAction(close, kAXPressAction as CFString) == .success else { exit(5) }
    // WKWebView exposes a pressed-state button as AXCheckBox.
    let directory = waitFor("AXCheckBox", "所有会话")
    guard AXUIElementPerformAction(directory, kAXPressAction as CFString) == .success else { exit(6) }
    _ = waitFor("AXButton", "管理会话")
    let git = waitFor("AXButton", "Git")
    guard AXUIElementPerformAction(git, kAXPressAction as CFString) == .success else { exit(8) }
    let back = waitFor("AXButton", "返回对话")
    guard AXUIElementPerformAction(back, kAXPressAction as CFString) == .success else { exit(9) }
    let draft = waitFor("AXTextArea", "任务描述")
    guard attr(draft, "AXValue") as? String == sample else { exit(7) }
    print("settings-directory-git-draft-ok")
    if checkCanvas {
        func clickButton(_ title: String) {
            let target = waitFor("AXButton", title)
            guard AXUIElementPerformAction(target, kAXPressAction as CFString) == .success else { exit(10) }
        }
        clickButton("项目记忆")
        clickButton("画布目录")
        _ = waitFor("AXButton", "收起画布目录")
        clickButton("节点详情")
        _ = waitFor("AXButton", "收起详情")
        clickButton("设置")
        clickButton("关闭设置")
        _ = waitFor("AXButton", "收起详情")
        clickButton("返回对话")
        let restored = waitFor("AXTextArea", "任务描述")
        guard attr(restored, "AXValue") as? String == sample else { exit(11) }
        print("canvas-directory-inspector-settings-draft-ok")
    }
}
Thread.sleep(forTimeInterval:0.15)
_ = NSRunningApplication(processIdentifier:pid)?.terminate()
