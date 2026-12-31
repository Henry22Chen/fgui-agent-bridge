# FairyGUI Agent Bridge

通过 MCP (Model Context Protocol) 或 CLI，让 AI 编程 Agent（如 Cursor、Claude、Codex、VS Code 等）以结构化指令直接操作 FairyGUI Editor，实现自动拼 UI 界面、动效制作与一键发布。

- **版本**：`0.21.5`
- **队列协议**：`2.0`
- **已验证 FairyGUI Editor**：`6.1.4`
- **通信方式**：本地 JSON 队列 + MCP stdio
- **MCP 工具数**：129；完整参数与布局枚举见 [当前能力参考](.agents/skills/fgui-agent-bridge/references/current-capabilities.md)

> **说明**：Bridge 仓库与业务 FairyGUI 工程分开存放。FairyGUI 工程只需安装轻量插件；在宿主 IDE 中可按需安装 Skill 提高 AI 操作准确率。

业务项目可在根目录放置 [FairyGUI Editor 操作规范](FairyGUI-Editor-操作规范.md)，由 `AGENTS.md` 引用，在需要操作 FairyGUI 工程时检查环境、按需加载技能。

后续能力按版本安排，见[版本计划总览](docs/roadmap/README.md)；各版本的实施与验收状态以总览为准。

---

## 🏗️ 工作原理

```mermaid
graph LR
    Agent["AI Agent / IDE<br>(Cursor / Claude / Codex / VSCode)"] 
    -->|MCP stdio| Bridge["FairyGUI Agent Bridge<br>(Python CLI / MCP Server)"]
    Bridge -->|读写 .agent/ 队列| Plugin["Editor 插件<br>(plugins/agent-bridge)"]
    Plugin -->|FairyGUI API| Editor["FairyGUI Editor<br>(运行中的 UI 工程)"]
```

---

## 💡 AI 使用示例

安装完成后，在支持 MCP / Skill 的 AI 对话框中直接输入类似以下指令：

- `帮我制作一个登录界面，包含账号输入框、密码输入框和登录按钮`
- `根据蓝湖 MCP 导出的切图帮我拼出这个背包界面`
- `帮我给 MainMenu 界面的 StartBtn 添加一个弹出的缩放动画效果`
- `帮我检查当前界面的大图图集设置，保存并发布 Lobby 包`

> 若安装了 Skill，也可以通过 `/fgui-agent-bridge 帮我制作一个登录界面` 精准触发。

---

## 依赖要求

Windows 连接会核对插件报告的当前工程目录、PID、进程启动时间及真实 Editor exe；不会凭窗口标题或启动参数复用进程。请求使用 `.agent/instances/<PID>-<启动时间>/` 独立队列，其他窗口不能抢走指令。工程关闭、切换或插件卸载时，原实例记录会标记离线。

部分 IL2CPP 编辑器支持读取当前 PID，但不支持 `.NET Process.StartTime`，插件会通过官方 `ProcessUtil.Start` 在初始化时运行一次隐藏的 Windows PowerShell 只读身份探针。探针只查询编辑器提供的 PID，客户端仍独立核对真实 Editor exe 和启动时间；探针失败会记录 `editorIdentityError` 并拒绝复用，不继续开窗。

慢响应和超时不会启动新进程。已有进程身份不明、目标工程有多个实例时会明确报错，请手动确认并保留目标实例；不会自动切换其他工程。仅在没有 FairyGUI 进程时允许带目标工程参数首次启动，并用跨会话锁及 30 秒冷却防止重复启动。

从 `0.8.8` 升级时须同步插件、重新加载目标工程，并重启使用 Bridge 的 MCP 会话。实例队列使用协议 `2.0`，旧协议明确拒绝，避免新旧队列混用；不要反复重试旧会话，也不要为重载而强行结束持有未保存文档的 Editor。

- Python `3.10+`
- [uv](https://docs.astral.sh/uv/) 包管理器
- FairyGUI Editor（推荐 `6.1.4`）

---

## 🚀 安装指南

安装源：[Henry22Chen/fgui-agent-bridge](https://github.com/Henry22Chen/fgui-agent-bridge)。Bridge 放在本机固定工具目录，与业务 FairyGUI 工程分开；同一开发者的多个工作副本可复用一份安装。Codex 推荐将本机启动信息放在用户级配置，将工程相对路径放在项目级配置。

当前发布版本为 `0.21.5`，对应 Git 标签 `v0.21.5`。优先遵循业务项目明确指定的发布标签；未指定时使用本节的发布版本。安装来源必须包含标签，不能以默认分支或开发分支替代固定版本。

`0.21.5` 新增独立 Spine 资源导入/更新能力 `fgui_import_spine`（CLI：`import-spine`，不依赖外部插件，支持 `.skel`/`.skel.bytes`/`.json` + `.atlas.txt`/`.atlas` + 单页/多页 PNG 隔离临时目录导入、改名时自动重写 atlas 页引用、`replace` 原路径安全覆盖保留 `itemId`/引用、默认自动重算包围盒锚点并写入 `package.xml`），新增包列表刷新重载能力 `fgui_reload_package`（CLI：`reload-package`，拒绝脏文档、可选卸载缓存、经原生 `App.RefreshProject()` 刷新并返回单包或全工程增删改差异），并扩展内置独立 `fgui_fix_spine_anchor` 支持 Spine `4.0~4.2` `.skel` 与 `.json`；共 129 个 MCP 工具，协议仍为 `2.0`。

`0.21.4` 新增同包/跨包整组件及资源克隆能力 `fgui_copy_resource`（CLI：`copy-resource`，同包走 `FPackage.DuplicateItem`，跨包走原生 `CopyHandler(..., isMove=false)`，默认 `dependency_mode="same_package_unexported"` 携带未导出同包依赖，支持 `target_name`、`exported` 与冲突策略并校验目标落盘与源包完好），同时补齐组件根节点 `customData` / `remark`（FairyGUI 根组件自定义数据统一落盘为 XML `<component remark="...">`，运行时对应 `GComponent.baseUserData`）及直属对象 `customData` 的读写与磁盘 XML 持久化校验（接入 `get/set_container_settings`、`get_objects`、`set_properties`、`set_property`、`verify_document` 及 `apply_batch`）；共 127 个 MCP 工具，协议仍为 `2.0`。

`0.21.3` 新增创建包能力 `fgui_create_package`（CLI：`create-package`），经原生 `FProject.CreatePackage` 在工程内新建包，支持 `error` / `reuse` / `auto_rename` 冲突策略、大小写及磁盘残留目录碰撞校验，默认保存包与工程并回读校验 `package.xml`；共 126 个 MCP 工具，协议仍为 `2.0`。

`0.21.2` 新增通用资源移动与包登记同步能力 `fgui_move_resource`（CLI：`move-resource`），支持同包目录整理（保留稳定 `itemId` 与 `ui://` URL）及跨包资源迁移（经原生 `CopyHandler` 同步更新工程引用并可按需携带同包依赖），写前检查脏文档、冲突（含大小写碰撞）与目录循环，默认保存涉及包的 `package.xml` 并执行磁盘与登记回读校验；共 125 个 MCP 工具，协议仍为 `2.0`。

`0.21.1` 补齐原生 `loader3d` 创建与布局编辑（`create_object` 支持 `loader3d`、`get/set_loader` 支持 `loader3d` 布局）、控制器页面 `<remark>` 备注完整读写（`get_controllers` / `create_controller` / `add_controller_page` / `set_controller_properties`），以及新增 `fgui_convert_object`（就地转换直属 `image`/`loader`/`component`/`loader3d`，保留稳定 ID、显示层级、外层几何与 Gear/Relation），共 124 个 MCP 工具；协议仍为 `2.0`。

`0.21.0` 扩展十类结构化 Gear，新增 remove_gear，支持 look、animation、font_size、Display2、百分比 XY 和有名缓动补丁，共123工具。删除整项并解绑，保留当前普通显示值，实际显隐由剩余 Gear 决定。详见[Gear 生命周期](.agents/skills/fgui-agent-bridge/references/gear-lifecycle.md)。

`0.20.0` 新增控制器引用预览、重命名/删除、页面删除/重排、联动重排六个工具，扩展首页与有名跟随模式，共 122 个 MCP 工具；协议仍为 `2.0`。保留稳定页面 ID，写前拒绝外部/未知引用，显式 local 策略同步改名或清理本地引用。详见[控制器生命周期](.agents/skills/fgui-agent-bridge/references/controller-lifecycle.md)。

`0.19.1` 将编辑临时文件统一放在当前 FGUI 工程的 `.agent/tmp/<任务名>/`，该约定随固定标签和 Skill 一起安装；工具数仍为116，协议仍为 `2.0`。

`0.19.0` 新增 ProgressBar、Slider、ComboBox 专用读写六个工具，共 116 个 MCP 工具，协议保持 `2.0`。明确区分共享定义和实例覆盖，支持完整范围校验、有名选项清单、默认显示、资源/控制器绑定与批量实例写入。详见[控件设置](.agents/skills/fgui-agent-bridge/references/widget-settings.md)。

组件实例属性能力需要 Bridge 和插件 `0.11.0`，新增接口见[组件属性说明](.agents/skills/fgui-agent-bridge/references/component-properties.md)。升级后重新加载插件及 MCP 会话，并分别核对两端达到项目指定版本。

### 方式一：AI 智能安装（推荐）

将下面的提示词发送给能够操作本地终端和文件的 AI 编程 Agent（如 Cursor、Claude Code、Codex 等）：

```text
请帮我在这台电脑上完整安装 FairyGUI Agent Bridge。你可以执行终端命令和编辑本地文件，请实际完成安装，不要只给操作说明。

源仓库：https://github.com/Henry22Chen/fgui-agent-bridge.git
安装版本：0.21.0，Git 标签 v0.21.0；如目标项目已有明确版本约定，遵循该约定。首次克隆指定 --branch 标签；已有安装先核对工作树，再 fetch 并检出目标标签，不用默认分支代替。
目标 FairyGUI 工程：优先从当前工作区自动查找 .fairy 文件；找不到或找到多个时停下来询问我。
目标代码仓库：当前工作区；
如果使用 Codex：复用本机已有 Bridge；将启动命令和 Editor 路径写入用户级 ~/.codex/config.toml，将 FGUI_PROJECT_PATH 的相对路径写入项目 .codex/config.toml，两层都不固定 cwd 或 fgui-agent-mcp 的 --project 参数。
同步 Skill，将仓库根目录的 FairyGUI-Editor-操作规范.md 复制到目标代码仓库根目录，并将引用合入已有 AGENTS.md，保留项目已有的固定版本及其他约定。
共享 codex-fgui-project.example.toml 模板；实际 .codex/config.toml 中的 fgui 片段在本机 MCP 安装配置就绪后合入，不提交到团队自动加载的配置中。
```

---

### 方式二：手动安装

#### 1. 克隆 Bridge 仓库并准备环境

以下命令在本机固定工具目录中执行；已有 Bridge 时复用其安装，不必为每个工作副本重复克隆：

```bash
git clone --branch v0.21.0 https://github.com/Henry22Chen/fgui-agent-bridge.git
cd fgui-agent-bridge
uv sync --frozen
```

检出标签后处于 detached HEAD 是固定版本安装的正常状态。已有 Bridge 安装先运行 `git status --short` 核对并保留未提交改动，再切换到项目指定的标签：

```bash
git fetch origin tag v0.21.0
git switch --detach v0.21.0
uv sync --frozen
```

随后同步目标工程插件与 Skill。安装后同时核对 MCP 和插件都是项目指定版本；`versionMatch=true` 只证明两端相同，不能替代项目固定版本检查。

#### 2. 安装 FairyGUI Editor 插件

运行同步脚本，在弹出的窗口中选择你的 FairyGUI 工程目录：

```bash
uv run python scripts/sync_to_project.py --choose-project --apply
```

也可以直接通过命令行指定路径安装：

```bash
uv run python scripts/sync_to_project.py \
  --project /ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT \
  --apply
```

> **注意**：
> - 插件将安装到目标工程的 `plugins/agent-bridge/`。
> - 安装完成后，**请重新打开 FairyGUI 工程**以加载插件。
> - 插件运行时目录 `.agent/` 会在工程内自动创建，请将其加入 `.gitignore`，不要提交到 Git。

#### 3. 配置 MCP Server

**Codex：用户级保存本机信息，项目级保存相对工程路径。**

在每位开发者自己的 `~/.codex/config.toml` 中合入以下配置，路径换成本机实际安装位置。Windows 示例：

```toml
[mcp_servers.fgui]
command = 'C:\Tools\fgui-agent-bridge\.venv\Scripts\fgui-agent-mcp.exe'
startup_timeout_sec = 30
tool_timeout_sec = 120

[mcp_servers.fgui.env]
FAIRYGUI_EDITOR_PATH = 'C:\Path\To\FairyGUI-Editor.exe'
PYTHONUTF8 = '1'
```

macOS 的启动入口为 `<Bridge 目录>/.venv/bin/fgui-agent-mcp`；Editor 路径按本机实际位置填写。用户级配置不提交到业务 Git 仓库。

本机用户级启动配置就绪后，将 [codex-fgui-project.example.toml](codex-fgui-project.example.toml) 中的相对工程路径合入业务项目的本地 `.codex/config.toml`。以下以 `UIProject/TextDemo.fairy` 为例，按项目实际位置修改；目录结构相同的工作副本可复用同一模板：

```toml
[mcp_servers.fgui.env]
FGUI_PROJECT_PATH = 'UIProject/TextDemo.fairy'
```

同名 `fgui` 配置合并后，项目级路径与用户级启动命令一起生效；项目需要处于受信任状态。两层都省略 `cwd`，也不给 `fgui-agent-mcp` 固定 `--project` 参数；迁移旧配置时移除这些固定值，保留其他已有设置。参见 [Codex 配置作用域](https://learn.chatgpt.com/docs/config-file/config-basic)。

**团队共享模板，不共享自动加载的 `fgui` 配置片段。** 未安装者缺少用户级启动命令时，仅有 `[mcp_servers.fgui.env]` 的项目配置会报 `invalid transport`，阻止创建会话，Agent 无法发起安装询问。因此先提交模板与操作入口，由 Agent 获准安装/配置后再合入本地配置。若团队已跟踪 `.codex/config.toml`，保留其他共享设置，移出其中的 `fgui` 片段；实际 MCP 配置由各开发者本地管理。

统一从工作副本根目录启动 Codex，或显式指定根目录：

```bash
codex -C /ABSOLUTE/PATH/TO/YOUR-CODE-REPOSITORY
```

未设置 `cwd` 时，Codex 按会话工作目录启动 MCP；Bridge 将相对 `FGUI_PROJECT_PATH` 按该目录解析。不要从 `Assets` 等子目录启动后仍沿用根目录相对路径。配置修改后重新启动会话；工程已正确定位时无需额外调用 `fgui_use_project`，定位失败或目标不符时由 Agent 查找当前副本的 `.fairy`，再以绝对路径调用它。

**其他客户端：** 通用 JSON 配置如下（可参考 [.mcp.example.json](.mcp.example.json)）；工作目录与配置继承规则以对应客户端为准，不直接套用上述 Codex 流程。

```json
{
  "mcpServers": {
    "fgui": {
      "command": "uv",
      "args": [
        "run",
        "--project",
        "/ABSOLUTE/PATH/TO/fgui-agent-bridge",
        "fgui-agent-mcp"
      ],
      "env": {
        "FGUI_PROJECT_PATH": "/ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT"
      }
    }
  }
}
```

**常见客户端配置入口**：

- **Cursor**：在 `~/.cursor/mcp.json` 或项目根目录 `.cursor/mcp.json` 中粘贴上述配置。
- **Claude Desktop**：编辑 `claude_desktop_config.json`（macOS: `~/Library/Application Support/Claude/`，Windows: `%APPDATA%\Claude\`）。
- **Codex CLI / IDE**：使用上面的用户级与项目级 TOML 配置。
- **VS Code (Cline / Roo Code)**：在扩展的 MCP Settings 中添加名为 `fgui` 的 stdio 服务。

#### 4. 验证连接

启动 FairyGUI Editor 并打开目标工程，重新启动 Agent 客户端加载 MCP 配置。让 Agent 调用 `fgui_status → fgui_ping → fgui_get_project`，核对返回的工程路径属于当前副本；定位失败或目标不符时先用 `fgui_use_project` 选择正确的 `.fairy`。

也可使用 CLI 排查 Bridge 到 Editor 的连接：

```bash
uv run --project /ABSOLUTE/PATH/TO/fgui-agent-bridge \
  fgui-agent --project /ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT ping
```

CLI 返回 `{"status": "ok", ...}` 只证明 Bridge 到 Editor 可用；客户端内实际出现 MCP 工具并完成上述调用，才算 MCP 配置验证通过。

---

### 推荐：安装 Agent Skill 与团队操作入口

为使团队成员拉取项目后，在需要操作 FairyGUI 时主动检查 MCP，先同步 Skill，再合入下面的操作入口。使用同步脚本将 Skill 同步至目标业务代码仓库：

```bash
uv run python scripts/sync_to_project.py \
  --project /ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT \
  --skill-root /ABSOLUTE/PATH/TO/YOUR-CODE-REPOSITORY \
  --apply
```

或手动将 `.agents/skills/fgui-agent-bridge/` 目录复制到目标代码仓库的 `.agents/skills/` 目录下。

将仓库根目录的 `FairyGUI-Editor-操作规范.md` 和 `codex-fgui-project.example.toml` 复制到业务项目根目录，并在其 `AGENTS.md` 中合入：

```markdown
需要读取、修改或验证 FairyGUI 工程时，先阅读并遵守
[FairyGUI Editor 操作规范](FairyGUI-Editor-操作规范.md)，按环境检查结果决定是否加载技能。
缺少本机 MCP 时先询问是否安装或配置；用户拒绝则本次任务不使用 MCP 操作 FGUI。
```

`--skill-root` 仅同步 Skill；根目录规范、模板与 `AGENTS.md` 引用需单独合入，不覆盖已有文件内容。本机 MCP 就绪后再合入本地项目配置。

提交到业务 Git 的内容：

- FairyGUI 工程的 `plugins/agent-bridge/`。
- `.agents/skills/fgui-agent-bridge/`。
- 根目录 `FairyGUI-Editor-操作规范.md` 和 `AGENTS.md` 中的引用。
- 根目录 `codex-fgui-project.example.toml` 相对路径模板。

用户级 MCP 配置、本地项目配置中的 `fgui` 片段、本机绝对路径、密钥、`.venv/` 和运行时 `.agent/` 不提交。项目 `.codex/config.toml` 若完全按本地配置管理，应加入业务仓库的 `.gitignore`；已跟踪该文件的项目按上文保留其他共享设置。

其他开发者拉取后，Codex 按任务所需选择 Editor API、批量接口或源 XML。只读或能用 XML 完成的已授权任务不以 MCP 安装为前置条件；确需 Editor 能力时，再检查现有配置并在缺失时询问安装或配置。仅有项目级路径不代表 MCP 已安装；用户拒绝后本次不再提示或调用 MCP/CLI，仍可在界面任务授权内编辑 XML。修改前须确认没有用户未保存内容或并发写入冲突。

提示由 Agent 在处理 FairyGUI 任务时遵循上述约定发起，Git 拉取本身不会安装 MCP 或弹出提示。其他客户端需在其对应的 Agent 指令入口引用同一规范。

---

## 🔄 检查与拉取更新

以下命令在从当前仓库克隆的 Bridge 目录中执行。`--pull` 沿用当前分支的跟踪远端，不会自动切换仓库；可用 `git remote -v` 核对地址。若此前从其他仓库安装，建议按上文将当前仓库克隆到新目录，再把 MCP 配置中的 Bridge 路径改为新目录，并重新同步插件与 Skill。

**固定发布版本的项目**按上文 fetch 并检出指定标签、执行 `uv sync --frozen`，再运行同步命令，省略 `--pull`。升级到其他版本前先明确调整项目版本约定；不要自动跟随 main 或开发分支，也不要在 detached HEAD 上执行 `--pull`。

以下 `--pull` 命令仅用于没有固定版本、明确跟踪开发分支的安装，可安全拉取该分支最新代码（`git pull --ff-only`）、同步 Python 环境（`uv sync`）并刷新插件与 Skill：

```bash
# 从源仓库拉取最新代码并同步到 FairyGUI 工程与业务代码仓库
uv run python scripts/sync_to_project.py \
  --pull \
  --project /ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT \
  --skill-root /ABSOLUTE/PATH/TO/YOUR-CODE-REPOSITORY \
  --apply

# 或通过 CLI update 子命令执行
uv run fgui-agent --project /ABSOLUTE/PATH/TO/FAIRYGUI-PROJECT update --pull --apply
```

> **提示**：
> - `fgui_status` 会自动比对当前 Bridge 服务端与 FairyGUI 编辑器内运行的插件版本，若版本不一致会在状态中返回 `updateWarning` 提示。
> - 若插件文件被更新，请在 **FairyGUI Editor 中重新打开工程**以加载新版插件。

---

## 🛠️ 常用 CLI 指令

在 `fgui-agent-bridge` 仓库根目录下执行（也可以通过 `--project PATH` 指定工程）：

```bash
# 状态与连接检查
uv run fgui-agent status
uv run fgui-agent ping

# 查看工程与资源结构
uv run fgui-agent project
uv run fgui-agent packages
uv run fgui-agent items ViewHub
uv run fgui-agent open ViewHub ViewHubBtnItem
uv run fgui-agent active
uv run fgui-agent tree

# 历史与保存
uv run fgui-agent save
uv run fgui-agent undo
uv run fgui-agent redo

# 发布资源
uv run fgui-agent publish --scope active
```

**创建与导入资源**：

```bash
uv run fgui-agent create-component ViewHub NewPanel --width 1920 --height 1080
uv run fgui-agent import-image ViewHub /absolute/path/button.png
uv run fgui-agent import-font ViewHub /absolute/path/font.ttf
uv run fgui-agent import-sound ViewHub /absolute/path/click.mp3
uv run fgui-agent create-movieclip ViewHub Loading --frame /path/01.png --frame /path/02.png --fps 12
uv run fgui-agent create-button ViewHub NewButton --mode common
uv run fgui-agent upsert-transition '{"name":"fadeIn","frameRate":60,"items":[{"type":"Alpha","frame":0,"tween":{"duration":12,"start":0,"end":1}}]}'
uv run fgui-agent preview-transition play fadeIn
```

---

## 🧩 MCP 工具一览

| 类别 | 工具名称 | 功能描述 |
| :--- | :--- | :--- |
| **连接与定位** | `fgui_status`、`fgui_ping`、`fgui_use_project`、`fgui_get_project`、`fgui_list_packages`、`fgui_list_items`、`fgui_reload_package` | 检查连接状态、动态切换工程、查看或重载刷新包与包内资源列表 |
| **批量与交接** | `fgui_get_objects`、`fgui_apply_batch`、`fgui_get_batch_result`、`fgui_capture_states`、`fgui_begin_external_edit`、`fgui_finish_external_edit`、`fgui_diagnostics` | 一次请求执行跨对象计划、紧凑读取、多状态联系图、XML 交接及内部计时 |
| **文档与对象** | `fgui_open_document`、`fgui_get_active_document`、`fgui_get_tree`、`fgui_select_object`、`fgui_insert_object`、`fgui_set_property`、`fgui_remove_object` | 打开组件、查看对象树、选中元件、修改属性及增删显示对象 |
| **资源创建/导入** | `fgui_create_package`、`fgui_create_component`、`fgui_create_button`、`fgui_import_image`、`fgui_import_font`、`fgui_import_sound`、`fgui_import_spine`、`fgui_move_resource`、`fgui_copy_resource` | 新建包/组件/按钮，导入图片、字体、声音与 Spine 三件套，移动与克隆包资源 |
| **MovieClip 序列帧** | `fgui_create_movieclip`、`fgui_get_movieclip`、`fgui_update_movieclip`、`fgui_remove_movieclip` | 从本地图片序列创建/更新序列帧动画（直接嵌入 `.jta`） |
| **Transition 动效** | `fgui_list_transitions`、`fgui_get_transition`、`fgui_upsert_transition`、`fgui_remove_transition`、`fgui_add_transition_item`、`fgui_update_transition_item`、`fgui_remove_transition_item` | 声明式增改整段过渡动效，或原子化修改特定轨道关键帧 |
| **动画预览** | `fgui_preview_animation` | 在编辑器中实时播放、暂停、停止、跳帧预览 Transition 或 MovieClip |
| **保存与事务** | `fgui_get_history`、`fgui_undo`、`fgui_redo`、`fgui_save_document`、`fgui_save_all`、`fgui_discard_document` | 属性与操作撤销/重做、保存文档或放弃全部未保存修改 |
| **发布** | `fgui_get_publish_settings`、`fgui_publish` | 查询发布设置、执行资源发布（支持活动包/指定包/全部包） |
| **原生节点** | `fgui_create_object` | 创建 Text/RichText/InputText/Loader/List/Group/Graph |
| **文本与几何** | `fgui_get_text_style`、`fgui_set_text_style`、`fgui_set_properties`、`fgui_verify_document` | 文本效果与富文本、批量几何属性及保存回读 |
| **图形与图片显示** | `fgui_get_graph_settings`、`fgui_set_graph_settings`、`fgui_get_image_display`、`fgui_set_image_display` | 图形填充/线条/圆角/多边形、图片染色/翻转/填充 |
| **颜色滤镜** | `fgui_get_filter_settings`、`fgui_set_filter_settings` | 亮度、对比度、饱和度、色相及明确清除 |
| **图片九宫格** | `fgui_get_image_settings`、`fgui_set_image_settings` | 读取与修改图片资源缩放、中心矩形和平铺标志 |
| **按钮设置与状态图** | `fgui_get_button_settings`、`fgui_set_button_settings`、`fgui_get_button_state_resources`、`fgui_set_button_state_resources` | 定义/实例作用域、选中内容、标题样式、音效与按压效果、可识别六态图片映射 |
| **按钮绑定** | `fgui_get_button_binding`、`fgui_set_button_binding` | 原生绑定父控制器及页面，设置选中状态 |
| **列表与滚动** | `fgui_get_list_settings`、`fgui_set_list_settings`、`fgui_get_scroll_settings`、`fgui_set_scroll_settings` | 布局、行列数、间距、发布清空示例项、滚动方向、分页及分页控制器 |
| **列表项资源与属性** | `fgui_get_list_item_resources`、`fgui_set_list_item_resources` | 默认项资源、预置项资源替换/新增/删除/重排、名称/标题/图标及内部属性和控制器覆盖 |
| **分组与关系** | `fgui_get_group`、`fgui_set_group`、`fgui_get_group_settings`、`fgui_set_group_settings`、`fgui_get_relations`、`fgui_add_relation`、`fgui_remove_relation` | 分组成员、高级模式及布局参数、原生布局 Relations |
| **输入框设置** | `fgui_get_input_settings`、`fgui_set_input_settings` | 提示文字、输入长度、字符限制、密码和键盘类型 |
| **根遮罩** | `fgui_get_mask_settings`、`fgui_set_mask_settings` | 当前根组件的遮罩引用、反向开关及清除 |
| **资源替换** | `fgui_replace_object_resource` | 替换 Image/Loader 图片或直属组件实例，默认保留尺寸并返回实例覆盖清单 |
| **二维 Loader** | `fgui_get_loader`、`fgui_set_loader` | 等比适配、对齐与自动尺寸 |
| **组件实例与属性定义** | `fgui_get_component_instance`、`fgui_set_component_instance_controller`、`fgui_set_component_instance_property`、`fgui_get_component_properties`、`fgui_upsert_component_property`、`fgui_remove_component_property`、`fgui_set_controller_properties` | 设置单实例的控制器/文本/图标覆盖，维护根组件属性映射及控制器导出、备注 |

这些编辑接口只作用于当前文档直属对象；根遮罩作用于根组件，ScrollPane 支持根组件或原生 List。完整字段及 CLI 示例见[Editor 设置](.agents/skills/fgui-agent-bridge/references/editor-settings.md)。`save=true` 保存整个组件并回读原生 XML；九宫格属于图片资源元数据，会保存整个所属包并影响所有引用。Editor 不保存空分组，创建并保存分组时必须指定 `group_member_ids`。没有完整 Agent 撤销，失败不会自动回滚。

组件实例覆盖通过原生 `ComProperty` 持久化，只保存父文档；打开共享组件文档修改定义是不同操作。自定义属性映射支持文本/图标和点分内部路径；控制器实例设置要求源组件先导出。五个新增写操作均支持批量和 ref，详情见[组件属性说明](.agents/skills/fgui-agent-bridge/references/component-properties.md)。

列表项编辑需要两端均具备 `0.12.0` 能力。`settings.items` 是最终有序清单，`sourceIndex` 引用调用前的原项并保留未提供的属性；无索引为新增，遗漏为删除，数组顺序决定重排。支持单独设置默认资源、空字符串清除、属性覆盖数组替换和 `apply_batch`；具体格式与保存边界见[列表项编辑说明](.agents/skills/fgui-agent-bridge/references/list-items.md)。升级后需重新打开 FairyGUI 工程并重启 MCP 会话以加载新增工具。

整页布局优先使用 `fgui_get_objects → fgui_apply_batch → fgui_capture_states`：批量绑定目标文档/revision，Editor 分配新控件 ID，按操作键查询回执以避免超时重复创建。默认摘要返回、不保存；失败停止但不是原子回滚。多状态返回一张编号联系图，完整标签和原图路径在 metadata 中。详见[批量计划示例](.agents/skills/fgui-agent-bridge/references/editing-plans.md)和[方案/验收](docs/performance-plan.md)。

已授权界面任务可自主选择直接编辑源 XML，无需另行申请许可。Editor 持有目标文档时，用 `fgui_begin_external_edit` 取得干净文档交接令牌，写入后用 `fgui_finish_external_edit` 在完整内存快照未变时重载并回读；确认无人持有或独占隔离工程时，可离线编辑并验证 XML/ID/资源引用及 package.xml。不能仅凭 MCP 离线判断无人持有；不覆盖用户未保存内容或并发变化。任务所需保存和重载在既有授权内执行，发布按用户授权范围处理。因缺少 MCP 工具接口而转用 XML，必须在最终完成报告单列“工具能力缺口”，说明具体缺失接口、替代原因、修改路径/行号及范围、检查和重载结果、未验证事项与补齐建议，并区分连接、版本、参数或接口限制等其他原因。素材规划可用 `uv run python scripts/inspect_design_assets.py PATH` 读取 PNG 可见边界；PSD 结构读取需先 `uv sync --extra design`。

批量几何设置先预检自动尺寸与源尺寸约束，再设置 Pivot/尺寸，最后设置坐标；调用方 JSON 顺序不会改变结果。文本描边/阴影参数需显式启用对应效果。`fgui_list_items` 返回 `{package, items}` 对象；`fgui_verify_document` 支持引用组件省略的默认尺寸和文本效果属性。GearColor 本身已支持描边色，Gear 最终外观仍受自动尺寸、布局和所选控制器页影响。


---

## ⚙️ 关键机制与规范

### 1. Transition 动效规范
- **全轨道支持**：覆盖 `XY`、`Size`、`Pivot`、`Scale`、`Skew`、`Alpha`、`Rotation`、`Color`、`Animation`、`Visible`、`Sound`、`Transition`、`Shake`、`ColorFilter`、`Text`、`Icon` 全部原生轨道。
- **时间单位**：统一使用 FairyGUI frame 帧单位。
- **事务性**：整段声明式更新或关键帧原子操作均进入事务栈，支持 `fgui_undo` / `fgui_redo`。

### 2. MovieClip 序列帧机制
- 接收有序本地图片列表，通过 FairyGUI `AniData.ImportImages` 嵌入 `.jta` 文件，不会在包内产生多余的散图 `ui://`。
- FPS 范围 `1..255`，支持 Repeat Delay、每帧 Delay、Speed 与 Swing。
- 已有 MovieClip 的更新支持文件快照回退；全新创建/删除属于磁盘级操作，删除时需显式提供 `force=true` 且无外部引用。

### 3. 大图自动独立图集规则
- **规则触发**：图片分辨率达到 `1920×1080`，或任意一边达到 `2048`（2K）时，会自动标记为 FairyGUI `alone` 单独纹理集。
- **自动补齐**：通过 `fgui_import_image` 导入时即时生效；执行 `fgui_publish` 发布时还会自动扫描目标包并纠正历史大图配置，防止大图与小图碎图混排导致图集膨胀。

---

## ❓ 常见问题与排错 (FAQ)

| 异常现象 | 可能原因 | 解决办法 |
| :--- | :--- | :--- |
| `ping` 提示超时或未连接 | 1. FairyGUI Editor 未启动<br>2. 目标工程未打开<br>3. 插件未安装或未生效 | 1. 打开 FairyGUI Editor 并加载目标工程；<br>2. 检查工程下 `plugins/agent-bridge/main.js` 是否存在；<br>3. 重新打开 FairyGUI 工程以重新加载插件；<br>4. 查看工程根目录 `.agent/bridge.log`。 |
| MCP 客户端找不到工具 | 1. MCP 配置中的绝对路径填写错误<br>2. 客户端未重启会话 | 1. 检查 MCP 配置文件中的 `fgui-agent-bridge` 和工程绝对路径；<br>2. 新建 Agent 对话或重启 IDE 重新加载 MCP。 |
| 导入资源失败 | 传入了相对路径或文件不存在 | 确保传入的图片/音频路径为**本地绝对路径**。 |
| 发布操作阻塞超时 | 发布正在进行中或发生了并发请求 | 发布期间部分读写操作会被锁定，请勿并发调用发布；等待完成后检查发布日志。 |

---

## ⚠️ 当前限制

- **兼容基线**：以 FairyGUI Editor `6.1.4` 为主要验证版本。
- **动画类型**：支持 FairyGUI 原生 Transition、MovieClip，以及 Spine 三件套导入/更新、内置包围盒锚点重算、Loader3D 属性操作与组件截图；不支持 DragonBones、SWF 或 Unity 运行时换装。
- **资源管理边界**：通用资源移动与克隆已开放 `fgui_move_resource`/`fgui_copy_resource`；通用资源删除和独立重命名仍未开放，MovieClip 删除需带引用校验与 `force=true`。
- **平台环境**：新增原生编辑能力已在 Windows FairyGUI Editor 6.1.4 隔离工程验证；未覆盖所有字体效果、运行预览或业务逻辑场景。

---

## 🔄 升级与同步

```bash
git pull
uv sync --frozen
uv run python scripts/sync_to_project.py --choose-project --apply
```

> **提示**：也可以直接对你的 Agent 说 `“/fgui-agent-bridge 帮我更新”`。更新插件后重新打开 FairyGUI 工程即可。只有当 Bridge 仓库路径或启动命令变更时才需更新 MCP 配置。

---

## 🛠️ 开发与维护

- **插件 TypeScript 源码**：`plugin/main.ts`
- **插件运行时编译文件**：`plugin/main.js`
- **Python MCP & CLI**：`src/fairygui_agent/`
- **Agent Skill**：`.agents/skills/fgui-agent-bridge/`
- **同步脚本**：`scripts/sync_to_project.py`

> **维护注意**：修改 `plugin/main.ts` 后必须重新生成并提交 `plugin/main.js`；版本升级需同步修改 `plugin/package.json`、`pyproject.toml`、Python `__version__` 以及插件源码版本号。

---

## 🔗 相关生态推荐

- [蓝湖 MCP (lanhu-mcp)](https://github.com/dsphper/lanhu-mcp)：配合本工具，可以让 AI 编程 Agent 自动从蓝湖设计稿下载切图、导出标注，并直接在 FairyGUI 中拼装好 UI 界面并发布。

---

## 📄 许可证

[MIT License](LICENSE)

## Loader3D / Spine 与组件视觉验证（0.8.5）

- `fgui_get_loader3d(object_id|object_path|object_name, include_asset_info=true)`：读取资源、动画、皮肤、播放和布局信息；列表不可用时返回原因。
- `fgui_set_loader3d(..., resource_url?, animation_name?, skin_name?, playing?, loop?, frame?, save=false, verify=true, skip_name_validation=false)`：仅修改当前文档直属 Loader3D；嵌套对象请先打开所属组件。仅支持已导入包内 Spine，DragonBones 不在首版范围。缺省保持原值，空字符串清除，不支持 Agent undo/redo。
- 修改前加载资源与校验名称，等待最长 8 秒；跨帧期间拒绝冲突命令，文档/对象/属性变化或工程关闭使请求失效。跳过名称校验不能绕过加载失败、超时或资源类型校验。
- 修改后 Editor 拒绝时尽力恢复原属性并返回回退结果；保存失败报告磁盘状态不确定，不宣称回滚或持久化成功。`verify_document` 支持 `resourceURL`、`animationName`、`skinName`、`playing`、`loop`、`frame`；类型为 `loader3d`。
- `fgui_capture_document(scale=1, expected_document_url?)`：仅截当前组件，以 MCP 图像块返回。scale 最大 4，单边最大 4096，总像素最大 8388608，PNG 最大 16 MiB。仅写工程 `.agent/captures/`，超过一天的本工具截图会清理。
- 成功获取图片为 `pending_review`，仍需 Agent 观察。视觉上大体正确即可，检查资源、位置、大小、皮肤、遮挡与可见性，不要求动画帧或像素与效果图完全一致。
- 获取图片失败返回 `manual_required`、原因和人工检查指引，**必须要求用户自行验证，保留已完成修改，不自动 undo/discard**。结构、持久化与视觉结论分别报告。
- `spineCaptureSupported` 是已测捕获路径的能力信息（6.1.4 实测），`spinePresentInTree` 仅表示存在资源；`spineCaptured=null` 表示本次图像尚需观察，不能由对象树自动判定成功。
- CLI 对应 `get-loader3d --id ID`、`set-loader3d --id ID '{"skinName":"default"}' --save`、`capture-document --scale 1`。CLI 返回截图文件元数据，MCP 才返回图像块。
- 不自动发布 UI 包，不验证 Unity 运行时换装。自动回归入口见 `tests/test_spine_capture.py`；历史人工验证记录仅本地保存。

截图实现先以独立 UpdateContext 更新组件，消除 Editor 外层视口裁剪，再 GetScreenShot；finally 恢复 Stage 渲染并释放返回纹理。该处理已用高于视口的混合组件验证。

## 0.8.5 审查修复与 SpineFixer

- `fgui_fix_spine_anchor(url? | package_name + item_name/item_path)`，对应 CLI `fix-spine-anchor URL`。完全独立内置（不依赖外部 `SpineFixer` 插件），导入完成后可独立调用，也可由 `fgui_import_spine(fix_spine=true)` 自动执行。
- 独立算法支持 Spine **4.0~4.2 二进制 `.skel`** 与 **`.json`** 的导出包围盒：宽高四舍五入，按原点比例和 Y 轴翻转换算 anchor，设置 `pma=false`。Editor 6.1.4 对小数锚点向零截断，MCP 显式使用相同宿主语义并回读校验。
- 版本不支持（如 3.x 二进制）、头部截断、非有限值、零/负包围盒或整数越界明确失败，不猜测尺寸，不回退到默认 100×100。
- `fgui_set_loader3d(resource_url=..., fix_spine=true)` 与 `fgui_insert_object(..., fix_spine=true)` 默认先修复 Spine；仅调整播放/皮肤而未传 resource_url 时不隐式修复。只读 get/capture 不写资源。
- 修复会保存**所属包的元数据**（与原 SpineFixer 一致），并回读 package.xml。该资源写入独立于组件 `save=false`，不能由文档 undo/discard 回滚。结果用 `resourceFix` 分开报告；组件后续失败也保留已完成资源修复的信息。
- 可显式传 `fix_spine=false`，CLI 为 `--no-fix-spine`，沿用已修复资源或自行处理不支持版本。旧插件缺少修复能力时拒绝默认自动修复请求，不会静默忽略参数。
- Loader3D 实际修改后清空旧 Agent undo/redo；校验失败、无变化操作保留原历史。保存失败仍清空旧历史；完整回退恢复写入前的 dirty 状态。MCP 原生 undo/redo 回退保持未保存 Loader3D 修改标记，保存或放弃后结束该保护。
- 异步响应在认领请求时固定目标工程目录，成功/失败回调不使用可能已切换的全局目录。
- PNG 除块 CRC 外，还验证有界 zlib 解压、完整流、精确扫描行长度与滤波器值。支持 Unity 非交错 8-bit 灰度/RGB/灰度 Alpha/RGBA 截图；坏图或其它编码转 `manual_required`，要求用户自行验证，不回滚修改。
- 自动回归入口见 `tests/test_spine_capture.py` 和 `tests/spine_fix_harness.cjs`。

## Controller 基础编辑（0.8.6）

| MCP 工具 | 参数与作用 |
| --- | --- |
| `fgui_get_controllers` | 读取当前文档根组件所有控制器，包含页面 ID/名称/索引、当前预览页、首页规则和 autoRadioGroupDepth |
| `fgui_create_controller` | `name, page_names?, save=false`；缺省创建空控制器，指定页面时自动选中第一页 |
| `fgui_add_controller_page` | `controller_name, name, save=false`；末尾追加，已有 ID 与顺序保留，空控制器的首个页面自动选中 |
| `fgui_rename_controller_page` | `controller_name, name, page_id?/page_name?/page_index?, save=false`；只改名称，保留页面 ID |
| `fgui_set_controller_page` | `controller_name, page_id?/page_name?/page_index?, save=false`；通过原生 setter 应用 Gear/联动 |

页面定位三选一，优先使用稳定的 `page_id`；索引从 0 开始，重复名称拒绝按名称定位。新名称不允许空白、逗号或控制字符，同一控制器中新建页面名称不能重复。控制器名称必须唯一。嵌套组件需先打开所属文档；0.20.0 的删除、重排及引用处理见[控制器生命周期](.agents/skills/fgui-agent-bridge/references/controller-lifecycle.md)，Gear 和基础联动配置编辑见下节。

默认只修改 Editor 内存；`save=true` 保存整个组件并回读实际 XML 中的控制器页面及 selected 字段。切换当前页不会修改运行时 `homePage`；Editor 重开文档可能按首页规则重选页面，不能将当前页保存当作运行时首页设置。实际改动清空旧 Agent undo/redo，不支持完整 Controller/Gear 联动撤销；未保存内容可通过 discard 放弃整个文档。无变化操作不清历史，但显式保存后清历史。写入或保存失败报告实际状态，不假装联动已回滚。

CLI：`controllers`、`create-controller State --pages Idle Active --save`、`add-controller-page State Disabled`、`rename-controller-page State Enabled --page-id 1`、`set-controller-page State --page-index 1 --save`。全局 `--project` 放在子命令前。生命周期、首页和联动顺序接口见[控制器生命周期](.agents/skills/fgui-agent-bridge/references/controller-lifecycle.md)。

自动回归入口见 `tests/test_controllers.py`。

## Gear 编辑（0.8.7）

使用 `fgui_get_gears`、`fgui_set_gear`、`fgui_remove_gear`，对应 CLI `get-gears` / `set-gear` / `remove-gear`。只操作当前文档直属子对象；先读取已有配置，再按稳定页面 ID 编辑。0.21.0 的高级类型、百分比和缓动完整说明见[Gear 生命周期](.agents/skills/fgui-agent-bridge/references/gear-lifecycle.md)。

| gear_type | 配置 |
| --- | --- |
| `display` | `visible_page_ids=["1"]`：仅列出的页面可见；**空数组表示所有页面可见**，这是原生 GearDisplay 语义，不表示全部隐藏 |
| `text` | 默认值和页面值为字符串，支持空串、换行和 XML 特殊字符；原生 `values` 用竖线分隔，暂不接受包含竖线字符（U+007C）的文本（反斜线也不能转义） |
| `icon` | 字符串：工程内图片 `ui://` URL，空串清除；用于 Loader、Button 等具有图标语义的对象 |
| `xy` | `{x, y}`，整数像素；百分比模式另需 percentX/percentY，见0.21.0说明 |
| `size` | `{width, height, scaleX?, scaleY?}`，宽高非负整数，省略缩放为 1 |
| `color` | `{color: "#RRGGBB", strokeColor?: "#RRGGBB"}`，省略描边为黑色；不编辑 Alpha |
| `look` | `{alpha,rotation,grayed,touchable}`；Alpha、旋转、灰化和交互开关 |
| `animation` | `{frame,playing}`；整数帧和布尔播放状态 |
| `font_size` | 1..10000 的整数字号 |
| `display2` | `visible_page_ids` 和 `condition=and/or`，与主 Display 组合 |

除 display/display2 外，`default_value` 与 `page_values` 必须显式提供；`page_values` 格式为 `[{"pageId":"0","value":...}]`，允许空数组，未列出的页使用默认值。坐标/尺寸/缩放绝对值不超过 1000000。重复或不属于目标控制器的页面 ID 会在写入前拒绝；新 Gear 绑定及改绑控制器都通过同一个 set 工具完成。

**set 是目标 Gear 的完整替换，不是页面值补丁。** 会保留其它 Gear，以及省略的缓动等附加设置，并在 Editor 回读时验证。读取结果包含十类配置、可编辑能力和当前显示状态；未知 Gear 以原始 XML 返回，未序列化默认值返回 null。

默认不保存，`save=true` 保存整个组件并回读该对象全部 Gear XML。实际修改清空旧 Agent 历史并保持未保存标记，没有完整 Gear/联动撤销；保存或写入失败报告实际状态，不假装回滚。无变化且不保存时保留历史。布局关系、文本 autoSize、对象基础 visible、GearDisplay2、缓动或显示锁仍可能影响最终效果，需切页观察；对象树 visible 是基础属性，不能据此单独断言 GearDisplay 的最终可见性。

Python/MCP 调用示例：

```python
fgui_get_gears(object_name="title")
fgui_set_gear("text", "State", object_name="title", default_value="其他",
              page_values=[{"pageId": "0", "value": "待领取"}, {"pageId": "1", "value": "已领取"}], save=True)
fgui_set_gear("display", "State", object_name="badge", visible_page_ids=["1"], save=True)
```

CLI 示例：`set-gear text State '{"defaultValue":"其他","pageValues":[{"pageId":"1","value":"已领取"}]}' --name title --save`。CLI JSON 使用 camelCase；全局 `--project` 放在子命令前。

截图失败仍要求用户人工验证，保留修改。基础及高级 Gear 的自动回归入口见 `tests/test_gears.py`、`tests/test_gear_lifecycle.py`；临时报告和截图仅本地保存。

## 控制器联动（0.8.8）

| MCP 工具 | 作用 |
| --- | --- |
| `fgui_get_controller_actions(controller_name)` | 读取联动执行顺序及配置，列出当前/直属子组件可引用的控制器、稳定页面 ID 和当前页 |
| `fgui_upsert_controller_action(controller_name, action, action_index?, save=false)` | 省略索引追加；提供索引则完整替换该条，保留其它联动 |
| `fgui_remove_controller_action(controller_name, action_index, save=false)` | 删除指定联动，其它联动保持顺序；不删除页面 |

`action` 使用以下 JSON 字段：

- 公共：`type`、`fromPageIds`、`toPageIds`。两组页面条件都使用源控制器页面 ID，省略或空数组匹配任意页；两组条件同时满足才执行。
- `type="change_page"`：`objectId`（空串/省略为当前组件，否则为直属子组件 ID）、`controllerName`、`targetPageId`。默认 targetMode="page_id" 使用显式稳定页面 ID；targetMode="follow_index"/"follow_name" 分别跟随源索引/名称，跟随模式不传 targetPageId。拒绝自引用和会构成循环的控制器引用；按控制器引用图保守检查，不尝试证明页面条件能否阻断循环。
- `type="play_transition"`：`transitionName`（当前组件中已有 Transition）、`repeat`（默认 1，正整数或 -1 循环）、`delay`（默认 0，0..86400 秒）、`stopOnExit`（默认 false）。退出条件是后续切页不再匹配该 Action；由原生执行器决定停止行为。

索引从 0 开始，不是稳定 ID；增删后重新读取，不复用旧索引。更新是单条完整替换，省略字段恢复默认；返回的 `index`/`xml` 是读取元数据，不放进 `action`。未知类型可以读取、保留或删除，不能通过 upsert 编辑。Action 执行顺序与列表顺序一致；修改配置本身不执行联动，也不停止已经播放的动画。

默认仅修改当前根组件内存；`save=true` 保存整个父组件并回读 XML，校验联动内容和顺序。子组件只作为引用目标，不写其资源文件。实际修改清空旧 Agent 历史，不支持完整撤销；失败报告实际状态、保留修改，不自动回滚。控制器及页面生命周期接口见[控制器生命周期](.agents/skills/fgui-agent-bridge/references/controller-lifecycle.md)。

**Editor 编辑模式与运行预览不同**：切页可应用控制器/Gear，但 Editor 6.1.4 的普通编辑模式不自动播放 Action 中的 Transition；原生运行预览才会播放。`fgui_preview_animation` 可独立检查动画，不能代替联动触发验收。在运行预览中验证主控制器切页、子组件状态、动画进入/退出；获取截图失败时要求人工验证，不回滚。

```python
fgui_get_controller_actions("Main")
fgui_upsert_controller_action("Main", {
    "type": "change_page", "toPageIds": ["1"],
    "objectId": "childId", "controllerName": "State", "targetPageId": "1"
})
fgui_upsert_controller_action("Main", {
    "type": "play_transition", "toPageIds": ["1"],
    "transitionName": "Show", "repeat": 1, "delay": 0, "stopOnExit": True
}, save=True)
```

CLI 对应 `get-controller-actions Main`、`upsert-controller-action Main '<Action JSON>' [--action-index 0] [--save]`、`remove-controller-action Main 0 [--save]`。
