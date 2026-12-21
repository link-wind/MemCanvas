# Orca UI 与界面设计体系调研笔记（面向 MemCanvas 视觉升级）

> 调研来源：`/Users/linkwind/Code/orca`（`docs/STYLEGUIDE.md`、`docs/styleguide/{color,components,native-chat,ux-rules,ux-review-rubric}.md`、`src/renderer/src/assets/{main,text-shimmer}.css`、`src/shared/styles/scrollbar-sleek.css`、`config/oxlint-design-system.json`）  
> 对照基线：MemCanvas v0.7（`apps/desktop/src/styles/app.css`、`features/bots/desk.css`、`features/chat/{chat-tokens,composer/composer}.css`、`features/settings/settings.css`）

---

## 1. Orca 界面设计的核心美学哲学

Orca 的第一条设计原则非常凝练：**Monochrome and quiet（单色、静谧、退后一步）**。

> Chrome 用绝对中性的黑白灰承托框架；色彩严格保留给**状态语义**（画布节点/Git 变更/待审批/危险操作/焦点环）。界面本身作为思考、对话、代码与知识图的容器，应当主动后退，让内容成为唯一焦点。

这套哲学通过以下 **7 项可工程化的视觉机制**落地：

### 1.1 壳框 + 圆角浮起工作卡片（Shell Frame + Floating Workspace Card）
- 侧栏、顶栏、底栏共享同一块柔和中性灰壳框 `--shell-frame`（浅色 `#f5f5f5`，深色 `#171717` / `#2a2a2a`）。
- 主工作区（对话流、画布、分屏编辑器）以**圆角发丝边卡片**（`--shell-card-radius: 8px`、`1px` `--sidebar-border`）浮起在壳框之上，四周保持精致缝隙或无缝衔接（`data-flush-edges` 避免双线叠加）。
- 全页视图（Settings / Activity / Empty Landing）则不套卡片，保持平铺呼吸感。

### 1.2 无下划线胶囊标签（Pill Tabs）与聚焦态区分
- 摒弃传统浏览器的直角竖线分割与底边粗黑线；标签采用轻量 `rounded-md` 胶囊（`--pill-height: 26px`），高度克制在 `36px` 标签带内。
- 激活胶囊不是硬编码颜色，而是 `color-mix(in srgb, var(--foreground) 14%/20%, var(--tab-active-base))`；悬停是 `5%–6%` 极轻混合；非聚焦分屏通过降低胶囊混合度（`30%–35%`）传达层次，绝不整块变灰。

### 1.3 单一中性基底 + `color-mix()` 全自动明暗派生
- **拒绝多套色板打架**：全局 chrome 严格走纯中性灰（浅 `#fff / #f5f5f5 / #e5e5e5 / #0a0a0a`；深 `#0a0a0a / #171717 / #262626 / rgb(255 255 255 / 0.07)`），零冷蓝或紫灰偏色，让领域语义色（如 MemCanvas 的 8 色矿物知识卡片与 Git diff）更纯净高级。
- 所有对话派生面全部按比例混合，自动保明暗对比度：
  - 用户气泡面：`--chat-user-mix`（浅 4% / 深 7%）+ 边框 `7% / 6%`
  - 代码块面：`--chat-code-mix`（浅 2% / 深 3.5%）
  - 行内代码：`--chat-inline-code-mix`（浅 4% / 深 6%）+ 边框 `9% / 8%`
  - 对话框面：`--chat-composer-mix`（浅 0% / 深 4%）+ 边框 `11% / 9%`
  - 选中文本高亮：链接色混入画布 `30% / 40%`，文字保持全前景色（≥ 4.5:1）。
- 使用 `rgb(from color-mix(...) round(nearest, r - 0.01, 1) ...)` 将混合色对齐整 8-bit 通道，彻底消灭 Chromium 合成层边缘的 0.5 级色差接缝。

### 1.4 严格三层海拔 + 毛玻璃浮层（3-Tier Elevation + Glass Popovers）
1. **Level 1（默认面）**：`1px` 发丝边，零阴影，覆盖 90% 界面元素。
2. **Level 2（嵌卡/描边按钮）**：`shadow-xs` + 单 Token 发丝边。
3. **Level 3（浮层菜单/命令面板/气泡）**：`shadow-floating`（`0 10px 24px rgb(0 0 0 / 0.18)`）+ 半透明毛玻璃表面 `--floating-surface`（浅 `rgba(255,255,255,0.82)`、深 `rgba(0,0,0,0.72)` + `backdrop-filter: blur(12px)`）+ `--floating-border`（`14%` 黑/白边）+ 明确分隔线 `--menu-separator`（`7% / 10%`），在 `prefers-reduced-transparency` 下自动退化为不透明面。

### 1.5 对话流五级字阶与微光工作状态（Native-Chat Typography & Shimmer）
- 严格收敛为 **5 档字阶**：正文 `14px`（或可调 `13px–15px`）、UI 列表行 `13px`、次级/代码/路径 `12px`、分组眉标 `11px`（`font-semibold uppercase tracking-wider`）、徽章 `10px`。
- Markdown 标题与加粗继承正文色，仅靠字重区分层级，不跳色喧宾夺主。
- **实时微光状态（`text-shimmer.css`）**：Agent 执行中（`处理中 12s`）给文本叠加柔和的线性扫光动画（`2s linear infinite`，`prefers-reduced-motion: reduce` 自动静止），让「正在思考/执行」既有生命力又不刺眼。

### 1.6 静默精致滚动条 + 统一列表四态 + 内聚焦环
- 全局统一 `.scrollbar-sleek`（透明轨道、细中性拇指、悬停渐显，侧栏保留稳定宽度防布局抖动）。
- 所有列表行统一四态：**静息透明 → 悬停 `accent` → 键盘高亮（带 `inset` 细环，避免浅色模式下看不清）→ 持续当前项（`accent` + `data-current="true"`）**。
- 滚动容器内的全宽行使用内聚焦环（`outline-offset: -2px` / `ring-inset`），永不被 `overflow: hidden` 裁切。
- 折叠箭头统一置于分组标题**左侧**，同列对齐，展开向下、收起向右。
- 取消 / 关闭 / 忽略等退路按钮一律 `ghost` 静音呈现，不标红、不加快捷键徽章。

### 1.7 设置页卡片化分组与收敛密度（`SettingsGroup`）
- 设置页与主界面共享同一套中性色板，内容列宽封顶 `720px`（两侧至少 `32px` 留白）。
- 每组设置放进圆角发丝边卡片（`SettingsGroup`）：外置 `15px` 分组标题，卡片内统一 `20px` 左右内边距与 `1px` 行分隔线，行高紧凑利落（`~44px`），辅助说明限一行只讲「是什么」。

---

## 2. MemCanvas 当前 UI 深度诊断（对照 Orca 发现的 6 大差距）

| 维度 | MemCanvas 现状问题 | 借鉴 Orca 后的升级方向 |
|---|---|---|
| **1. 色板割裂（最高优先级）** | 存在 **3 套互不统一的调色盘**：`app.css` 偏冷蓝灰（`oklch(..., 255)`）、`desk.css` 自写纯灰（`#f1f1f2 / #292929`）、`settings.css` 另写紫蓝暗色（`#11121b / #1e1f2e / #313244`）。在工作台、画布、设置间切换时色温跳变明显。 | 收敛为**唯一纯中性单色 chrome 底座**（浅 `#fff / #f5f5f5 / #e5e5e5`，深 `#0d0d0e / #171718 / #242426 / rgb(255 255 255 / 0.08)`），保留 MemCanvas 标志性的 **8 色矿物知识卡片**作为画布内容色彩焦点。 |
| **2. 壳层与标签陈旧** | 三栏由 1px 直线硬切；`.desk-tab` 是 `39px` 高直角竖线格子 + `2px` 底部粗横线，视觉像旧式浏览器标签。 | 引入 **Shell Frame + 圆角主工作区卡片**；顶栏升级为 **Pill Tabs**（`26px–28px` 胶囊 + `color-mix` 激活态 + 无竖线/无底粗线），保留 macOS 交通灯 `76px` 安全区。 |
| **3. 浮层与阴影层级不统一** | `.mc-float`、`SelectMenu`、`ActionMenu`、`Dialog` 与 Toast 各自写死阴影和不透明背景，缺少层次与通透感。 | 确立**严格 3 层海拔 Token**（`--shadow-xs` / `--shadow-floating` / `--floating-surface` + `backdrop-filter: blur(12px)` + `--floating-border` + `--menu-separator`），所有 Popover/补全菜单/右键菜单/下拉框统一换装。 |
| **4. 对话流与工作态质感** | `TurnWorkingStatus` 仅用静态小黄点+灰字；行内代码、代码块、用户气泡与停靠卡的边/底对比度不够细腻；滚动条多处混用。 | 接入 Orca 同款 **微光 Shimmer 工作状态**（尊重 `reduced-motion`）、`color-mix` 对话五层表面配比、精致 `.scrollbar-sleek` 统一滚动条，以及停靠式 `DockedPromptCard` / `ComposerTrayStack` 的统一卡片语言。 |
| **5. 侧栏与资源栏层次** | Bot 卡片与任务行选中态各自定义（`--bot-selected-border` 硬描边）；分组标题视觉层级偏平；部分区域字号在 `12 / 12.5 / 13 / 14 / 15` 间漂移。 | 统一侧栏/资源栏为 **无硬边框柔和行态**（静息透明、悬停 5%、选中 `color-mix` 胶囊+明确前景色），收敛字阶与前置折叠箭头对齐，优化空状态与「等你处理」视觉权重。 |
| **6. 设置页与主工作台脱节** | `settings.css` 独立紫蓝配色、大段空白横线堆叠（`min-height: 65px`），与 Orca 的 `SettingsGroup` 卡片分组相比略显散乱。 | 移除独立紫蓝覆盖，与全局纯中性 Token 对齐；将设置项收束为 `720px` 居中 `SettingsGroup` 圆角发丝边卡片，紧凑行高并统一样式细节。 |

---

## 3. 建议的下一阶段规划：`orca-ui-polish-v061`（v0.61，分 3 个阶段）

保持 **0 业务逻辑改动、0 后端改动、0 新增 npm 依赖、全部 26 项 Playwright & 231 项 Vitest & 5/5 架构棘轮持续全绿**：

- **U0：统一设计 Token 底座、纯中性色板、毛玻璃浮层与精致滚动条**
  - 沉淀 `docs/UI-STYLEGUIDE.md`（MemCanvas 视觉与交互规范）；
  - 统一 `app.css`、`desk.css`、`chat-tokens.css`、`composer.css`、`settings.css` 的中性色板、3 层海拔、毛玻璃浮层（`--floating-surface` / `--shadow-floating`）与 `.scrollbar-sleek` 滚动条；
  - 彻底消除设置页独立紫蓝配色与主工作台色温跳变，完整保留画布 8 色矿物卡片。
- **U1：工作台壳层、胶囊标签、侧栏节律与对话流微光打磨**
  - 主工作台升级为 **Shell Frame + 圆角主内容卡片** + **Pill Tabs**（保留全部 `data-active` / `aria-pressed` / macOS `76px` 规则）；
  - 统一左侧栏 Bot/任务/会话行态、前置折叠箭头与右侧资源栏视觉层级；
  - 给 `TurnWorkingStatus` 加入可降级的 Orca 微光 Shimmer，精修对话正文排版、用户气泡、行内/块级代码、停靠审批卡与排队托盘的视觉一致性与微交互过渡。
- **U2：设置页 `SettingsGroup` 卡片化、双主题视觉走查与对比度/溢出验收**
  - 设置页改造为 `720px` 居中 `SettingsGroup` 卡片分组结构；
  - 用 Playwright 实拍 **明/暗双主题 × 1440/1024/320 视口**（主页、对话流+排队托盘+停靠审批、内联 Popover、并排分屏、画布、设置页）逐屏对照 Orca `ux-review-rubric` 视觉审查与像素打磨；
  - 全量回归 + 棘轮 5/5 + 视觉审查报告归档。
