# MemCanvas v0.6 架构验收记录

2026-12-21 · macOS arm64 · `architecture-modernization-v06` · R4（5.1–5.4）

验收对象为当前工作树，包含前几轮未提交实现。Git HEAD 为 `24ae68a`，不能代表 v0.5。版本号沿用仓库的 `0.3.0`，v0.6 指本次架构变更。按交接要求保留 [任务表](tasks.md) 16/20，待主线程独立审查。没有提交、推送、安装或替换应用。测试只用临时目录、测试数据库副本和离线 CLI 夹具，未调用付费模型。

## 1. 架构度量

v0.5 的源码基数取自 [设计记录](design.md) 的现状扫描，未重新构建旧版本。v0.6 用工作树实际文件统计物理行，含空行与注释。Python 取 `packages/**/*.py`，前端取 `apps/desktop/src/**/*.{ts,tsx}`，排除 `*.test.*` 与 `*.generated.*`。不计研究包、测试、E2E、CSS、Rust、构建产物和工具脚本。原扫描未留逐文件清单，跨版本差值按设计基数计算。

| 范围 | v0.5 | v0.6 | 净减少 |
|---|---:|---:|---:|
| 产品 Python | 36,378 | 33,230 | 3,148 |
| 手写 TS / TSX | 38,450 | 36,526 | 1,924 |
| 手写合计 | 74,828 | 69,756 | 5,072（6.78%） |
| 含新增生成类型 355 行 | 74,828 | 70,111 | 4,717（6.30%） |

总量净减超过 4,500 行。若按整套产品源码理解提案中的 35%–40% 减重预期，实测未达到。各入口拆出的子模块已经计入总量，入口缩短不能直接相加当作删除量，也无法从最终工作树单独推断 R1 的净减量。

| 入口物理行 | v0.5 | v0.6 |
|---|---:|---:|
| app.py / run_manager.py | 2,325 / 1,222 | 137 / 82 |
| client.ts / types.ts | 1,377 / 1,806 | 26 / 33 |
| CanvasBoard.tsx / useCanvasStore.ts | 2,283 / 1,485 | 326 / 54 |
| NodeInspectorTab.tsx / ApprovalReviewCard.tsx | 1,176 / 1,025 | 218 / 221 |
| TaskPlanWorkbench.tsx | 1,529 | 177 |

棘轮记录按 R0 门禁日志、R2 启动时基线、R2 完成日志、R3 完成日志与本轮两次门禁统计。超限条目是现存豁免文件数，预算按有效行计算。新增 Python / TS ≤350、TSX ≤400、测试 ≤800。

| 项目 | R0 | R1 后 | R2 后 | R3 后 | R4 后 |
|---|---:|---:|---:|---:|---:|
| max-lines.baseline | 59 | 53 | 46 | 39 | 39 |
| frontend-boundaries.baseline | 20 | 20 | 20 | 0 | 0 |

最终扫描 455 个文件，现存豁免减少 20 个（33.9%），M2 测试上限由 1,450 收紧到 1,448。前端禁用事件与热 Map 整表订阅均 0，包边界扫描 151 个文件，0 错误。OpenAPI 为 122 个路径、138 个 HTTP 操作、273 个组件 Schema。其中项目接口占 9 个路径、14 个操作。操作按 OpenAPI 的 HTTP 方法键计数，设计记录的 139 条路由采用不同口径。重新导出和独立门禁均确认 JSON 与 TS 无漂移。

### 分包

单位为 gzip 字节。v0.5 取[上一轮分包记录](../minimal-chat-first-workbench/evidence/bundles.txt)的首组数据。静态闭包以 `check-chat-bundle.mjs` 解析构建产物的静态导入和再导出，逐文件压缩去重求和。

| JS | v0.5 | v0.6 | 变化 |
|---|---:|---:|---:|
| HTML 入口静态闭包 | 295,997 | 294,361 | −1,636 |
| BotHome 静态闭包 | 383,207 | 382,223 | −984 |
| BotHome 单包 | 84,060 | 84,714 | +654 |
| TaskPlanWorkbench | 18,325 | 19,939 | +1,614 |
| RepoPage | 12,162 | 12,146 | −16 |
| vendor-flow | 43,057 | 43,055 | −2 |
| vendor-elk | 438,436 | 438,436 | 0 |

四个重包都能动态到达，HTML 入口、两个 index 和 BotHome 的静态闭包均未引入这四包。Vite 仍提示大于 500 kB 的块，以及 useAgentThreadsStore 同时被静态和动态导入。

## 2. 场景与回归

- **5.1 历史兼容**。[迁移夹具](../../../tests/r4_fixture.py) 使用前轮由 v0.5 sidecar 初始化、用历史接口填充的 [SQLite 压缩副本](../../../tests/fixtures/v05-project.db.gz)，压缩文件 SHA-256 为 `d17d1eb0bcd92d81edcb5ba6ab10f1cd29f08752b5d5517fa05267d65386b85d`。仅在取基准前重定向临时 Git 路径和基准提交。含 FTS、影子表与 SQLite 内部表共 49 表、60 行，迁移新增 projects 表。按每表原列的行值序列化后比较排序的 SHA-256 列表，保留重复行，排除新列 project_id。两次打开及历史 HTTP 查询后均相同。五张主表指向同一默认项目，两个画布、会话、旧计划、运行、快照、工作树分支和 MCP 均可访问，外键检查为空。最后一张表回填注入失败时，项目表、列与回填一并回滚。备份恢复允许原触发器，拒绝同名但正文改变的触发器，未落地失败目标。
- **5.2 项目工作台**。[项目 E2E](../../../apps/desktop/e2e/projects.spec.ts) 从零画布启动，自动生成唯一默认图和可输入的协调者会话。普通文件夹通过只读 CLI 读取 policy.txt，采纳原文并生成 v1。Alpha → Beta → Alpha 验证会话、草稿、记忆和对话内容。另测历史会话标签切回恢复，以及 Git 项目待审批运行切走后隐藏、切回继续审批和回答。M2 的无项目 ID 旧服务空列表仍保留手动建图回退。Smoke 通过显式扫描验证目录节点、文件与资产预览。P4 检查并行工作者、静默代答、复核、追问与记忆。1024×680、1440×900 各测明暗两种主题，所断言的页面与聊天区域无横向溢出。
- **5.3 MCP**。[R4 回归](../../../tests/test_r4_projects.py) 核对全部工具的 project_id 声明。overview 按项目、画布、二者组合结果全等，与桌面均只返回 accepted 节点、最新版本 1。compile 三次 report.cache_hit 依次为 false、true、true，其余字段全等。待审、已拒绝和已取代内容未进入结果。跨项目组合拒绝，MEMORY.md 隔离。独立包内 stdio 另测初始化、10 个工具声明、按项目新建画布以及双寻址 overview 全等。

### 最终运行

以下命令从仓库根目录执行，临时环境避免研究依赖污染产品验证。

```sh
D=$(mktemp -d)
uv run --frozen --no-group research python scripts/export_openapi.py && node scripts/gen_openapi_types.mjs
uv run --frozen --no-group research pytest tests/test_r4_projects.py -ra
uv run --frozen --no-group research pytest -m "not research" -ra
UV_PROJECT_ENVIRONMENT="$D/clean" uv run --frozen --no-group research pytest -m "not research" -ra
UV_PROJECT_ENVIRONMENT="$D/research-env" uv run --frozen --group research pytest -m research -ra
(cd apps/desktop && npm test && npm run build && npx playwright test)
python3 scripts/ratchets/run_all.py --prune
python3 scripts/ratchets/run_all.py --require-dist
openspec validate architecture-modernization-v06 --strict
```

| 验证 | 结果 |
|---|---|
| R4 定向 pytest | 4 通过 |
| 产品与 MCP | 339 通过，8 未选，145.43 s |
| 独立干净产品环境 | 339 通过，8 未选，123.97 s |
| 研究组 | 102 通过，339 未选，27.36 s |
| Vitest | 42 文件，219 通过，14.18 s |
| 生产构建 | tsc -b 与 Vite 通过，Vite 9.21 s |
| Playwright | 24/24 通过，单 worker，2.1 min。Bot Home 2、Codex 1、M2 13、P4 2、Projects 3、Smoke 3 |
| 棘轮 | prune 5/5，require-dist 5/5 |
| OpenSpec strict | valid |

原有 .venv 仍安装 fastembed、numpy、sklearn、umap，三个产品包导入时均未加载。临时干净环境验证上述四包及 memcanvas_eval 都不可发现且未加载。pytest 报 Starlette TestClient 使用 httpx 的弃用提示。首跑研究组导入旧 sqlite_store 的 FTS 辅助函数失败，已改用拆分后的 sqlite_values。首轮浏览器测试暴露旧画布名称、旧空库回退和默认扫描假设，本轮分别校正并补测新路径。新增断言曾使 M2 文件超过原上限 1 行，提取旧服务模拟后收紧基线。

## 3. 隔离 macOS 包

产物根目录为 `/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/arch-v06/release/bundle`。未访问已安装应用、旧构建目录或个人工作区。Tauri 使用本轮已完成的生产构建，跳过重复前端编译。复跑构建前后 index.html 与两份契约的 SHA-256 一致。

| 相对路径 | SHA-256 |
|---|---|
| macos/MemCanvas.app 内容树 | `d5651817c52729f96a56e6b0f6e8b72bb296e29ffdddc3cfc1bd4bf003f35cdd` |
| dmg/MemCanvas_0.3.0_aarch64.dmg | `d8d011d0eed56bc7649b800ebc52b0674297c96249ba9961f50c47a1c4eda58d` |
| macos/MemCanvas.app/Contents/MacOS/memcanvas-desktop | `a792bb93af7ba0b634407b2c11f6234661282848f6d9b65790d194d1057d750c` |
| macos/MemCanvas.app/Contents/MacOS/memcanvas-sidecar | `d39fb05f46af9a4f7618606bf3a52dfacf4a1649ac9db9f1d0bb55f737dc8a6a` |

Tauri 报告 APP 50.38 MiB、DMG 27.28 MiB。原包和 DMG 只读挂载后复制的应用均通过深度严格验签，内容树相同，两个可执行文件分别逐字节一致。DMG 校验为 VALID。使用 ad hoc 签名，未做 Developer ID 签名、Apple 公证或外部分发验证。

```sh
export CARGO_TARGET_DIR=/Users/linkwind/Code/MemCanvas/apps/desktop/src-tauri/target/arch-v06
T="$CARGO_TARGET_DIR"
UV_PROJECT_ENVIRONMENT="$D/pack-env" uv run --frozen --no-group research --no-dev --with pyinstaller python scripts/build_sidecar.py --onedir --smoke-test --output-dir "$T/binaries"
sed 's|: "binaries/|: "target/arch-v06/binaries/|g; 1a\
  "build": {"beforeBuildCommand": ""},
' apps/desktop/src-tauri/tauri.sidecar.macos.conf.json > "$T/isolated.json"
(cd apps/desktop && CI=true CARGO_BUILD_JOBS=4 npm run tauri -- build --config "$T/isolated.json" --bundles app,dmg --ci)
B="$T/release/bundle"
A="$B/macos/MemCanvas.app"
I="$B/dmg/MemCanvas_0.3.0_aarch64.dmg"
P=$(mktemp -d "${TMPDIR}arch-v06.XXXXXXXX")
codesign --verify --deep --strict --verbose=2 "$A"
hdiutil verify "$I"
shasum -a 256 "$I" "$A"/Contents/MacOS/memcanvas-*
mkdir "$P/mount"
hdiutil attach -readonly -nobrowse -mountpoint "$P/mount" "$I"
ditto "$P/mount/MemCanvas.app" "$P/MemCanvas.app"
hdiutil detach "$P/mount"
codesign --verify --deep --strict --verbose=2 "$P/MemCanvas.app"
for f in memcanvas-desktop memcanvas-sidecar; do cmp "$A/Contents/MacOS/$f" "$P/MemCanvas.app/Contents/MacOS/$f"; done
```

内容树摘要沿用 v0.5 算法。按相对路径排序，对每个常规文件的 `F + 文件字节` 或符号链接的 `L + 链接目标 UTF-8` 取 SHA-256 原始摘要。将 `相对 POSIX 路径 UTF-8 + NUL + 原始摘要` 顺序拼接再取 SHA-256。未纳入时间戳和权限。

### 启动与系统边界

PyInstaller 构建目录独立冒烟 HTTP ready、MCP 握手和 stdin EOF 退出通过，首次 ready 28.179 s。以下数据取最终镜像副本，沿用[历史采样器](../agent-first-desktop-workbench/evidence/desktop-shell/probe/sample.py)的 engine 方法，在授权工作区请求前增加一次 GET /api/health。每次新建进程，共用新临时 HOME 和 CFFIXED_USER_HOME，使用随机令牌和回环端口，未清系统磁盘缓存。冷启动指该副本在这份新 HOME 的首次运行。

| 毫秒，自启动进程计时 | 首次 | 热 1 | 热 2 | 热 3 | 热 4 | 热 5 |
|---|---:|---:|---:|---:|---:|---:|
| stdout ready | 1,272.1 | 427.8 | 466.5 | 489.7 | 448.5 | 455.0 |
| 完成健康与工作区请求 | 1,366.6 | 500.0 | 538.0 | 564.4 | 522.1 | 531.5 |

热启动 ready 中位数 **455.0 ms**。6/6 健康检查返回 HTTP 200、status=ok、version=0.3.0。6/6 授权工作区请求返回 200 且路径位于临时 HOME，关闭 stdin 后全部正常退出。计时仅覆盖引擎，不含 UI 可交互时间。

后台原生探针使用[不激活应用的启动器](../minimal-chat-first-workbench/evidence/background.swift)，仅保留 [AX 探针](../agent-first-desktop-workbench/evidence/desktop-shell/probe/probe.swift)定位输入框之前和定位本身的代码。发现“任务描述” AXTextArea 时应用仍在后台（frontmost=false）。未设置焦点、发送键鼠或触发原生菜单。完整桌面键鼠交互和真实 CLI 账号调用均未验证。

## 4. 文件范围与复核重点

相对于 R4 启动时的本地源码副本，下列路径按目录归组。完整 Git 工作树还含 R0–R3 和更早变更，不宜直接按 git status 归属本轮。

- `packages/memcanvas-core/src/memcanvas/` 下的 `engine/{export_backup,lint,scope}.py` 和 `storage/{automation_schema,canvas_repo,capsule_repo,project_repo,schema,sqlite_connection}.py`。
- `packages/memcanvas-server/src/memcanvas_server/` 下的 `app.py`、`state.py`、`project_context.py`、`contracts/workspace.py`、`orchestration/{automation,coordinator,drafting,routes,tasks}.py`、`routers/{canvas,memory,project_api,projects,sessions}.py`、`runtime/event_bus.py`。契约为 `packages/memcanvas-server/openapi.json`。
- `packages/memcanvas-mcp/src/memcanvas_mcp/{project_resolver,server}.py`。
- `apps/desktop/src/` 下的 `api/{client,memoryApi,schema.generated,sessionApi,transport,workspaceApi}.ts`、`features/bots/{AdoptAnswer,BotHome,ProjectPicker,Timeline,WorkspaceRail}.tsx`、`features/bots/{deskReading,useDeskNavigation}.ts`、`features/modals/WorkspaceModal.tsx`、`runtime/runtimeSync.ts`、`stores/projectNavigation.ts`。
- `tests/{r4_fixture,test_r4_projects}.py`、`tests/fixtures/v05-project.db.gz`、`apps/desktop/e2e/{engine,m2-coordination.spec,projects.spec,smoke.spec}.ts`、`apps/desktop/e2e/fixtures/{codex_cli,m2_server}.py`。
- 收尾另修 `research/memcanvas-eval/src/memcanvas_eval/backends/filesystem_backend.py`，收紧 `config/ratchets/max-lines.baseline`，新增本记录。

审查时建议优先检查项目上下文随异步运行传播、双寻址冲突校验、旧库迁移事务、备份触发器白名单和切换时未完成审批归属。旧库验证覆盖所列夹具。项目会话、任务和记忆的默认寻址指向主图，其他图仍可通过其画布 ID 访问。草稿与阅读状态验证范围为同一窗口内来回切换。
