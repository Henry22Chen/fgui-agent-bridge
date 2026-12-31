"""FairyGUI Agent Bridge 的 MCP stdio 服务。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Literal

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent

from . import __version__
from .animation_models import TransitionDefinition, TransitionItem
from .bridge_client import BridgeClient, BridgeCommandError
from .editor_launcher import EditorLauncher
from .project_locator import ProjectLocator
from .capture import capture_result, manual_verification
from .performance import validate_batch, validate_operation_key, batch_tool_result, capture_states_result

mcp = FastMCP(
    "FairyGUI Agent Bridge",
    instructions=(
        "先确认工程和文档；布局优先 get_objects 定向读取后 apply_batch，一次提交多个对象，避免逐属性循环 MCP。"
        "计划绑定 document_url/revision/operation_key，超时先 get_batch_result；批量失败可部分执行，不自动回滚。"
        "视觉按明确状态矩阵用 capture_states 集中截图；先按设计稿及素材可见边界规划，再修改和校准。文档属性和对象修改默认不保存；"
        "创建组件或按钮会新增包资源，导入/替换图片、声音、MovieClip 以及移动资源会写入磁盘，调用前必须确认包、目录、名称和冲突策略。"
        "Transition 编辑与已有 MovieClip 更新支持 Agent undo/redo；新建/删除资源不能完整撤销，且资源写入不能由 fgui_discard_document 回滚。"
        "动画预览只改变 Editor 当前状态，不保存资源默认属性。"
        "Gear 编辑前先读取配置；set_gear 完整替换一个 Gear，未列页面回退默认值。display 空列表表示全页可见。"
        "Spine 修复会保存所属包；插入或明确绑定 Spine 默认修复尺寸、锚点和 PMA，独立于组件 save。"
        "未获取截图时要求用户自行验证，保留修改，不自动回滚。"
        "已授权界面任务内可自主编辑源 XML，无需另行许可；Editor 持有文档时先 begin_external_edit，写后 finish_external_edit 并回读。"
        "确认无人持有或独占隔离工程时可离线编辑并验证 XML/ID/引用；MCP 离线不代表无人持有，不覆盖用户未保存内容或并发变化。"
        "因缺少 MCP 工具接口而转用 XML，最终完成报告必须单列工具能力缺口：缺失接口/能力、替代原因、修改的相对路径/行号与对象/字段范围、"
        "检查及 Editor 重载结果、未验证事项和接口补齐建议；连接、版本、参数错误或现有接口限制按实际原因区分。"
        "任务所需保存和重载在既有授权内执行，不保存或丢弃用户未保存内容。发布前先调用 fgui_get_publish_settings，"
        "并确认用户要求的包范围后再调用 fgui_publish。"
    ),
)
# MCP Python SDK 1.x 的 FastMCP 构造器没有公开 version 参数，需向底层 Server 写入工具版本。
mcp._mcp_server.version = __version__

_locator = ProjectLocator()
_launcher = EditorLauncher()
_client = BridgeClient(_locator, _launcher)

# 所有值仍由 Editor 按对应 Gear 的独立格式校验；枚举让工具 schema 明确类型选择。
GearType = Literal["display", "text", "icon", "xy", "size", "color", "look", "animation", "font_size", "display2"]


def configure_runtime(
    *,
    project: str | None = None,
    editor: str | None = None,
    timeout: float = 10.0,
) -> None:
    global _locator, _launcher, _client
    _locator = ProjectLocator(project)
    _launcher = EditorLauncher(editor)
    _client = BridgeClient(_locator, _launcher, timeout=timeout)


def _target(
    object_id: str | None,
    object_path: str | None,
    object_name: str | None,
) -> dict[str, str]:
    values = [("id", object_id), ("path", object_path), ("name", object_name)]
    selected = [(key, value.strip()) for key, value in values if value and value.strip()]
    if len(selected) != 1:
        raise ValueError("object_id、object_path、object_name 必须且只能提供一个")
    key, value = selected[0]
    return {key: value}

def _resource_target(
    url: str | None,
    package_name: str | None,
    item_name: str | None,
    item_path: str | None,
    item_id: str | None = None,
) -> dict[str, str]:
    if url and url.strip():
        if package_name or item_name or item_path or item_id:
            raise ValueError("url 不能与 package_name/item_name/item_path/item_id 同时提供")
        return {"url": url.strip()}
    if not package_name or not package_name.strip():
        raise ValueError("必须提供 url，或 package_name 与 item_name/item_path/item_id")
    choices = [("itemName", item_name), ("itemPath", item_path), ("itemId", item_id)]
    selected = [(key, value.strip()) for key, value in choices if value and value.strip()]
    if len(selected) != 1:
        raise ValueError("使用 package_name 时，item_name、item_path、item_id 必须且只能提供一个")
    key, value = selected[0]
    return {"packageName": package_name.strip(), key: value}


@mcp.tool()
def fgui_status() -> dict[str, Any]:
    """读取本地 FairyGUI 工程选择和桥接心跳，不主动唤醒编辑器。"""
    return _client.describe_status()


@mcp.tool()
def fgui_ping() -> dict[str, Any]:
    """唤醒 FairyGUI Editor 并验证桥接协议、版本和能力。"""
    return _client.call("ping")


@mcp.tool()
def fgui_use_project(project_path: str) -> dict[str, Any]:
    """为当前 MCP 会话选择 .fairy 文件、FairyGUI 工程目录或仓库目录。"""
    return _locator.use_project(project_path).as_dict()


@mcp.tool()
def fgui_get_project() -> dict[str, Any]:
    """读取当前 FairyGUI 工程信息。"""
    return _client.call("get_project")


@mcp.tool()
def fgui_list_packages() -> list[dict[str, Any]]:
    """列出当前 FairyGUI 工程中的全部包。"""
    return _client.call("list_packages")


@mcp.tool()
def fgui_create_package(
    package_name: str,
    conflict_policy: Literal["error", "reuse", "auto_rename"] = "error",
    save: bool = True,
) -> dict[str, Any]:
    """在当前 FairyGUI 工程中创建新包；这是磁盘写入操作，默认保存并回读 package.xml。

    conflict_policy 支持：
    - error（默认）：同名包或同名磁盘目录存在时拒绝（大小写不敏感）；
    - reuse：包已存在时直接打开并复用，不写入磁盘；
    - auto_rename：冲突时自动追加数字后缀生成唯一包名。
    """
    return _client.call(
        "create_package",
        {
            "packageName": package_name,
            "conflictPolicy": conflict_policy,
            "save": save,
        },
    )


@mcp.tool()
def fgui_list_items(package_name: str, item_type: str | None = None) -> dict[str, Any]:
    """列出指定包中的资源，可按 FairyGUI 资源类型过滤。"""
    params: dict[str, Any] = {"packageName": package_name}
    if item_type:
        params["type"] = item_type
    return _client.call("list_items", params)


@mcp.tool()
def fgui_open_document(package_name: str, item_name: str) -> dict[str, Any]:
    """按包名和资源名打开 FairyGUI 组件文档。"""
    return _client.call("open_document", {"packageName": package_name, "itemName": item_name})


@mcp.tool()
def fgui_create_component(
    package_name: str,
    component_name: str,
    width: float = 800,
    height: float = 600,
    folder_path: str = "",
    extension_id: str | None = None,
    exported: bool = True,
    auto_rename: bool = False,
    create_folders: bool = True,
    open_after_create: bool = True,
) -> dict[str, Any]:
    """在指定包中新建组件文档；默认打开但不保存，重名时默认拒绝。"""
    params: dict[str, Any] = {
        "packageName": package_name,
        "componentName": component_name,
        "width": width,
        "height": height,
        "folderPath": folder_path,
        "exported": exported,
        "autoRename": auto_rename,
        "createFolders": create_folders,
        "openAfterCreate": open_after_create,
    }
    if extension_id:
        params["extensionId"] = extension_id
    return _client.call("create_component", params)


@mcp.tool()
def fgui_move_resource(
    target_folder: str,
    url: str | None = None,
    package_name: str | None = None,
    item_name: str | None = None,
    item_path: str | None = None,
    item_id: str | None = None,
    target_package: str | None = None,
    create_folders: bool = True,
    conflict_policy: Literal["error", "auto_rename", "skip", "replace"] = "error",
    dependency_mode: Literal["selection", "same_package_unexported", "same_package"] = "selection",
    save: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """移动 FairyGUI 包内资源（支持同包目录整理与跨包迁移），同步更新包登记及跨包引用。

    默认 save=true 立即保存涉及包的 package.xml 并做磁盘与登记回读校验；不支持 Agent undo。
    同包移动保留 itemId 与 ui:// URL（不支持 replace）；跨包移动会更新 URL 与工程引用，
    并可通过 dependency_mode 控制是否携带同包依赖资源。存在未保存打开文档时默认拒绝。
    """
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        **_resource_target(url, package_name, item_name, item_path, item_id),
        "targetFolder": target_folder,
        "createFolders": create_folders,
        "conflictPolicy": conflict_policy,
        "dependencyMode": dependency_mode,
        "save": save,
    }
    if target_package and target_package.strip():
        params["targetPackage"] = target_package.strip()
    return _client.call("move_resource", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_copy_resource(
    url: str | None = None,
    package_name: str | None = None,
    item_name: str | None = None,
    item_path: str | None = None,
    item_id: str | None = None,
    target_package: str | None = None,
    target_folder: str | None = None,
    target_name: str | None = None,
    create_folders: bool = True,
    conflict_policy: Literal["error", "auto_rename", "skip", "replace"] = "error",
    dependency_mode: Literal["selection", "same_package_unexported", "same_package"] = "same_package_unexported",
    exported: bool | None = None,
    save: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """克隆 FairyGUI 包内组件或资源（支持同包复制与跨包整组件克隆），保留源包资源和既有引用不变。

    跨包克隆默认 dependency_mode="same_package_unexported"，会自动携带未导出的同包私有依赖并重写克隆体内部引用；
    同包克隆仅复制主资源并保留同包引用（不支持 replace）。target_folder 省略时同包默认留在源目录、跨包默认放到根目录 "/"。
    默认 save=true 立即保存目标包 package.xml 并回读校验目标落盘与源包完好；不支持 Agent undo。存在未保存打开文档时默认拒绝。
    """
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        **_resource_target(url, package_name, item_name, item_path, item_id),
        "createFolders": create_folders,
        "conflictPolicy": conflict_policy,
        "dependencyMode": dependency_mode,
        "save": save,
    }
    if target_package and target_package.strip():
        params["targetPackage"] = target_package.strip()
    if target_folder is not None:
        params["targetFolder"] = target_folder
    if target_name is not None:
        params["targetName"] = target_name
    if exported is not None:
        params["exported"] = exported
    return _client.call("copy_resource", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_import_image(
    package_name: str,
    source_path: str,
    folder_path: str = "",
    resource_name: str | None = None,
    conflict_policy: Literal["error", "auto_rename", "replace"] = "error",
    exported: bool = True,
    create_folders: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """从绝对本地路径导入图片；这是磁盘写入操作，支持拒绝、自动改名或替换同名图片。"""
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    resolved_source = Path(source_path).expanduser().resolve()
    params: dict[str, Any] = {
        "packageName": package_name,
        "sourcePath": str(resolved_source),
        "folderPath": folder_path,
        "conflictPolicy": conflict_policy,
        "exported": exported,
        "createFolders": create_folders,
    }
    if resource_name:
        params["resourceName"] = resource_name
    return _client.call("import_image", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_import_font(
    package_name: str,
    source_path: str,
    folder_path: str = "",
    resource_name: str | None = None,
    conflict_policy: Literal["error", "auto_rename", "replace"] = "error",
    exported: bool = True,
    create_folders: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """从绝对本地路径导入字体；这是磁盘写入操作，支持拒绝、自动改名或替换同名字体。"""
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    resolved_source = Path(source_path).expanduser().resolve()
    params: dict[str, Any] = {
        "packageName": package_name,
        "sourcePath": str(resolved_source),
        "folderPath": folder_path,
        "conflictPolicy": conflict_policy,
        "exported": exported,
        "createFolders": create_folders,
    }
    if resource_name:
        params["resourceName"] = resource_name
    return _client.call("import_font", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_create_button(
    package_name: str,
    button_name: str,
    width: float = 160,
    height: float = 60,
    folder_path: str = "",
    mode: Literal["common", "check", "radio"] = "common",
    image_urls: list[str] | None = None,
    create_text: bool = True,
    create_icon: bool = True,
    create_relations: bool = True,
    as_list_item: bool = False,
    exported: bool = True,
    auto_rename: bool = False,
    create_folders: bool = True,
    open_after_create: bool = True,
    extension_id: str | None = None,
) -> dict[str, Any]:
    """创建标准 FairyGUI Button 组件；状态图顺序为 up/down/over/selectedOver/disabled/selectedDisabled。"""
    params: dict[str, Any] = {
        "packageName": package_name,
        "buttonName": button_name,
        "width": width,
        "height": height,
        "folderPath": folder_path,
        "mode": mode,
        "imageUrls": image_urls or [],
        "createText": create_text,
        "createIcon": create_icon,
        "createRelations": create_relations,
        "asListItem": as_list_item,
        "exported": exported,
        "autoRename": auto_rename,
        "createFolders": create_folders,
        "openAfterCreate": open_after_create,
    }
    if extension_id:
        params["extensionId"] = extension_id
    return _client.call("create_button", params)


@mcp.tool()
def fgui_get_active_document() -> dict[str, Any]:
    """读取当前活动文档、修改状态和选择数量。"""
    return _client.call("get_active_document")


@mcp.tool()
def fgui_get_tree(max_depth: int = 12) -> dict[str, Any]:
    """读取当前组件对象树；修改前应先取得稳定的对象 ID 或路径。"""
    if max_depth < 0 or max_depth > 64:
        raise ValueError("max_depth 必须在 0 到 64 之间")
    return _client.call("get_tree", {"maxDepth": max_depth})


@mcp.tool()
def fgui_import_sound(
    package_name: str,
    source_path: str,
    folder_path: str = "",
    resource_name: str | None = None,
    conflict_policy: Literal["error", "auto_rename", "replace"] = "error",
    exported: bool = True,
    create_folders: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """从绝对本地路径导入声音资源；支持替换同名声音，属于磁盘写入。"""
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        "packageName": package_name,
        "sourcePath": str(Path(source_path).expanduser().resolve()),
        "folderPath": folder_path,
        "conflictPolicy": conflict_policy,
        "exported": exported,
        "createFolders": create_folders,
    }
    if resource_name:
        params["resourceName"] = resource_name
    return _client.call("import_sound", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_import_spine(
    package_name: str,
    source_path: str,
    atlas_path: str | None = None,
    texture_paths: list[str] | None = None,
    folder_path: str = "",
    resource_name: str | None = None,
    conflict_policy: Literal["error", "auto_rename", "replace"] = "error",
    exported: bool = True,
    create_folders: bool = True,
    fix_spine: bool = True,
    save: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """从本地绝对路径导入 Spine 资源（.skel/.skel.bytes/.json + .atlas.txt/.atlas + PNG，支持多页图集）。

    默认使用独立临时目录规范化三件套导入并写入 package.xml；conflict_policy="replace" 原路径覆盖同格式已有 Spine
    并保留原 itemId、URL 和工程引用。默认独立执行内置包围盒与锚点重算（不依赖外部 SpineFixer 插件）。
    """
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        "packageName": package_name,
        "sourcePath": str(Path(source_path).expanduser().resolve()),
        "folderPath": folder_path,
        "conflictPolicy": conflict_policy,
        "exported": exported,
        "createFolders": create_folders,
        "fixSpine": fix_spine,
        "save": save,
    }
    if atlas_path:
        params["atlasPath"] = str(Path(atlas_path).expanduser().resolve())
    if texture_paths is not None:
        if not texture_paths:
            raise ValueError("texture_paths 不能为空列表；如需自动按图集解析请省略该参数")
        params["texturePaths"] = [str(Path(path).expanduser().resolve()) for path in texture_paths]
    if resource_name:
        params["resourceName"] = resource_name
    return _client.call("import_spine", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_reload_package(
    package_name: str | None = None,
    package_id: str | None = None,
    unload_assets: bool = True,
    timeout_seconds: float = 15,
) -> dict[str, Any]:
    """刷新 FairyGUI Editor 内存中的包资源列表并回读变更摘要（底层调用原生 App.RefreshProject）。

    可指定 package_name 或 package_id 核验单包增删变更；两者均省略时返回全工程各包差异。
    存在未保存的打开文档时拒绝刷新，避免丢失编辑或触发模态弹窗。
    """
    if timeout_seconds < 1 or timeout_seconds > 120:
        raise ValueError("timeout_seconds 必须在 1 到 120 之间")
    params: dict[str, Any] = {
        "unloadAssets": unload_assets,
        "timeoutMs": int(min(60000, max(500, timeout_seconds * 1000))),
    }
    if package_name:
        params["packageName"] = package_name
    if package_id:
        params["packageId"] = package_id
    return _client.call("reload_package", params, timeout=timeout_seconds + 5)


@mcp.tool()
def fgui_create_movieclip(
    package_name: str,
    movieclip_name: str,
    frame_paths: list[str],
    folder_path: str = "",
    fps: int = 12,
    repeat_delay: int = 0,
    swing: bool = False,
    frame_delays: list[int] | None = None,
    conflict_policy: Literal["error", "auto_rename", "replace"] = "error",
    exported: bool = True,
    create_folders: bool = True,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """用有序绝对图片路径创建或替换 MovieClip；图片序列由 FairyGUI 原生动画资源处理。"""
    if not frame_paths:
        raise ValueError("frame_paths 至少需要一帧")
    if not 1 <= fps <= 255 or not 0 <= repeat_delay <= 255:
        raise ValueError("fps 必须是 1 到 255，repeat_delay 必须是 0 到 255 的额外延迟帧数")
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        "packageName": package_name,
        "movieClipName": movieclip_name,
        "framePaths": [str(Path(path).expanduser().resolve()) for path in frame_paths],
        "folderPath": folder_path,
        "fps": fps,
        "repeatDelay": repeat_delay,
        "swing": swing,
        "conflictPolicy": conflict_policy,
        "exported": exported,
        "createFolders": create_folders,
    }
    if frame_delays is not None:
        if len(frame_delays) != len(frame_paths) or any(delay < 0 or delay > 255 for delay in frame_delays):
            raise ValueError("frame_delays 必须与 frame_paths 等长，且每项在 0 到 255 之间")
        params["frameDelays"] = frame_delays
    return _client.call("create_movieclip", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_get_movieclip(
    url: str | None = None,
    package_name: str | None = None,
    item_name: str | None = None,
    item_path: str | None = None,
) -> dict[str, Any]:
    """读取 MovieClip 的帧、FPS、Swing 和 RepeatDelay 设置。"""
    return _client.call("get_movieclip", _resource_target(url, package_name, item_name, item_path))


@mcp.tool()
def fgui_update_movieclip(
    url: str | None = None,
    package_name: str | None = None,
    item_name: str | None = None,
    item_path: str | None = None,
    frame_paths: list[str] | None = None,
    fps: int | None = None,
    speed: float | None = None,
    repeat_delay: int | None = None,
    swing: bool | None = None,
    frame_delays: list[int] | None = None,
    exported: bool | None = None,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """更新已有 MovieClip；传入 frame_paths 时使用新的有序图片序列替换动画帧。"""
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    if fps is not None and not 1 <= fps <= 255:
        raise ValueError("fps 必须是 1 到 255 之间的整数")
    if repeat_delay is not None and not 0 <= repeat_delay <= 255:
        raise ValueError("repeat_delay 必须是 0 到 255 的额外延迟帧数")
    params = _resource_target(url, package_name, item_name, item_path)
    if frame_paths is not None:
        if not frame_paths:
            raise ValueError("frame_paths 至少需要一帧")
        params["framePaths"] = [str(Path(path).expanduser().resolve()) for path in frame_paths]
    if speed is not None and not 0.001 <= speed <= 1000:
        raise ValueError("speed 必须在 0.001 到 1000 之间")
    if frame_delays is not None and any(delay < 0 or delay > 255 for delay in frame_delays):
        raise ValueError("frame_delays 每项必须在 0 到 255 之间")
    updates = (("fps", fps), ("speed", speed), ("repeatDelay", repeat_delay), ("swing", swing), ("frameDelays", frame_delays), ("exported", exported))
    for key, value in updates:
        if value is not None:
            params[key] = value
    if not any(value is not None for _, value in updates) and frame_paths is None:
        raise ValueError("至少需要提供一个 MovieClip 更新字段")
    return _client.call("update_movieclip", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_remove_movieclip(
    force: bool = False,
    url: str | None = None,
    package_name: str | None = None,
    item_name: str | None = None,
    item_path: str | None = None,
) -> dict[str, Any]:
    """删除 MovieClip 包资源；这是不可逆资源操作，必须显式 force=True。"""
    params = _resource_target(url, package_name, item_name, item_path)
    params["force"] = force
    return _client.call("remove_movieclip", params)


@mcp.tool()
def fgui_list_transitions() -> list[dict[str, Any]]:
    """读取当前组件的全部 Transition 及类型化关键帧。"""
    return _client.call("list_transitions")


@mcp.tool()
def fgui_get_transition(name: str) -> dict[str, Any]:
    """按名称读取当前组件的一个 Transition。"""
    return _client.call("get_transition", {"name": name})


@mcp.tool()
def fgui_upsert_transition(transition: TransitionDefinition) -> dict[str, Any]:
    """声明式创建或完整替换一个 Transition；一次调用可由 fgui_undo/redo 原子回退。"""
    return _client.call("upsert_transition", {"transition": transition})


@mcp.tool()
def fgui_remove_transition(name: str) -> dict[str, Any]:
    """删除当前组件中的一个 Transition；可由 fgui_undo 恢复。"""
    return _client.call("remove_transition", {"name": name})


@mcp.tool()
def fgui_add_transition_item(name: str, item: TransitionItem) -> dict[str, Any]:
    """向 Transition 添加一个类型化关键帧轨道项。"""
    return _client.call("add_transition_item", {"name": name, "item": item})


@mcp.tool()
def fgui_update_transition_item(name: str, item_index: int, item: TransitionItem) -> dict[str, Any]:
    """替换 Transition 指定索引的关键帧项；可用 fgui_undo/redo 回退。"""
    if item_index < 0:
        raise ValueError("item_index 不能小于 0")
    return _client.call("update_transition_item", {"name": name, "itemIndex": item_index, "item": item})


@mcp.tool()
def fgui_remove_transition_item(name: str, item_index: int) -> dict[str, Any]:
    """删除 Transition 指定索引的关键帧项；可用 fgui_undo 恢复。"""
    if item_index < 0:
        raise ValueError("item_index 不能小于 0")
    return _client.call("remove_transition_item", {"name": name, "itemIndex": item_index})


@mcp.tool()
def fgui_preview_animation(
    kind: Literal["transition", "movieclip"],
    operation: Literal["play", "pause", "stop", "seek", "next", "previous", "status"],
    name: str | None = None,
    document_url: str | None = None,
    frame: int | None = None,
    times: int | None = None,
    delay: float | None = None,
    start_frame: int | None = None,
    end_frame: int | None = None,
    object_id: str | None = None,
    object_path: str | None = None,
    object_name: str | None = None,
) -> dict[str, Any]:
    """在 Editor 中播放、暂停、停止、跳帧或查询预览状态；预览不会保存到 FairyGUI 资源。"""
    params: dict[str, Any] = {"kind": kind, "operation": operation}
    if kind == "transition":
        if not name:
            raise ValueError("Transition 预览需要 name")
        params["target"] = {"name": name}
        if document_url:
            params["target"]["documentUrl"] = document_url
    else:
        params["target"] = _target(object_id, object_path, object_name)
    for key, value in (("frame", frame), ("times", times), ("delay", delay), ("startFrame", start_frame), ("endFrame", end_frame)):
        if value is not None:
            params[key] = value
    return _client.call("preview_animation", params)


@mcp.tool()
def fgui_get_history() -> dict[str, Any]:
    """读取 Agent 属性事务栈和 FairyGUI 原生撤销状态。"""
    return _client.call("get_history")


@mcp.tool()
def fgui_select_object(
    object_id: str | None = None,
    object_path: str | None = None,
    object_name: str | None = None,
) -> dict[str, Any]:
    """通过对象 ID、对象树路径或唯一名称选择一个对象。"""
    return _client.call("select_object", {"target": _target(object_id, object_path, object_name)})


@mcp.tool()
def fgui_get_gears(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属对象十类 Gear 的绑定、类型化默认/页面值、缓动、百分比/Display2 条件及可编辑能力；未知 Gear 返回原始 XML，只读不创建。"""
    return _client.call("get_gears", {"target": _target(object_id, object_path, object_name)})


@mcp.tool()
def fgui_set_gear(gear_type: GearType, controller_name: str, default_value: Any = None,
                  page_values: list[dict[str, Any]] | None = None, visible_page_ids: list[str] | None = None,
                  object_id: str | None = None, object_path: str | None = None, object_name: str | None = None,
                  save: bool = False, positions_in_percent: bool | None = None,
                  tween: dict[str, Any] | None = None, condition: Literal["and", "or"] | None = None) -> dict[str, Any]:
    """绑定控制器并完整替换一个 Gear 的配置，其它 Gear 保留；默认不保存，不支持 Agent undo。

    基础类型为 display/text/icon/xy/size/color；扩展类型见下文。display 使用 visible_page_ids，空数组表示所有页可见。
    其它类型必须提供 default_value 和 page_values=[{pageId: "0", value: ...}]，未列页面用默认值。
    text/icon 的 value 是字符串，图标限图片 ui:// 或空串；xy 为整数像素 {x,y}；size 为 {width,height,scaleX?,scaleY?}；
    color 为 {color:"#RRGGBB",strokeColor?:"#RRGGBB"}。省略缩放为 1，省略描边为黑色。文本不支持竖线。
    新类型：look={alpha:0..1,rotation,grayed:bool,touchable:bool}；animation={frame:int,playing:bool}；font_size 为1..10000整数。
    display2 使用 visible_page_ids，condition=and/or 与主 display 组合。xy 的 positions_in_percent=true 时每个值须同时提供 x/y 和 percentX/percentY（比例1表示父尺寸100%）。
    tween 是 xy/size/look/color 的补丁 {enabled?,duration?,delay?,ease?}，单位秒，duration为0.0001..3600，delay为0..3600，有名内置曲线，省略保留。
    不开放 timeScale 或动画名/皮肤覆盖；现有扩展动画配置只读，避免丢数据。仅当前文档直属对象。save=true 保存整个组件并回读 XML。
    """
    params: dict[str, Any] = {"target": _target(object_id, object_path, object_name), "gearType": gear_type, "controllerName": controller_name, "save": save}
    for key, value in (("defaultValue", default_value), ("pageValues", page_values), ("visiblePageIds", visible_page_ids), ("positionsInPercent", positions_in_percent), ("tween", tween), ("condition", condition)):
        if value is not None:
            params[key] = value
    return _controller_call("set_gear", params)


@mcp.tool()
def fgui_remove_gear(gear_type: GearType, object_id: str | None = None, object_path: str | None = None,
                     object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """删除指定已识别 Gear 的完整配置（页面值、默认值、缓动）并解除绑定；保留当前普通显示值，剩余 Display Gear 重算实际可见性，不恢复源默认值。默认不保存，无完整 Agent undo。"""
    return _controller_call("remove_gear", {"target": _target(object_id, object_path, object_name), "gearType": gear_type, "save": save})


def _controller_call(action: str, params: dict[str, Any]) -> Any:
    """保留生命周期拒绝的结构化影响清单，MCP 通用异常文本会丢失 code/details。"""
    try:
        return _client.call(action, params)
    except BridgeCommandError as error:
        value = {"code": error.code, "message": error.bridge_message, "details": error.details}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(value, ensure_ascii=False))], structuredContent=value, isError=True)


@mcp.tool()
def fgui_get_controller_actions(controller_name: str) -> dict[str, Any]:
    """读取根控制器联动执行顺序，以及当前/直属子组件的控制器页面 ID 与当前状态；索引从 0 开始。"""
    return _client.call("get_controller_actions", {"controllerName": controller_name})


@mcp.tool()
def fgui_upsert_controller_action(controller_name: str, action: dict[str, Any], action_index: int | None = None,
                                  save: bool = False) -> dict[str, Any]:
    """追加联动，或按 action_index 完整替换一个联动；其它联动保留。配置编辑不触发执行。

    action 通用字段：type、fromPageIds、toPageIds；页面条件省略/空数组匹配任意页，使用源控制器稳定 ID。
    type=change_page：objectId（空串/省略表示当前组件，否则直属子组件 ID）、controllerName、targetPageId；可选 targetMode=page_id（默认）/follow_index/follow_name，跟随模式不得提供 targetPageId。
    type=play_transition：transitionName、repeat（默认 1，-1 循环）、delay（默认 0 秒）、stopOnExit（默认 false）。
    跟随模式用有名 targetMode；拒绝直接传特殊字符串、自引用/循环。增删后重新读取索引。
    默认不保存、不支持 Agent undo；save=true 保存整个父组件并校验联动 XML，不写子组件资源。
    """
    params: dict[str, Any] = {"controllerName": controller_name, "action": action, "save": save}
    if action_index is not None:
        params["actionIndex"] = action_index
    return _controller_call("upsert_controller_action", params)


@mcp.tool()
def fgui_remove_controller_action(controller_name: str, action_index: int, save: bool = False) -> dict[str, Any]:
    """删除指定索引联动，其余保持顺序；不删除 Controller 页面。默认不保存、不支持 Agent undo。"""
    return _client.call("remove_controller_action", {"controllerName": controller_name, "actionIndex": action_index, "save": save})


@mcp.tool()
def fgui_get_controllers() -> dict[str, Any]:
    """读取当前文档根组件的控制器、页面 ID/名称/索引和当前页；嵌套组件需先打开所属文档。"""
    return _client.call("get_controllers")


@mcp.tool()
def fgui_get_controller_references(controller_name: str, page_id: str | None = None) -> dict[str, Any]:
    """只读扫描全部包组件与打开文档的 Gear、绑定、联动、首页和外部实例引用。complete=false 时不得删改；page_id 可过滤页面影响。"""
    params: dict[str, Any] = {"controllerName": controller_name}
    if page_id is not None:
        params["pageId"] = page_id
    return _client.call("get_controller_references", params)


@mcp.tool()
def fgui_rename_controller(controller_name: str, name: str, reference_policy: Literal["reject", "local"] = "reject", save: bool = False) -> dict[str, Any]:
    """重命名根控制器。默认拒绝引用；local 同步已验证本地引用，外部实例/未知范围写前拒绝并返回 impact。"""
    return _controller_call("rename_controller", {"controllerName": controller_name, "name": name, "referencePolicy": reference_policy, "save": save})


@mcp.tool()
def fgui_remove_controller(controller_name: str, reference_policy: Literal["reject", "local"] = "reject", save: bool = False) -> dict[str, Any]:
    """删除根控制器。local 明确删除引用的完整 Gear/联动并解绑按钮/List/Scroll；不自动修改外部文档，不提供 force。"""
    return _controller_call("remove_controller", {"controllerName": controller_name, "referencePolicy": reference_policy, "save": save})


@mcp.tool()
def fgui_remove_controller_page(controller_name: str, page_id: str, reference_policy: Literal["reject", "local"] = "reject",
                                replacement_page_id: str | None = None, save: bool = False) -> dict[str, Any]:
    """删除页面，保留其它页面 ID；最后一页拒绝。删除首页/当前页须 replacement_page_id；首页转为 specific。local 清理完整相关 Gear/联动及绑定。"""
    params: dict[str, Any] = {"controllerName": controller_name, "pageId": page_id, "referencePolicy": reference_policy, "save": save}
    if replacement_page_id is not None:
        params["replacementPageId"] = replacement_page_id
    return _controller_call("remove_controller_page", params)


@mcp.tool()
def fgui_reorder_controller_pages(controller_name: str, ordered_page_ids: list[str], save: bool = False) -> dict[str, Any]:
    """按全部稳定页面 ID 的最终顺序重排；保留当前选中 ID，不触发联动。default 首页随首项、follow_index 随新索引；specific 首页 ID 不变。"""
    return _controller_call("reorder_controller_pages", {"controllerName": controller_name, "orderedPageIds": ordered_page_ids, "save": save})


@mcp.tool()
def fgui_reorder_controller_actions(controller_name: str, ordered_indices: list[int], save: bool = False) -> dict[str, Any]:
    """按调用前全部联动索引的最终顺序重排；保留原生对象和未知类型，不执行联动；完成后重新读取索引。"""
    return _controller_call("reorder_controller_actions", {"controllerName": controller_name, "orderedIndices": ordered_indices, "save": save})


@mcp.tool()
def fgui_create_controller(name: str, page_names: list[str] | None = None, page_remarks: list[str] | None = None, save: bool = False) -> dict[str, Any]:
    """创建控制器，可指定初始页面名称及按顺序对应的页面备注（page_remarks）；省略时创建空控制器，指定页面时选中第一页。重名拒绝，默认不保存，不支持 Agent undo。"""
    params: dict[str, Any] = {"name": name, "pages": page_names if page_names is not None else [], "save": save}
    if page_remarks is not None:
        params["pageRemarks"] = page_remarks
    return _client.call("create_controller", params)


@mcp.tool()
def fgui_add_controller_page(controller_name: str, name: str, remark: str | None = None, save: bool = False) -> dict[str, Any]:
    """在控制器末尾添加页面（可附带页面备注 remark），保留已有页面 ID；默认不保存，save=true 保存整个组件并回读 XML。"""
    params: dict[str, Any] = {"controllerName": controller_name, "name": name, "save": save}
    if remark is not None:
        params["remark"] = remark
    return _client.call("add_controller_page", params)


def _controller_page_target(page_id: str | None, page_name: str | None, page_index: int | None) -> dict[str, Any]:
    values = {key: value for key, value in (("pageId", page_id), ("pageName", page_name), ("pageIndex", page_index)) if value is not None}
    if len(values) != 1:
        raise ValueError("必须且只能提供 page_id、page_name、page_index 之一；优先使用稳定 page_id")
    return values


@mcp.tool()
def fgui_rename_controller_page(controller_name: str, name: str, page_id: str | None = None,
                                page_name: str | None = None, page_index: int | None = None, save: bool = False) -> dict[str, Any]:
    """重命名页面并保留 ID/Gear 引用；页面定位三选一，默认不保存，不支持删除或 Agent undo。"""
    return _client.call("rename_controller_page", {"controllerName": controller_name, "name": name, "save": save,
                                                    **_controller_page_target(page_id, page_name, page_index)})


@mcp.tool()
def fgui_set_controller_page(controller_name: str, page_id: str | None = None, page_name: str | None = None,
                             page_index: int | None = None, save: bool = False) -> dict[str, Any]:
    """切换当前页并应用原生 Gear/联动；不修改运行时 homePage，默认不保存，不支持 Agent undo。

    页面定位三选一，名称重复时使用 page_id。save=true 保存整个组件并校验 XML。
    失败可能已有联动效果，保留实际状态并报告，不假装完整回滚。
    """
    return _client.call("set_controller_page", {"controllerName": controller_name, "save": save,
                                                 **_controller_page_target(page_id, page_name, page_index)})


@mcp.tool()
def fgui_get_component_instance(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取当前文档直属组件实例的控制器、页面、导出信息及文本/图标属性的覆盖值和实际值；不修改源组件。"""
    return _editing_call("get_component_instance", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_component_instance_controller(controller_name: str, page_id: str | None = None, page_name: str | None = None,
                                          page_index: int | None = None, object_id: str | None = None, object_path: str | None = None,
                                          object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置单个直属组件实例已导出的控制器覆盖页；页面定位三选一。保存父文档，不改源组件及其他实例。"""
    return _editing_call("set_component_instance_controller", object_id, object_path, object_name, controllerName=controller_name,
                         **_controller_page_target(page_id, page_name, page_index), save=save)


@mcp.tool()
def fgui_set_component_instance_property(child_path: str, property_id: Literal[0, 1], value: str, object_id: str | None = None,
                                        object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置实例已暴露的文本(0)/图标(1)覆盖值；child_path 是实例内部点分路径。value 为字符串（含空串），不支持 null 清除。"""
    return _editing_call("set_component_instance_property", object_id, object_path, object_name, childPath=child_path,
                         propertyId=property_id, value=value, save=save)


@mcp.tool()
def fgui_get_component_properties() -> dict[str, Any]:
    """读取当前根组件的文本/图标自定义属性定义；控制器导出信息通过 get_controllers 读取。"""
    return _client.call("get_component_properties")


@mcp.tool()
def fgui_upsert_component_property(child_path: str, property_id: Literal[0, 1], label: str | None = None, save: bool = False) -> dict[str, Any]:
    """在当前根组件创建/修改自定义属性映射，支持内部点分路径；0=文本，1=图标。省略 label 保留备注，空串清空；不修改默认文本/图标。"""
    params: dict[str, Any] = {"childPath": child_path, "propertyId": property_id, "save": save}
    if label is not None:
        params["label"] = label
    return _client.call("upsert_component_property", params)


@mcp.tool()
def fgui_remove_component_property(child_path: str, property_id: Literal[0, 1], save: bool = False) -> dict[str, Any]:
    """移除当前根组件的指定属性映射，保留内部元件和默认值；缺失为无变化。不清理其他文档实例已有覆盖。"""
    return _client.call("remove_component_property", {"childPath": child_path, "propertyId": property_id, "save": save})


@mcp.tool()
def fgui_set_controller_properties(controller_name: str, settings: dict[str, Any], save: bool = False) -> dict[str, Any]:
    """设置根控制器 exported/alias/autoRadioGroupDepth/homePageType/homePage/pageRemarks。首页类型 default/specific/branch/variable；specific 使用页面 ID，variable 使用变量名，default/branch 清空 homePage；pageRemarks 为 {pageId: remark} 映射（空串清空备注）；保留当前预览页。默认不保存。"""
    return _controller_call("set_controller_properties", {"controllerName": controller_name, "settings": settings, "save": save})


@mcp.tool()
def fgui_get_loader3d(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, include_asset_info: bool = True) -> dict[str, Any]:
    """读取 Loader3D 和包内 Spine 动画/皮肤；加载失败明确返回列表不可用。"""
    return _client.call("get_loader3d", {"target": _target(object_id, object_path, object_name), "includeAssetInfo": include_asset_info}, timeout=12)


@mcp.tool()
def fgui_set_loader3d(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None,
                     resource_url: str | None = None, animation_name: str | None = None, skin_name: str | None = None,
                     playing: bool | None = None, loop: bool | None = None, frame: int | None = None,
                     save: bool = False, verify: bool = True, skip_name_validation: bool = False, fix_spine: bool = True) -> dict[str, Any]:
    """修改当前组件直属 Loader3D；缺省不改，空字符串清除。默认不保存，不支持 Agent undo。

    明确绑定 resource_url 时默认按 SpineFixer 修复并保存资源包，独立于组件 save。
    截图与写操作独立；未获取图像应要求用户自行验证，不能因此回滚。
    """
    params = {"target": _target(object_id, object_path, object_name), "save": save, "verify": verify, "skipNameValidation": skip_name_validation, "fixSpine": fix_spine}
    for key, value in (("url", resource_url), ("animationName", animation_name), ("skinName", skin_name), ("playing", playing), ("loop", loop), ("frame", frame)):
        if value is not None:
            params[key] = value
    return _client.call("set_loader3d", params, timeout=12)


@mcp.tool()
def fgui_fix_spine_anchor(url: str | None = None, package_name: str | None = None, item_name: str | None = None, item_path: str | None = None) -> dict[str, Any]:
    """独立内置算法重算并修复包内 Spine（4.0~4.2 .skel 或 .json）的包围盒尺寸、锚点和 pma=false，并保存所属包。

    不依赖外部 SpineFixer 插件；导入完成后可独立调用。包元数据写入不受组件 save 控制，也不能由文档 undo/discard 回滚。
    """
    return _client.call("fix_spine_anchor", _resource_target(url, package_name, item_name, item_path))


@mcp.tool()
def fgui_capture_document(scale: float = 1, expected_document_url: str | None = None) -> CallToolResult:
    """返回当前组件 PNG 图像块；大体正确即可，不要求动画帧一致。

    获取图片失败时保留修改并要求用户在 Editor 自行验证；图片返回后仍需观察，不能自动宣称视觉通过。
    """
    try:
        # 请求前固定工程路径，避免响应后工程选择变化导致读取另一工程。
        root = _client.project_context().queue_root
        result = _client.call("capture_document", {"scale": scale, "expectedDocumentUrl": expected_document_url}, timeout=20)
        return capture_result(root, result)
    except Exception as error:
        return manual_verification(str(error))


@mcp.tool()
def fgui_set_property(
    property_name: str,
    value: Any,
    object_id: str | None = None,
    object_path: str | None = None,
    object_name: str | None = None,
) -> dict[str, Any]:
    """修改白名单属性但不保存；该操作进入 Agent 属性 undo/redo 事务栈。"""
    return _client.call(
        "set_property",
        {
            "target": _target(object_id, object_path, object_name),
            "property": property_name,
            "value": value,
        },
    )


@mcp.tool()
def fgui_replace_object_resource(resource_url: str, object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, expected_type: str = "", state: str | None = None, save: bool = False, verify: bool = True, preserve_size: bool = True) -> dict[str, Any]:
    """原生替换 Image/Loader 图片或直属组件实例。expected_type 为空时按对象推断，否则校验 image/component。

    默认保留尺寸；preserve_size=false 不额外恢复尺寸，遵循 Editor 原生替换行为。组件保存始终核对完整 XML。组件内部结构和覆盖遵循 Editor 替换语义，返回前后 overrides，旧路径不保证继承。
    Button 状态暂不支持；没有完整 Agent 撤销，失败不自动回滚。
    """
    params: dict[str, Any] = {"target": _target(object_id, object_path, object_name), "resourceURL": resource_url, "expectedType": expected_type, "save": save, "verify": verify, "preserveSize": preserve_size}
    if state: params["state"] = state
    return _client.call("replace_object_resource", params)


@mcp.tool()
def fgui_convert_object(
    object_id: str | None = None,
    object_path: str | None = None,
    object_name: str | None = None,
    target_resource_url: str | None = None,
    target_type: str | None = None,
    preserve_size: bool = True,
    save: bool = False,
) -> dict[str, Any]:
    """就地转换当前文档直属显示对象类型（image/loader/component/loader3d），保留稳定 ID、显示层级、外层几何属性与 Gear/Relation。

    target_resource_url（ui:// component 或 image 资源）与 target_type（loader/loader3d）二选一必填。
    不静默删除或修改根组件 customProperties；如存在受影响路径将在 affectedCustomProperties 与 warnings 中提示。默认不保存，无完整 Agent 撤销。
    """
    if bool(target_resource_url) == bool(target_type):
        raise ValueError("必须且只能提供 target_resource_url 或 target_type 之一")
    params: dict[str, Any] = {"target": _target(object_id, object_path, object_name), "preserveSize": preserve_size, "save": save}
    if target_resource_url:
        params["targetResourceURL"] = target_resource_url
    if target_type:
        params["targetType"] = target_type
    return _client.call("convert_object", params)


@mcp.tool()
def fgui_get_text_style(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取 TextField/RichText 的统一文本样式。"""
    return _client.call("get_text_style", {"target": _target(object_id, object_path, object_name)})


@mcp.tool()
def fgui_set_text_style(style: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False, verify: bool = True) -> dict[str, Any]:
    """设置 TextField/RichText 的统一文本样式。"""
    return _client.call("set_text_style", {"target": _target(object_id, object_path, object_name), "style": style, "save": save, "verify": verify})


@mcp.tool()
def fgui_verify_document(max_depth: int = 12, object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, expected: dict[str, Any] | None = None, read_xml: bool = True, include_tree: bool | None = None) -> dict[str, Any]:
    """只读验证 target 的 expected 属性（含 customData、根 remark、文本样式、Loader3D 等）；默认比对磁盘 XML，不保存、不重载。无 expected 时仅返回快照。"""
    params: dict[str, Any] = {"maxDepth": max_depth, "readXml": read_xml}
    if include_tree is not None:
        params["includeTree"] = include_tree
    if expected is not None:
        if not any((object_id, object_path, object_name)):
            raise ValueError("expected 必须提供 target")
        params["expected"] = expected
    if any((object_id, object_path, object_name)): params["target"] = _target(object_id, object_path, object_name)
    return _client.call("verify_document", params)


@mcp.tool()
def fgui_get_objects(document_url: str, targets: list[dict[str, str]], fields: list[str] | None = None) -> dict[str, Any]:
    """批量读取根/直属对象的指定字段（含 customData、根 remark 等）及 revision；targets 每项仅 id/path/name 之一，空数组仅取 revision。默认读位置尺寸，不展开子树。"""
    params: dict[str, Any] = {"documentUrl": document_url, "targets": targets}
    if fields is not None:
        params["fields"] = fields
    return _client.call("get_objects", params)


@mcp.tool()
def fgui_get_child_order() -> dict[str, Any]:
    """读取当前根下全部直属对象的稳定 ID、完整 child index 顺序、分组与渲染模式；末尾在常规 ascent 模式绘制于前。"""
    return _client.call("get_child_order")


@mcp.tool()
def fgui_reorder_objects(ordered_ids: list[str], save: bool = False) -> dict[str, Any]:
    """按完整 ID 清单重排当前根下全部对象，拒绝重复、遗漏、外来 ID；返回 beforeOrder/afterOrder。

    不修改分组或 childrenRenderOrder。默认不保存；save=true 保存整个组件并核对原生 XML，失败不自动回滚。
    """
    return _client.call("reorder_objects", {"orderedIds": ordered_ids, "save": save})


@mcp.tool()
def fgui_duplicate_objects(targets: list[dict[str, str]], offset: dict[str, Any] | None = None, naming_policy: Literal["auto_rename", "error"] = "auto_rename", names: dict[str, str] | None = None, external_references: Literal["reject", "preserve"] = "reject", refs: dict[str, str] | None = None, save: bool = False) -> dict[str, Any]:
    """复制当前文档 1..200 个直属对象；target 每项仅 id/path/name，组会展开全部成员。ID 由 Editor 分配，不经过剪贴板。

    offset={x,y} 默认0；names 按源 ID 指定名称，缺省为原名_copy；命名冲突默认加序号，error 写前拒绝。
    内部 Relation/分组重映射；集合外引用默认拒绝，preserve 明确保留。只复制父文档配置，不复制共享资源或根控制器/Transition，不改根遮罩引用。
    返回 created、idMap、实际顺序；refs={源ID:别名} 返回 aliases，批量后续可用 $别名。多对象复制禁止单一操作 ref。
    GearXY 非零偏移须为整数，百分比位置 Gear 仅零偏移；默认不保存，无完整撤销，失败返回已创建 ID。
    """
    # 保留 offset 原始 JSON 类型，由原生预检拒绝字符串/布尔值，避免 Pydantic 自动转数值后发生意外复制。
    params: dict[str, Any] = {"targets": targets, "namingPolicy": naming_policy, "externalReferences": external_references, "save": save}
    if offset is not None: params["offset"] = offset
    if names is not None: params["names"] = names
    if refs is not None: params["refs"] = refs
    return _client.call("duplicate_objects", params)


@mcp.tool()
def fgui_apply_batch(document_url: str, expected_revision: str, operation_key: str, operations: list[dict[str, Any]], dry_run: bool = False, save: bool = False, verbose: bool = False) -> CallToolResult:
    """一条队列请求执行 1..200 项白名单操作；每项 {action,params,ref?}。params 用 Bridge camelCase，target={id/path/name}；创建 ref 后用 target.id='$ref' 引用，复制用 params.refs={源ID:别名}，多对象复制禁止操作级 ref。支持原生创建/插入/复制/全序重排、属性/文本/绑定/布局/分组/关系/Gear/控制器及对象移除，禁止导入发布或逐步保存。dry_run 仅结构/引用预检；失败可能部分执行、不自动保存/回滚。超时用 operation_key 查回执，相同键参数不能改变。默认摘要；save=true 仅整批结束保存当前组件。"""
    validate_batch(operations, operation_key)
    params = {"documentUrl": document_url, "expectedRevision": expected_revision, "operationKey": operation_key,
              "operations": operations, "dryRun": dry_run, "save": save, "verbose": verbose}
    try:
        value = _client.call("apply_batch", params, timeout=60)
    except TimeoutError as error:
        raise TimeoutError(f"{error} operation_key={operation_key}；先调用 fgui_get_batch_result。") from error
    return batch_tool_result(value)


@mcp.tool()
def fgui_get_batch_result(document_url: str, operation_key: str, verbose: bool = False) -> dict[str, Any]:
    """查询当前 Editor 进程实例的批量回执；unknown/running 不代表可安全重试。不会切换文档或重新执行。"""
    validate_operation_key(operation_key)
    return _client.call("get_batch_result", {"documentUrl": document_url, "operationKey": operation_key, "verbose": verbose})


@mcp.tool()
def fgui_capture_states(document_url: str, states: list[dict[str, Any]], scale: float = 0.5, columns: int = 3, max_cell: int = 640) -> CallToolResult:
    """一次请求按 [{label,controllers:{控制器名:页面ID}}] 截取 1..12 个设计态，finally 恢复指定根控制器。返回一张编号联系图，metadata 映射完整标签和原图路径；不保存，生成图不等于视觉验收。"""
    if not 1 <= columns <= 4 or not 128 <= max_cell <= 1024:
        raise ValueError("columns 范围 1..4，max_cell 范围 128..1024")
    root = _client.project_context().queue_root
    value = _client.call("capture_states", {"documentUrl": document_url, "states": states, "scale": scale}, timeout=60)
    try:
        return capture_states_result(root, value, columns, max_cell)
    except (OSError, ValueError) as error:
        # Preview restoration is complete on the Editor side even if contact-sheet decoding fails.
        metadata = {**value, "visualVerificationStatus": "manual_required", "reason": f"联系图读取失败：{error}"}
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(metadata, ensure_ascii=False))])


@mcp.tool()
def fgui_begin_external_edit(document_url: str) -> dict[str, Any]:
    """已授权界面任务内的 XML 编辑交接，无需另行申请 XML 许可。要求当前文档干净，返回绑定原生文档及完整快照的 token/文件路径；不保存。因缺少工具接口而转用 XML 时，最终报告须说明具体缺口、修改范围与校验/重载结果。"""
    return _client.call("begin_external_edit", {"documentUrl": document_url})


@mcp.tool()
def fgui_finish_external_edit(document_url: str, token: str, allow_unchanged_dirty: bool = False) -> dict[str, Any]:
    """外部 XML 写入后重载原生文档，要求内存快照未变且 token 未使用。不写 XML、不保存、不发布。仅完整快照不变时可显式允许 dirty；其他内存修改始终拒绝。"""
    return _client.call("finish_external_edit", {"documentUrl": document_url, "token": token, "allowUnchangedDirty": allow_unchanged_dirty})


@mcp.tool()
def fgui_diagnostics(limit: int = 20) -> dict[str, Any]:
    """读取本 MCP 进程最近 1..100 次 Bridge 计时/字节记录，不连接 Editor；不含调用端分发或模型耗时。"""
    return _client.diagnostics(limit)


def _editing_call(action: str, object_id: str | None, object_path: str | None, object_name: str | None, **params: Any) -> dict[str, Any]:
    return _client.call(action, {"target": _target(object_id, object_path, object_name), **params})


@mcp.tool()
def fgui_get_image_settings(url: str | None = None, package_name: str | None = None, item_name: str | None = None, item_path: str | None = None) -> dict[str, Any]:
    """读取图片资源缩放方式、九宫格中心矩形及平铺位标志。"""
    return _client.call("get_image_settings", _resource_target(url, package_name, item_name, item_path))


@mcp.tool()
def fgui_set_image_settings(settings: dict[str, Any], url: str | None = None, package_name: str | None = None, item_name: str | None = None, item_path: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置图片 scaleMode(none/9grid/tile)、scale9Grid({x,y,width,height})、gridTile(0..31)。影响所有引用；save=true 保存整个所属包并回读。"""
    return _client.call("set_image_settings", {**_resource_target(url, package_name, item_name, item_path), "settings": settings, "save": save})


def _widget_call(action: str, object_id: str | None, object_path: str | None, object_name: str | None, **params: Any) -> dict[str, Any]:
    """控件省略定位时指向当前定义，显式定位仅允许父文档直属实例。"""
    target = _target(object_id, object_path, object_name) if any(v is not None for v in (object_id, object_path, object_name)) else {"path": "root"}
    return _client.call(action, {"target": target, **params})


@mcp.tool()
def fgui_get_progress_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取 ProgressBar 的 scope、可写设置、只读共享定义及不持久化的定义预览值。"""
    return _widget_call("get_progress_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_progress_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """当前定义只写 titleType(percent/valueAndmax/value/max)、reverse；直属实例写 min/max/value(整数)、sound(声音 ui://，空串清除)、volume(Editor整数百分数0..100)。整体范围须 min < max 且 value 在范围内；省略保持，默认不保存，save=true 保存整个当前组件，不修改共享定义。"""
    return _widget_call("set_progress_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_slider_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取 Slider 的 scope、范围和只读共享设置；定义预览范围不是持久化默认值。"""
    return _widget_call("get_slider_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_slider_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """当前定义写 titleType(percent/valueAndmax/value/max)、reverse、wholeNumbers、changeOnClick；直属实例仅写整数 min/max/value（当前 Editor 小数配置不能可靠重载）。范围须 min < max 且 value 在范围内；wholeNumbers 决定交互取整，不解除本接口的整数持久化限制。默认不保存，save=true 保存整个当前组件，无完整事务回滚。"""
    return _widget_call("set_slider_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_combo_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取 ComboBox 的定义/实例作用域、可写字段、有名选项 title/value/icon、只读下拉引用和当前显示。"""
    return _widget_call("get_combo_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_combo_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """当前定义只写 dropdown(含唯一直属 list 的组件 ui://，空串清除)；直属实例写 items 最终有序清单、title/icon、visibleItemCount(1..10000)、direction(auto/up/down)、selectionController、sound/volume(整数百分数0..100)、clearOnPublish。每项必须含字符串 title/value，icon 可省略或空串；items=[] 清空。绑定选择控制器时按当前索引显示最终选项，title/icon 不可显式写，清空需同时解除绑定；selectedIndex 不支持独立保存。默认不保存，save=true 保存整个当前组件。"""
    return _widget_call("set_combo_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_button_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取按钮设置、scope、writableFields 和覆盖标记。省略目标读取当前按钮定义；指定目标仅支持直属 Button 实例。"""
    target = _target(object_id, object_path, object_name) if any(v is not None for v in (object_id, object_path, object_name)) else {"path": "root"}
    return _client.call("get_button_settings", {"target": target})


@mcp.tool()
def fgui_set_button_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """省略目标编辑当前按钮定义：mode(common/check/radio)、titleColor、titleFontSize、sound、volume(0..100)、downEffect(none/tint/scale)、downEffectValue(0..1)。

    直属实例只支持 title/selectedTitle/icon/selectedIcon/titleColor/titleFontSize/sound/volume，自动设置必要覆盖标记，不改共享定义。
    图标/音效为对应包内 ui:// URL，空串清除；定义空音效恢复项目默认，实例空音效明确静音。省略保持；selected 仍用 button_binding。
    默认不保存；save=true 保存整个当前组件并核对原生 XML，无完整事务回滚。
    """
    target = _target(object_id, object_path, object_name) if any(v is not None for v in (object_id, object_path, object_name)) else {"path": "root"}
    return _client.call("set_button_settings", {"target": target, "settings": settings, "save": save})


@mcp.tool()
def fgui_get_button_state_resources() -> dict[str, Any]:
    """读取当前按钮定义六态图片、稳定 pageId/targetId 和可写性。只识别显示 Gear 或 Loader Icon Gear；复杂/不唯一结构返回 unsupported_mapping。"""
    return _client.call("get_button_state_resources")


@mcp.tool()
def fgui_set_button_state_resources(settings: dict[str, Any], save: bool = False) -> dict[str, Any]:
    """编辑当前按钮定义六态：up/down/over/selectedOver/disabled/selectedDisabled。省略保持，图片 ui:// URL 替换，空串清空对应状态内容。

    不自动创建缺失页面或猜测自定义结构；空 Image 经 Editor 原生转换为 Loader，保留 ID/布局/Gear/Relation 并返回 conversions。
    此操作影响共享定义的所有实例，不跨文档，不进入实例批量；默认不保存，save=true 保存整个定义并回读。
    """
    return _client.call("set_button_state_resources", {"settings": settings, "save": save})


@mcp.tool()
def fgui_get_graph_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 Graph 的类型、填充/线条及当前类型使用的几何参数；不返回非活动类型的缓存。"""
    return _editing_call("get_graph_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_graph_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置直属 Graph。type=empty/rect/ellipse/polygon/regular_polygon；fillColor/lineColor 为 RGB/RGBA，lineSize 非负。

    rect 的 cornerRadius=[左上,右上,左下,右下]，全0清除；polygon 的 points=[{x,y},...] 为3..1024个局部坐标，切入多边形必须提供。
    regular_polygon 的 sides=3..256、startAngle=-360..360、distances 为各顶点非负半径倍率，长度等于边数；改变边数时保留旧倍率公共前缀，新顶点为1。
    非当前类型的几何字段拒绝；省略保持，默认不保存；save=true 保存整个组件并核对 XML，无完整 Agent 撤销。
    """
    return _editing_call("set_graph_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_image_display(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 Image 的染色、翻转和当前启用的填充参数；包级九宫格另用 get_image_settings。"""
    return _editing_call("get_image_display", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_image_display(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 Image 的 color、alpha(0..1)、flip(none/hz/vt/both)、fillMethod(none/hz/vt/radial90/radial180/radial360)。
    RGB color 保留 alpha；RGBA 的 A 写入对象 alpha，两者不能同时提供；alpha 按原生 XML 规范化为三位小数，读取返回 RGB color 和独立 alpha。

    fillAmount 使用 Editor 百分数0..100；fillOrigin 在线性填充为0..1、径向为0..3；fillClockwise 仅径向填充可写。
    关闭填充时不能同时提供填充参数，切换方式需保证原点有效。只改显示实例，不改图片资源/九宫格；默认不保存。
    """
    return _editing_call("set_image_display", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_filter_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属显示对象颜色滤镜；仅 type=color 返回参数，其他类型只读类型标识。逻辑 Group 不支持。"""
    return _editing_call("get_filter_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_filter_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置直属显示对象颜色滤镜：type=color，brightness/contrast/saturation/hue 均为-1..1，0有效。

    已有 color 滤镜可只改部分参数；从其他类型启用必须显式 type=color，未提供参数用0。{type:none} 明确清除，不能混传颜色参数。
    不修改 blendMode、不改共享定义；不支持根/逻辑 Group。默认不保存，无完整 Agent 撤销；保存核对当前组件 XML。
    """
    return _editing_call("set_filter_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_create_object(object_type: str, name: str | None = None, x: float = 0, y: float = 0, width: float = 100, height: float = 30, insert_index: int | None = None, group_member_ids: list[str] | None = None, save: bool = False) -> dict[str, Any]:
    """在当前文档创建 text/richtext/inputtext/loader/loader3d/list/group/graph。分组边界由成员决定，save=true 的 group 必须提供 group_member_ids；默认不保存，无完整 Agent 结构撤销。"""
    params: dict[str, Any] = {"objectType": object_type, "x": x, "y": y, "width": width, "height": height, "save": save}
    if name is not None: params["name"] = name
    if insert_index is not None: params["insertIndex"] = insert_index
    if group_member_ids is not None: params["groupMemberIds"] = group_member_ids
    return _client.call("create_object", params)


@mcp.tool()
def fgui_set_properties(properties: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """批量设置白名单属性；先处理 Pivot/自动尺寸，再写尺寸，最后写坐标。尺寸与自动尺寸冲突时写入前拒绝；默认不保存。"""
    return _editing_call("set_properties", object_id, object_path, object_name, properties=properties, save=save)


@mcp.tool()
def fgui_get_button_binding(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 Button 实例的父控制器、页面 ID、选中状态及可用控制器。"""
    return _editing_call("get_button_binding", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_button_binding(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 Button 的 controllerName、pageId、selected；空 controllerName 解除绑定。按原生点击行为切换父控制器，默认不保存。"""
    return _editing_call("set_button_binding", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_list_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 List 布局/选择设置；0.18.0 插件还返回选择控制器、折叠不可见项、点击滚入视野、树开关/缩进/展开方式，以及 tree 父子结构诊断。"""
    return _editing_call("get_list_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_list_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置直属 List 的 layout、repeatX/repeatY、lineGap/columnGap、align/vAlign、autoResizeItem、selectionMode、clearOnPublish。

    0.18.0 新增 selectionController（父文档控制器名称，空串解除）、foldInvisibleItems、scrollItemToViewOnClick、treeViewEnabled、indent（非负整数）、clickToExpand（0不自动/1单击/2双击）。
    树专用字段需开启树模式；关闭树前先用 items 将全部 level 显式设为0，避免原生序列化丢失层级。不设置逐项默认展开状态，不改分页控制器和共享资源。默认不保存，save=true 保存整个当前组件。
    """
    return _editing_call("set_list_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_list_item_resources(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 List 的 defaultItem、预置项资源/有效资源、名称/标题/图标、level及内部覆盖；0.18.0 插件附带只读 tree 节点 parentIndex/isFolder 和非法层级诊断。不修改文档。"""
    return _editing_call("get_list_item_resources", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_list_item_resources(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """编辑直属 List 的 defaultItem 和预置项。items 是最终有序清单：sourceIndex 引用调用前的项并保留未提供属性，无 sourceIndex 为新增，遗漏为删除；[] 清空。

    项字段：url（空串继承默认项）、name/title/icon/selectedTitle/selectedIcon（空串清空）、properties（完整替换覆盖数组，省略则保留）。
    property 格式为 {target, propertyId, value}，ID=-1/0/1 对应控制器/文本/图标；value 为字符串。资源必须是工程内组件 ui:// URL。
    0.18.0 的 items 支持 level=0..255 整数：树项按前序，首项为0，相邻只能加深一级；普通列表只允许0。sourceIndex仍引用调用前清单，复制时省略level/覆盖值保持；父项由顺序推断，没有独立空文件夹或expanded字段。
    默认不保存；save=true 保存整个当前组件并核对 XML。没有完整 Agent 撤销；失败不自动回滚。
    """
    return _editing_call("set_list_item_resources", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_container_settings() -> dict[str, Any]:
    """读取当前根组件的四边 margin、min/max Width/Height、hitTestSourceId、customData 与 remark（FairyGUI 根组件自定义数据统一存储在 XML remark 属性，运行时对应 baseUserData），另返回当前尺寸与视口。0 表示未设置尺寸限制。"""
    return _client.call("get_container_settings")


@mcp.tool()
def fgui_set_container_settings(settings: dict[str, Any], save: bool = False) -> dict[str, Any]:
    """编辑当前根定义：margin={left?,right?,top?,bottom?} 为整数边距，minWidth/maxWidth/minHeight/maxHeight 为非负整数（0 不限制），customData/remark 为字符串（空串清除；根节点统一写入 XML remark 属性即运行时 baseUserData，两者同传须一致）。

    hitTestSourceId 引用直属 Image/非空 Graph，空串清除；命中区域、mask 与 opaque 独立，不改对象 touchable。
    省略字段保持，非法 min/max 写前拒绝；默认不保存，save=true 保存整个组件并回读，无完整结构撤销。
    """
    return _client.call("set_container_settings", {"settings": settings, "save": save})


@mcp.tool()
def fgui_get_scroll_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取当前根（object_path='root'）或直属原生 List 的滚动/分页设置；0.17.0 插件还返回 scrollBarMargin、clipSoftness 及横/竖滚动条和 header/footer 资源。"""
    return _editing_call("get_scroll_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_scroll_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 overflow、scroll、scrollBarDisplay、scrollBarFlags、pageMode、pageControllerName；分页位保留其他滚动标志。

    0.17.0 新增 scrollBarMargin={left?,right?,top?,bottom?}、clipSoftness={x?,y?}（整数），hzScrollBarRes/vtScrollBarRes（ScrollBar 组件 URL）、headerRes/footerRes（组件 URL），空串清除引用。
    新增非零边距/资源须处于明确 scroll 模式，柔化需要 hidden/scroll 裁剪；不会隐式开启滚动或切换方向。pageControllerName 仅绑定已启用滚动的直属 List 的父控制器。
    默认不保存；保存核对整个组件。非 scroll 模式原生不持久化 scrollBarDisplay/flags/pageMode，响应 inactiveScrollFields 明确列出。
    """
    return _editing_call("set_scroll_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_group_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取分组高级模式、布局、间距和主格设置。成员归属另用 get_group。"""
    return _editing_call("get_group_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_group_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 advanced、layout(none/hz/vt)、lineGap/columnGap、excludeInvisibles、autoSizeDisabled、hasMainGrid、mainGridIndex。索引按当前组成员从 0 开始；默认不保存。"""
    return _editing_call("set_group_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_input_settings(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属 InputText 的提示文字、长度、字符限制、密码和键盘类型。"""
    return _editing_call("get_input_settings", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_input_settings(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 promptText（空串清除）、maxLength（0 不限制）、restrict、password、keyboardType（Editor 枚举整数）。仅 InputText，默认不保存。"""
    return _editing_call("set_input_settings", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_get_mask_settings() -> dict[str, Any]:
    """读取当前根组件的 maskId 和 reversedMask；空 ID 表示没有遮罩。"""
    return _client.call("get_mask_settings", {})


@mcp.tool()
def fgui_set_mask_settings(settings: dict[str, Any], save: bool = False) -> dict[str, Any]:
    """设置当前根组件 maskId（直属对象 ID，空串清除）和 reversedMask。清除时重置反向标志；save=true 保存整个组件并核对完整 XML。"""
    return _client.call("set_mask_settings", {"settings": settings, "save": save})


@mcp.tool()
def fgui_get_group(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取直属对象所属 groupId。"""
    return _editing_call("get_group", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_group(group_id: str, object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置同层分组，空 group_id 解除分组；拒绝跨层引用和循环分组，默认不保存。"""
    return _editing_call("set_group", object_id, object_path, object_name, groupId=group_id, save=save)


@mcp.tool()
def fgui_get_relations(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取布局关系、百分比标志、继承只读状态和可用关系类型。"""
    return _editing_call("get_relations", object_id, object_path, object_name)


@mcp.tool()
def fgui_add_relation(relation_type: str, relation_target_id: str = "parent", use_percent: bool = False, object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """添加或更新单条关系，如 Center_Center、Bottom_Bottom、Width；目标为 parent 或同层对象 ID。拒绝循环和继承只读关系。"""
    return _editing_call("add_relation", object_id, object_path, object_name, relationType=relation_type, relationTargetId=relation_target_id, usePercent=use_percent, save=save)


@mcp.tool()
def fgui_remove_relation(relation_type: str, relation_target_id: str = "parent", object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """删除指定目标的单条关系，保留同目标其余关系，默认不保存。"""
    return _editing_call("remove_relation", object_id, object_path, object_name, relationType=relation_type, relationTargetId=relation_target_id, save=save)


@mcp.tool()
def fgui_get_loader(object_id: str | None = None, object_path: str | None = None, object_name: str | None = None) -> dict[str, Any]:
    """读取 Loader 或 Loader3D 的 fill、对齐、自动尺寸和缩小约束（Loader3D 不含 useResize）。"""
    return _editing_call("get_loader", object_id, object_path, object_name)


@mcp.tool()
def fgui_set_loader(settings: dict[str, Any], object_id: str | None = None, object_path: str | None = None, object_name: str | None = None, save: bool = False) -> dict[str, Any]:
    """设置 Loader 或 Loader3D 的 fill、align/vAlign、autoSize、shrinkOnly（二维 Loader 另支持 useResize）；不修改资源引用，默认不保存。"""
    return _editing_call("set_loader", object_id, object_path, object_name, settings=settings, save=save)


@mcp.tool()
def fgui_insert_object(
    url: str,
    x: float = 0,
    y: float = 0,
    name: str | None = None,
    insert_index: int | None = None,
    fix_spine: bool = True,
) -> dict[str, Any]:
    """插入已有资源，不保存组件；Spine 默认先修复并保存资源包，可用 fix_spine=false 跳过。

    结构操作不能由 Agent 属性事务栈撤销；资源修复保存不受组件保存控制。
    """
    params: dict[str, Any] = {"url": url, "x": x, "y": y, "fixSpine": fix_spine}
    if name:
        params["name"] = name
    if insert_index is not None:
        params["insertIndex"] = insert_index
    return _client.call("insert_object", params)


@mcp.tool()
def fgui_remove_object(
    object_id: str | None = None,
    object_path: str | None = None,
    object_name: str | None = None,
) -> dict[str, Any]:
    """删除非根对象但不保存；需要可靠回退时使用 fgui_discard_document。"""
    return _client.call("remove_object", {"target": _target(object_id, object_path, object_name)})


@mcp.tool()
def fgui_undo() -> dict[str, Any]:
    """优先撤销 Agent 属性事务；事务栈为空时回退到 FairyGUI 原生撤销。"""
    return _client.call("undo")


@mcp.tool()
def fgui_redo() -> dict[str, Any]:
    """优先重做 Agent 属性事务；事务栈为空时回退到 FairyGUI 原生重做。"""
    return _client.call("redo")


@mcp.tool()
def fgui_save_document() -> dict[str, Any]:
    """显式保存当前 FairyGUI 文档，并清空 Agent 属性事务栈。"""
    return _client.call("save_document")


@mcp.tool()
def fgui_save_all() -> dict[str, Any]:
    """显式保存所有 FairyGUI 文档、已打开包和工程，并清空 Agent 属性事务栈。"""
    return _client.call("save_all")


@mcp.tool()
def fgui_get_publish_settings(package_name: str | None = None) -> dict[str, Any]:
    """读取工程发布目录、格式、图集、代码生成和包级覆盖设置。发布前应先调用。"""
    params: dict[str, Any] = {}
    if package_name:
        params["packageName"] = package_name
    return _client.call("get_publish_settings", params)


@mcp.tool()
def fgui_publish(
    scope: Literal["active", "packages", "all"] = "active",
    package_names: list[str] | None = None,
    branch: str | None = None,
    save_before_publish: bool = True,
    publish_desc_only: bool = False,
    timeout_seconds: float = 120,
) -> dict[str, Any]:
    """按工程发布设置导出 FairyGUI 包。默认发布当前文档所属包并先保存；可选择指定包或全部包。"""
    if timeout_seconds <= 0 or timeout_seconds > 1800:
        raise ValueError("timeout_seconds 必须在 0 到 1800 之间")
    params: dict[str, Any] = {
        "scope": scope,
        "saveBeforePublish": save_before_publish,
        "publishDescOnly": publish_desc_only,
    }
    if package_names is not None:
        params["packageNames"] = package_names
    if branch is not None:
        params["branch"] = branch
    return _client.call("publish", params, timeout=timeout_seconds)


@mcp.tool()
def fgui_discard_document() -> dict[str, Any]:
    """放弃当前文档全部未保存修改并重新加载磁盘版本。"""
    return _client.call("discard_document")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=f"FairyGUI Agent Bridge MCP {__version__}")
    parser.add_argument("--project", help=".fairy 文件、FairyGUI 工程目录或仓库目录")
    parser.add_argument("--editor", help="FairyGUI Editor .app 或可执行文件路径")
    parser.add_argument("--timeout", type=float, default=10.0, help="桥接命令超时秒数")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    configure_runtime(project=args.project, editor=args.editor, timeout=args.timeout)
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
