# P4 验收记录 · 2026-12-21

Apple Silicon，应用版本仍为 0.3.0。自动化回归、生产分包检查、独立打包、本地验签和引擎握手通过。**原生窗口交互未通过验证**。任务勾选留给独立复核。

## 5.1 和 5.2 · 真实引擎与临时数据

- [双工作者闭环](../../../apps/desktop/e2e/p4-full-loop.spec.ts)在主对话输入一次订单规则并创建目标。CLI 起草仅支持只读建议，因此测试通过真实 `POST /api/tasks/{id}/drafts` 提交两个可写分工，通过行内「确认并开始」授权。重型抽屉未加载。两个独立工作树的脚本化 Codex App Server 进程同时就绪后才放行。测试员收到已确认规则的回答，只有一条 `agent_qa`，没有用户决策、可见中断或待办增量。
- 将两份交付复制到第三个临时目录，执行 `python3 -B test_orders.py` 后通过验收 API 确认。未合入分支。单文件 Diff 第 10 行批注送回对话，核对路径、行号、SHA-256 和目标。两个写租约均已释放，原线程以只读模式恢复，根据保存的首轮内容回答 `test_orders.py:10`。逐字比对首次交付及验收字段。采纳产生 v1 决策快照，独立新会话提及订单模块后显示同一节点及版本，快照内容保持不变。本轮修复了独立会话缺少记忆回执的展示问题。
- [旧库生成器](../../../tests/p4_workspace.py)在临时仓库创建真实 Git 工作树。对照旧版 schema，在插入旧运行前移除两列，再复制关闭后的数据库。使用合成历史记录，未读取个人工作区。[pytest](../../../tests/test_p4_legacy.py) 两次打开副本，检查源库哈希、八张表的全部历史列、外键、工作树分支和 HEAD。允许新增列及工作台索引记录。浏览器打开历史计划与会话、搜索 Codex、Esc 返回、查看 React Flow 决策节点、返回确认原会话与草稿，随后再核对历史行。
- 两种主题和 1024×680、1440×900 下检查文档及对话区域，覆盖工作者速览、展开差异、新会话与画布，横向溢出 0 px。Playwright 使用真实 FastAPI、SQLite 和 Git，CLI 为本地脚本，无付费推理。此处未验证真实模型的起草质量或外部服务会话持久性。

## 5.3 · 体积与加载边界

源码和分包均按字节统计。基线为 P0 之前的本地检查点 `df6a261caf94d83c081d7da73a35decc3290d813`，用相同锁文件、依赖和 Vite 配置重建。另行核对上一批 `target/collaboration` 应用实际内嵌的 BotHome，原始 271,140 B、gzip 90,706 B。该产物和 P0 前源码时间点不同，表中统一使用源码重建值。

| 项目 | v0.4 | P4 | 变化 |
|---|---:|---:|---:|
| BotHome.tsx | 53,364 | 6,310 | −47,054 |
| Timeline.tsx | 17,979 | 9,084 | −8,895 |
| ThreadComposer.tsx | 15,127 | 9,374 | −5,753 |
| TaskPlanWorkbench.tsx | 76,827 | 74,070 | −2,757 |
| desk.css | 22,660 | 17,738 | −4,922 |
| coordination.css | 19,538 | 15,448 | −4,090 |
| 两份旧样式合计 | 42,198 | 33,186 | −9,012 |
| 加上 chat-tokens.css 后的样式合计 | 42,198 | 43,412 | +1,214 |
| features/chat/ 全部文件 | 0 | 87,796 | +87,796 |
| 其中生产代码及样式 | 0 | 66,055 | +66,055 |
| BotHome JS 原始 / gzip | 281,235 / 94,106 | 244,449 / 84,060 | −36,786 / −10,046 |
| TaskPlanWorkbench 独立 JS 原始 / gzip | 静态并入 BotHome | 55,887 / 18,325 | 按需加载 |
| index 主入口静态依赖合计 gzip | 288,235 | 295,997 | +7,762 |
| BotHome 静态依赖合计 gzip（含入口） | 390,368 | 383,207 | −7,161 |

清理重复尺寸、间距、颜色、换行声明及多余类型导出。保留 React Flow 生成的选择器。新增样式计入后总 CSS 增加 2.9%。[构建检查](../../../apps/desktop/e2e/check-chat-bundle.mjs) 解析 ESM 静态导入与再导出，逐文件 gzip 后去重求和。HTML 预加载、两个 index 入口、BotHome 的静态闭包均不包含 TaskPlanWorkbench、RepoPage、vendor-flow、vendor-elk。四个模块通过动态路径可达。[完整分包记录](evidence/bundles.txt)。Vite 仍提示大块资源和 useAgentThreadsStore 混合导入。

## 5.4 · 回归与隔离打包

仓库根目录执行，使用 zsh。Vitest 全量 42 组 220 项通过，Playwright 全量 21 项通过，pytest 定向 23 个文件 205 项通过，有一条 Starlette TestClient 弃用提示。未跑无关的研究套件。TypeScript、Vite 生产构建与 OpenSpec 严格校验通过。

```sh
(cd apps/desktop && npm run build && npm test && npx playwright test && node e2e/check-chat-bundle.mjs)
.venv/bin/python -m pytest -q -o addopts='' tests/test_{bot_home,codex_app_server,concurrent_sessions,coordinator_review,local_cli_agents,m2_coordination,m3a_worktree_review,m3b_memory_cycle,m4_full_collaboration,m5_migration_and_rollback,mcp_server,memory_lifecycle_and_service,orchestration,p1_relay,p2_follow_up,p2_turn_diff,p3_ambient,p4_legacy,phase2_coding_orchestrator,phase3_settings_export_backup,startup_lazy,wave2_consistency_and_mcp,wave4_drift_and_mcp}.py
openspec validate minimal-chat-first-workbench --strict

P=$(mktemp -d)
mkdir "$P/v04"
git archive df6a261 apps/desktop/{src,package.json,vite.config.ts,tsconfig.json,index.html} | tar -x -C "$P/v04"
ln -s "$PWD/apps/desktop/node_modules" "$P/v04/apps/desktop/node_modules"
(cd "$P/v04/apps/desktop" && npm run build)
node apps/desktop/e2e/check-chat-bundle.mjs "$P/v04/apps/desktop/dist"
git ls-tree -lr df6a261 -- apps/desktop/src/features/{bots,agents,coordination,chat}
wc -c apps/desktop/src/features/{bots/{BotHome.tsx,Timeline.tsx,desk.css},agents/ThreadComposer.tsx,coordination/{TaskPlanWorkbench.tsx,coordination.css},chat/*}
```

独立输出根目录为 `apps/desktop/src-tauri/target/minimal-v05/release/bundle/`。以下命令在首次构建时使用新的 target，复现时可将 `name` 换成另一空目录名。未替换安装版或写入早先的打包目录。签名为本地 ad hoc，未做 Apple 公证或首次安装测试。

| 路径（相对输出根目录） | SHA-256 |
|---|---|
| `dmg/MemCanvas_0.3.0_aarch64.dmg` | `22afd2f651cc751567279672f5fd3d3d97f9ae23b0b758d587d40e6b40f0c070` |
| `macos/MemCanvas.app` 内容树 | `3c2035adfe2d2dc6b08f409e676ea9cced73794b54ec5f57e9bdb882b88e3149` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop` | `8fad63f0d4d36e9c9c38d163d628e94e3337b34c49932861322f4461ae9551f9` |
| `macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar` | `8857923f8faf354df219daa2f7af234a162db03ed856a5c524b8d99d13b79201` |

```sh
name=minimal-v05
T="$PWD/apps/desktop/src-tauri/target/$name"
UV_PROJECT_ENVIRONMENT="$P/env" uv run --frozen --no-group research --no-dev --with pyinstaller python scripts/build_sidecar.py --onedir --smoke-test --output-dir "$T/binaries"
sed "s|: \"binaries/|: \"target/$name/binaries/|g" apps/desktop/src-tauri/tauri.sidecar.macos.conf.json > "$T/isolated.json"
(cd apps/desktop && CI=true CARGO_TARGET_DIR="$T" npm run tauri -- build --config "$T/isolated.json" --bundles app,dmg --ci)
B="$T/release/bundle"
A="$B/macos/MemCanvas.app"
D="$B/dmg/MemCanvas_0.3.0_aarch64.dmg"
codesign --verify --deep --strict --verbose=2 "$A"
hdiutil verify "$D"
shasum -a 256 "$D" "$A"/Contents/MacOS/memcanvas-*
mkdir "$P/mount"
hdiutil attach -readonly -nobrowse -mountpoint "$P/mount" "$D"
ditto "$P/mount/MemCanvas.app" "$P/MemCanvas.app"
hdiutil detach "$P/mount"
codesign --verify --deep --strict "$P/MemCanvas.app"
for f in memcanvas-desktop memcanvas-sidecar; do cmp "$A/Contents/MacOS/$f" "$P/MemCanvas.app/Contents/MacOS/$f"; done
```

DMG 校验、原包及镜像副本深度严格验签通过，两份应用内容树及可执行文件一致。PyInstaller 产物独立冒烟 HTTP、MCP 与 EOF 退出通过，首次 ready 14.540 s。最终 DMG 副本按上一批采样器另测，从创建内置引擎进程到 ready 首次 **901.7 ms**，随后五次 341.8、328.7、350.4、342.7、308.7 ms，中位数 **341.8 ms**。均为新进程，共用临时 HOME，未清系统缓存。每次随后验证授权工作区请求与正常退出。该数据仅描述引擎握手。

```sh
PY="$PWD/.venv/bin/python"
cp openspec/changes/agent-first-desktop-workbench/evidence/desktop-shell/probe/{sample.py,probe.swift} "$P/"
cp openspec/changes/minimal-chat-first-workbench/evidence/background.swift "$P/"
(cd "$P" && "$PY" - "$A" <<'PY'
from sample import engine, q, statistics
from pathlib import Path
import hashlib, sys
for app in (Path(sys.argv[1]), q / "MemCanvas.app"):
    h = hashlib.sha256()
    for p in sorted(app.rglob("*")):
        if p.is_symlink() or p.is_file():
            data = b"L" + str(p.readlink()).encode() if p.is_symlink() else b"F" + p.read_bytes()
            h.update(p.relative_to(app).as_posix().encode() + b"\0" + hashlib.sha256(data).digest())
    print(h.hexdigest())
home = q / "sample-home"
home.mkdir()
ms = [engine(app, home)["ready_ms"] for _ in range(6)]
print(ms, statistics.median(ms[1:]))
PY
)
(cd "$P" && swiftc probe.swift -o probe && swiftc background.swift -o background && MC_CHECK_BOT_CANVAS=1 ./background)
```

[后台启动器](evidence/background.swift)仅启动临时目录里的副本，使用隔离 HOME、CFFIXED_USER_HOME 和 `activates=false`，只向该 PID 运行旧版 AX 探针。进程启动并在临时目录创建了工作区（独立复核确认 `AXIsProcessTrusted() == true`，且 `.memcanvas/default_workspace/memcanvas.db` 与 `workspace.json` 已正常初始化）。但在 `activates=false` 未激活状态下，macOS 辅助功能对 `AXEnhancedUserInterface` 返回 `-25208` 且未暴露 `AXWebArea`，因此后台探针超时，未强制前台激活。原生输入、快捷键、窗口内设置及画布交互仍待前台复核，浏览器回归已单独通过。
