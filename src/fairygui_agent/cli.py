"""FairyGUI Agent Bridge 命令行入口。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from .bridge_client import BridgeClient, BridgeError
from .editor_launcher import EditorLauncher
from .project_locator import ProjectLocator
from .performance import validate_batch, validate_operation_key


def load_json_value(value: str) -> Any:
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return value


def target_from_args(args: argparse.Namespace) -> dict[str, str]:
    if getattr(args, "target_path", None):
        return {"path": args.target_path}
    if getattr(args, "target_id", None):
        return {"id": args.target_id}
    if getattr(args, "target_name", None):
        return {"name": args.target_name}
    raise ValueError("必须通过 --path、--id 或 --name 指定对象")


def print_result(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _add_target_arguments(parser: argparse.ArgumentParser, required: bool = True) -> None:
    target_group = parser.add_mutually_exclusive_group(required=required)
    target_group.add_argument("--path", dest="target_path")
    target_group.add_argument("--id", dest="target_id")
    target_group.add_argument("--name", dest="target_name")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="通过本地队列操作 FairyGUI Editor")
    parser.add_argument("--project", help=".fairy 文件、FairyGUI 工程目录或仓库目录")
    parser.add_argument("--editor", help="FairyGUI Editor .app 或可执行文件路径")
    parser.add_argument("--timeout", type=float, default=10.0, help="命令超时秒数")
    subparsers = parser.add_subparsers(dest="command", required=True)

    subparsers.add_parser("status", help="读取本地桥接心跳，不主动唤醒编辑器")
    subparsers.add_parser("ping", help="测试桥接连接")
    subparsers.add_parser("project", help="读取当前工程")
    subparsers.add_parser("packages", help="列出所有包")

    create_package_parser = subparsers.add_parser(
        "create-package",
        help="在当前 FairyGUI 工程中创建新包，默认保存并回读 package.xml",
    )
    create_package_parser.add_argument("package_name", help="新包名称")
    create_package_parser.add_argument(
        "--conflict",
        dest="conflict_policy",
        choices=("error", "reuse", "auto_rename"),
        default="error",
    )
    create_package_parser.add_argument("--no-save", action="store_true", help="创建后不立即保存包与工程")

    items_parser = subparsers.add_parser("items", help="列出包内资源")
    items_parser.add_argument("package_name")
    items_parser.add_argument("--type", dest="item_type")

    open_parser = subparsers.add_parser("open", help="打开组件文档")
    open_parser.add_argument("package_name")
    open_parser.add_argument("item_name")

    create_component_parser = subparsers.add_parser("create-component", help="新建组件文档")
    create_component_parser.add_argument("package_name")
    create_component_parser.add_argument("component_name")
    create_component_parser.add_argument("--width", type=float, default=800)
    create_component_parser.add_argument("--height", type=float, default=600)
    create_component_parser.add_argument("--folder", dest="folder_path", default="")
    create_component_parser.add_argument("--extension", dest="extension_id")
    create_component_parser.add_argument("--not-exported", action="store_true")
    create_component_parser.add_argument("--auto-rename", action="store_true")
    create_component_parser.add_argument("--no-create-folders", action="store_true")
    create_component_parser.add_argument("--no-open", action="store_true")

    move_resource_parser = subparsers.add_parser(
        "move-resource",
        help="移动包内资源（同包目录整理或跨包迁移），默认保存包登记并回读校验",
    )
    move_resource_parser.add_argument("target_folder", help='目标包内目录，包根目录传 "/" 或空串')
    move_resource_parser.add_argument("--url", help="源资源 ui:// URL（与 --package-name 互斥）")
    move_resource_parser.add_argument("--package-name", help="源资源所属包名")
    move_selector = move_resource_parser.add_mutually_exclusive_group()
    move_selector.add_argument("--item-name", help="源资源名称（配合 --package-name）")
    move_selector.add_argument("--item-path", help="源资源包内路径（配合 --package-name）")
    move_selector.add_argument("--item-id", help="源资源 ID（配合 --package-name）")
    move_resource_parser.add_argument("--target-package", help="可选：跨包移动时的目标包名")
    move_resource_parser.add_argument("--no-create-folders", action="store_true")
    move_resource_parser.add_argument(
        "--conflict",
        dest="conflict_policy",
        choices=("error", "auto_rename", "skip", "replace"),
        default="error",
    )
    move_resource_parser.add_argument(
        "--dependency-mode",
        choices=("selection", "same_package_unexported", "same_package"),
        default="selection",
    )
    move_resource_parser.add_argument("--no-save", action="store_true", help="移动后不立即保存包登记")
    move_resource_parser.add_argument("--move-timeout", type=float, default=120.0)

    copy_resource_parser = subparsers.add_parser(
        "copy-resource",
        help="克隆包内组件或资源（同包复制或跨包克隆），保留源资源与既有引用",
    )
    copy_resource_parser.add_argument("--url", help="源资源 ui:// URL（与 --package-name 互斥）")
    copy_resource_parser.add_argument("--package-name", help="源资源所属包名")
    copy_selector = copy_resource_parser.add_mutually_exclusive_group()
    copy_selector.add_argument("--item-name", help="源资源名称（配合 --package-name）")
    copy_selector.add_argument("--item-path", help="源资源包内路径（配合 --package-name）")
    copy_selector.add_argument("--item-id", help="源资源 ID（配合 --package-name）")
    copy_resource_parser.add_argument("--target-package", help="可选：跨包克隆时的目标包名")
    copy_resource_parser.add_argument("--target-folder", help='可选：目标包内目录，包根目录传 "/" 或空串')
    copy_resource_parser.add_argument("--target-name", help="可选：克隆后的主资源名称")
    copy_resource_parser.add_argument("--no-create-folders", action="store_true")
    copy_resource_parser.add_argument(
        "--conflict",
        dest="conflict_policy",
        choices=("error", "auto_rename", "skip", "replace"),
        default="error",
    )
    copy_resource_parser.add_argument(
        "--dependency-mode",
        choices=("selection", "same_package_unexported", "same_package"),
        default="same_package_unexported",
    )
    copy_export = copy_resource_parser.add_mutually_exclusive_group()
    copy_export.add_argument("--exported", dest="exported_flag", action="store_const", const=True, help="强制设置主克隆资源为导出")
    copy_export.add_argument("--not-exported", dest="exported_flag", action="store_const", const=False, help="强制设置主克隆资源为不导出")
    copy_resource_parser.add_argument("--no-save", action="store_true", help="克隆后不立即保存包登记")
    copy_resource_parser.add_argument("--copy-timeout", type=float, default=120.0)

    import_image_parser = subparsers.add_parser("import-image", help="从本地路径导入图片")
    import_image_parser.add_argument("package_name")
    import_image_parser.add_argument("source_path")
    import_image_parser.add_argument("--folder", dest="folder_path", default="")
    import_image_parser.add_argument("--name", dest="resource_name")
    import_image_parser.add_argument(
        "--conflict",
        dest="conflict_policy",
        choices=("error", "auto_rename", "replace"),
        default="error",
    )
    import_image_parser.add_argument("--not-exported", action="store_true")
    import_image_parser.add_argument("--no-create-folders", action="store_true")
    import_image_parser.add_argument("--import-timeout", type=float, default=120.0)

    import_font_parser = subparsers.add_parser("import-font", help="从本地路径导入字体")
    import_font_parser.add_argument("package_name")
    import_font_parser.add_argument("source_path")
    import_font_parser.add_argument("--folder", dest="folder_path", default="")
    import_font_parser.add_argument("--name", dest="resource_name")
    import_font_parser.add_argument(
        "--conflict",
        dest="conflict_policy",
        choices=("error", "auto_rename", "replace"),
        default="error",
    )
    import_font_parser.add_argument("--not-exported", action="store_true")
    import_font_parser.add_argument("--no-create-folders", action="store_true")
    import_font_parser.add_argument("--import-timeout", type=float, default=120.0)

    create_button_parser = subparsers.add_parser("create-button", help="创建标准 FairyGUI Button 组件")
    create_button_parser.add_argument("package_name")
    create_button_parser.add_argument("button_name")
    create_button_parser.add_argument("--width", type=float, default=160)
    create_button_parser.add_argument("--height", type=float, default=60)
    create_button_parser.add_argument("--folder", dest="folder_path", default="")
    create_button_parser.add_argument("--mode", choices=("common", "check", "radio"), default="common")
    create_button_parser.add_argument(
        "--image",
        dest="image_urls",
        action="append",
        help="按 up/down/over/selectedOver/disabled/selectedDisabled 顺序重复传入 ui:// 图片；空状态传空字符串",
    )
    create_button_parser.add_argument("--no-text", action="store_true")
    create_button_parser.add_argument("--no-icon", action="store_true")
    create_button_parser.add_argument("--no-relations", action="store_true")
    create_button_parser.add_argument("--as-list-item", action="store_true")
    create_button_parser.add_argument("--not-exported", action="store_true")
    create_button_parser.add_argument("--auto-rename", action="store_true")
    create_button_parser.add_argument("--no-create-folders", action="store_true")
    create_button_parser.add_argument("--no-open", action="store_true")
    create_button_parser.add_argument("--extension", dest="extension_id")

    import_sound_parser = subparsers.add_parser("import-sound", help="从本地路径导入声音")
    import_sound_parser.add_argument("package_name")
    import_sound_parser.add_argument("source_path")
    import_sound_parser.add_argument("--folder", dest="folder_path", default="")
    import_sound_parser.add_argument("--name", dest="resource_name")
    import_sound_parser.add_argument("--conflict", dest="conflict_policy", choices=("error", "auto_rename", "replace"), default="error")
    import_sound_parser.add_argument("--not-exported", action="store_true")
    import_sound_parser.add_argument("--no-create-folders", action="store_true")
    import_sound_parser.add_argument("--import-timeout", type=float, default=120.0)

    import_spine_parser = subparsers.add_parser("import-spine", help="从本地路径导入 Spine（.skel/.skel.bytes/.json + atlas + PNG）")
    import_spine_parser.add_argument("package_name")
    import_spine_parser.add_argument("source_path")
    import_spine_parser.add_argument("--atlas", dest="atlas_path", help="显式指定 .atlas.txt/.atlas 路径，默认同目录同名")
    import_spine_parser.add_argument("--texture", dest="texture_paths", action="append", help="显式指定 PNG 路径（多页可重复传入），默认按 atlas 自动解析")
    import_spine_parser.add_argument("--folder", dest="folder_path", default="")
    import_spine_parser.add_argument("--name", dest="resource_name")
    import_spine_parser.add_argument("--conflict", dest="conflict_policy", choices=("error", "auto_rename", "replace"), default="error")
    import_spine_parser.add_argument("--not-exported", action="store_true")
    import_spine_parser.add_argument("--no-create-folders", action="store_true")
    import_spine_parser.add_argument("--no-fix-spine", action="store_true", help="导入后不自动重算包围盒与锚点")
    import_spine_parser.add_argument("--no-save", action="store_true", help="导入后不立即保存 package.xml")
    import_spine_parser.add_argument("--import-timeout", type=float, default=120.0)

    reload_package_parser = subparsers.add_parser("reload-package", help="刷新 Editor 内存中的包资源列表")
    reload_package_parser.add_argument("--package", dest="package_name", help="目标包名；省略时刷新并汇总全工程")
    reload_package_parser.add_argument("--package-id", dest="package_id", help="目标包 ID")
    reload_package_parser.add_argument("--keep-assets", action="store_true", help="刷新前不卸载包内已加载资源缓存")
    reload_package_parser.add_argument("--reload-timeout", type=float, default=15.0)

    create_movieclip_parser = subparsers.add_parser("create-movieclip", help="用有序图片序列创建 MovieClip")
    create_movieclip_parser.add_argument("package_name")
    create_movieclip_parser.add_argument("movieclip_name")
    create_movieclip_parser.add_argument("--frame", dest="frame_paths", action="append", required=True, help="按播放顺序重复传入绝对图片路径")
    create_movieclip_parser.add_argument("--folder", dest="folder_path", default="")
    create_movieclip_parser.add_argument("--fps", type=int, default=12)
    create_movieclip_parser.add_argument("--repeat-delay", type=int, default=0)
    create_movieclip_parser.add_argument("--swing", action="store_true")
    create_movieclip_parser.add_argument("--frame-delays", help="JSON 数组，每帧延迟")
    create_movieclip_parser.add_argument("--conflict", dest="conflict_policy", choices=("error", "auto_rename", "replace"), default="error")
    create_movieclip_parser.add_argument("--not-exported", action="store_true")
    create_movieclip_parser.add_argument("--no-create-folders", action="store_true")
    create_movieclip_parser.add_argument("--animation-timeout", type=float, default=120.0)

    get_movieclip_parser = subparsers.add_parser("get-movieclip", help="读取 MovieClip 设置")
    get_movieclip_parser.add_argument("url", help="MovieClip ui:// URL")
    update_movieclip_parser = subparsers.add_parser("update-movieclip", help="更新 MovieClip 设置或图片序列")
    update_movieclip_parser.add_argument("url", help="MovieClip ui:// URL")
    update_movieclip_parser.add_argument("--frame", dest="frame_paths", action="append", help="按播放顺序替换全部帧")
    update_movieclip_parser.add_argument("--fps", type=int)
    update_movieclip_parser.add_argument("--speed", type=float)
    update_movieclip_parser.add_argument("--repeat-delay", type=int)
    update_movieclip_parser.add_argument("--swing", action="store_const", const=True, default=None)
    update_movieclip_parser.add_argument("--no-swing", dest="swing", action="store_const", const=False)
    update_movieclip_parser.add_argument("--frame-delays", help="JSON 数组，每帧延迟")
    update_movieclip_parser.add_argument("--exported", action="store_const", const=True, default=None)
    update_movieclip_parser.add_argument("--not-exported", dest="exported", action="store_const", const=False)
    update_movieclip_parser.add_argument("--animation-timeout", type=float, default=120.0)
    remove_movieclip_parser = subparsers.add_parser("remove-movieclip", help="删除 MovieClip 包资源")
    remove_movieclip_parser.add_argument("url", help="MovieClip ui:// URL")
    remove_movieclip_parser.add_argument("--force", action="store_true", help="确认不可逆删除")

    subparsers.add_parser("transitions", help="列出当前组件的全部 Transition")
    get_transition_parser = subparsers.add_parser("get-transition", help="读取当前组件的一个 Transition")
    get_transition_parser.add_argument("name")
    upsert_transition_parser = subparsers.add_parser("upsert-transition", help="声明式创建或替换 Transition")
    upsert_transition_parser.add_argument("definition", help="Transition JSON 对象")
    remove_transition_parser = subparsers.add_parser("remove-transition", help="删除当前组件的 Transition")
    remove_transition_parser.add_argument("name")
    add_transition_item_parser = subparsers.add_parser("add-transition-item", help="向 Transition 添加关键帧")
    add_transition_item_parser.add_argument("name")
    add_transition_item_parser.add_argument("item", help="Transition item JSON 对象")
    update_transition_item_parser = subparsers.add_parser("update-transition-item", help="更新指定 Transition 关键帧")
    update_transition_item_parser.add_argument("name")
    update_transition_item_parser.add_argument("item_index", type=int)
    update_transition_item_parser.add_argument("item", help="Transition item JSON 对象")
    remove_transition_item_parser = subparsers.add_parser("remove-transition-item", help="删除指定 Transition 关键帧")
    remove_transition_item_parser.add_argument("name")
    remove_transition_item_parser.add_argument("item_index", type=int)

    preview_transition_parser = subparsers.add_parser("preview-transition", help="预览当前组件的 Transition，不保存")
    preview_transition_parser.add_argument("operation", choices=("play", "pause", "stop", "seek", "next", "previous", "status"))
    preview_transition_parser.add_argument("name")
    preview_transition_parser.add_argument("--document-url")
    preview_transition_parser.add_argument("--frame", type=int)
    preview_transition_parser.add_argument("--times", type=int)
    preview_transition_parser.add_argument("--delay", type=float)
    preview_transition_parser.add_argument("--start-frame", type=int)
    preview_transition_parser.add_argument("--end-frame", type=int)
    preview_movieclip_parser = subparsers.add_parser("preview-movieclip", help="预览当前组件中的 MovieClip，不保存")
    preview_movieclip_parser.add_argument("operation", choices=("play", "pause", "stop", "seek", "next", "previous", "status"))
    _add_target_arguments(preview_movieclip_parser)
    preview_movieclip_parser.add_argument("--frame", type=int)

    subparsers.add_parser("active", help="读取当前文档")
    for command in ("get-controller-references", "rename-controller", "remove-controller", "remove-controller-page", "reorder-controller-pages", "reorder-controller-actions"):
        lifecycle = subparsers.add_parser(command, help="控制器生命周期；先读引用影响，默认拒绝引用/不保存")
        lifecycle.add_argument("controller_name")
        if command == "rename-controller":
            lifecycle.add_argument("name")
        if command in ("get-controller-references", "remove-controller-page"):
            lifecycle.add_argument("--page-id", required=command == "remove-controller-page")
        if command == "remove-controller-page":
            lifecycle.add_argument("--replacement-page-id")
        if command in ("rename-controller", "remove-controller", "remove-controller-page"):
            lifecycle.add_argument("--reference-policy", choices=("reject", "local"), default="reject")
        if command.startswith("reorder-"):
            lifecycle.add_argument("order", help="最终完整顺序 JSON 数组；页面 ID 或原联动索引")
        if command != "get-controller-references":
            lifecycle.add_argument("--save", action="store_true")
    subparsers.add_parser("controllers", help="读取当前文档控制器、页面和当前页")
    for command in ("get-controller-actions", "upsert-controller-action", "remove-controller-action"):
        action_parser = subparsers.add_parser(command, help="读取/编辑控制器联动，默认不保存")
        action_parser.add_argument("controller_name")
        if command == "upsert-controller-action":
            action_parser.add_argument("action_config", help="完整 Action JSON：type=change_page/play_transition")
            action_parser.add_argument("--action-index", type=int, help="省略为追加；提供时替换该索引")
        if command == "remove-controller-action":
            action_parser.add_argument("action_index", type=int)
        if command != "get-controller-actions":
            action_parser.add_argument("--save", action="store_true")
    gear_get = subparsers.add_parser("get-gears", help="读取直属子对象的 Gear 配置")
    _add_target_arguments(gear_get)
    gear_set = subparsers.add_parser("set-gear", help="完整替换一个 Gear，保留其它 Gear，默认不保存")
    _add_target_arguments(gear_set)
    gear_set.add_argument("gear_type", choices=["display", "text", "icon", "xy", "size", "color", "look", "animation", "font_size", "display2"])
    gear_set.add_argument("controller_name")
    gear_set.add_argument("config", help="JSON：defaultValue/pageValues 或 display 的 visiblePageIds（空数组代表全显示）")
    gear_set.add_argument("--save", action="store_true")
    gear_remove = subparsers.add_parser("remove-gear", help="删除整个 Gear 并解绑，保留当前普通显示值")
    _add_target_arguments(gear_remove)
    gear_remove.add_argument("gear_type", choices=["display", "text", "icon", "xy", "size", "color", "look", "animation", "font_size", "display2"])
    gear_remove.add_argument("--save", action="store_true")
    controller_create = subparsers.add_parser("create-controller", help="创建控制器，默认不保存")
    controller_create.add_argument("name")
    controller_create.add_argument("--pages", nargs="*", default=[], help="初始页面名称，省略创建空控制器")
    controller_create.add_argument("--page-remark", action="append", dest="page_remarks", help="按顺序对应初始页面的备注，可重复传入")
    controller_create.add_argument("--save", action="store_true")
    for command in ("add-controller-page", "rename-controller-page", "set-controller-page"):
        controller_parser = subparsers.add_parser(command, help="编辑控制器页面，默认不保存")
        controller_parser.add_argument("controller_name")
        if command != "set-controller-page":
            controller_parser.add_argument("name", help="新页面名称")
        if command == "add-controller-page":
            controller_parser.add_argument("--remark", help="新页面备注")
        if command != "add-controller-page":
            selector = controller_parser.add_mutually_exclusive_group(required=True)
            selector.add_argument("--page-id")
            selector.add_argument("--page-name")
            selector.add_argument("--page-index", type=int)
        controller_parser.add_argument("--save", action="store_true")

    tree_parser = subparsers.add_parser("tree", help="读取当前组件对象树")
    tree_parser.add_argument("--max-depth", type=int, default=12)

    select_parser = subparsers.add_parser("select", help="选择对象")
    _add_target_arguments(select_parser)

    set_parser = subparsers.add_parser("set", help="修改对象属性")
    _add_target_arguments(set_parser)
    set_parser.add_argument("property")
    set_parser.add_argument("value", help="支持 JSON 值，例如 12、true、\"文本\"")

    resource_parser = subparsers.add_parser("replace-object-resource", help="替换对象资源引用")
    _add_target_arguments(resource_parser)
    resource_parser.add_argument("resource_url")
    resource_parser.add_argument("--expected-type", default="", choices=("", "image", "component"))
    resource_parser.add_argument("--no-preserve-size", action="store_true", help="不额外恢复尺寸，遵循 Editor 原生替换行为")
    resource_parser.add_argument("--state")
    resource_parser.add_argument("--save", action="store_true")
    resource_parser.add_argument("--no-verify", action="store_true")

    convert_parser = subparsers.add_parser("convert-object", help="就地转换直属显示对象类型，保留 ID、层级与外层属性")
    _add_target_arguments(convert_parser)
    convert_target = convert_parser.add_mutually_exclusive_group(required=True)
    convert_target.add_argument("--target-resource-url", help="转为 ui:// component 或 image 资源实例")
    convert_target.add_argument("--target-type", choices=("loader", "loader3d"), help="转为原生 loader 或 loader3d")
    convert_parser.add_argument("--no-preserve-size", action="store_true", help="不额外恢复尺寸，遵循 Editor 原生转换行为")
    convert_parser.add_argument("--save", action="store_true")

    text_get_parser = subparsers.add_parser("get-text-style", help="读取文本样式")
    _add_target_arguments(text_get_parser)
    loader_get = subparsers.add_parser("get-loader3d", help="读取 Loader3D 和 Spine 动画/皮肤")
    _add_target_arguments(loader_get)
    loader_get.add_argument("--no-asset-info", action="store_true")
    loader_set = subparsers.add_parser("set-loader3d", help="修改当前文档直属 Loader3D，不支持 Agent undo")
    _add_target_arguments(loader_set)
    loader_set.add_argument("fields", help='JSON 字段对象：url、animationName、skinName、playing、loop、frame')
    loader_set.add_argument("--save", action="store_true")
    loader_set.add_argument("--skip-name-validation", action="store_true")
    loader_set.add_argument("--no-fix-spine", action="store_true", help="绑定时不修复/保存 Spine 资源包")
    spine_fix = subparsers.add_parser("fix-spine-anchor", help="独立重算包内 Spine（4.0~4.2 .skel 或 .json）包围盒与锚点并保存资源包")
    spine_fix.add_argument("url")
    capture = subparsers.add_parser("capture-document", help="截图返回文件元数据；缺图要求人工验证，不回滚")
    capture.add_argument("--scale", type=float, default=1)
    capture.add_argument("--expected-document-url")
    text_set_parser = subparsers.add_parser("set-text-style", help="设置文本样式")
    _add_target_arguments(text_set_parser)
    text_set_parser.add_argument("style", help="文本样式 JSON 对象")
    text_set_parser.add_argument("--save", action="store_true")
    verify_parser = subparsers.add_parser("verify-document", help="验证当前文档")
    verify_parser.add_argument("--max-depth", type=int, default=12)
    verify_parser.add_argument("--path")
    verify_parser.add_argument("--id")
    verify_parser.add_argument("--name")
    verify_parser.add_argument("--expected", help="预期属性 JSON 对象；必须指定目标")
    verify_parser.add_argument("--editor-only", action="store_true", help="只比对 Editor，不读取 XML")
    verify_parser.add_argument("--include-tree", action="store_true", help="验证预期字段时同时返回对象树")

    insert_parser = subparsers.add_parser("insert", help="插入已有 FairyGUI 资源")
    insert_parser.add_argument("url", help="资源 URL，例如 ui://packageIditemId")
    insert_parser.add_argument("--x", type=float, default=0)
    insert_parser.add_argument("--y", type=float, default=0)
    insert_parser.add_argument("--name")
    insert_parser.add_argument("--index", type=int, dest="insert_index")
    insert_parser.add_argument("--no-fix-spine", action="store_true", help="插入时不修复/保存 Spine 资源包")

    remove_parser = subparsers.add_parser("remove", help="删除对象；保存前可用 discard 放弃修改")
    _add_target_arguments(remove_parser)

    subparsers.add_parser("save", help="保存当前文档")
    subparsers.add_parser("discard", help="放弃当前文档未保存的修改")
    subparsers.add_parser("save-all", help="保存全部文档、已打开包和工程")
    publish_settings_parser = subparsers.add_parser("publish-settings", help="读取工程和包级发布设置")
    publish_settings_parser.add_argument("package_name", nargs="?")
    publish_parser = subparsers.add_parser("publish", help="按 FairyGUI 工程发布设置导出资源")
    publish_parser.add_argument(
        "--scope",
        choices=("active", "packages", "all"),
        default="active",
        help="发布当前文档所属包、指定包或全部包",
    )
    publish_parser.add_argument("--package", dest="package_names", action="append")
    publish_parser.add_argument("--branch")
    publish_parser.add_argument("--no-save", action="store_true", help="发布前不自动保存文档和工程")
    publish_parser.add_argument("--desc-only", action="store_true", help="仅发布描述文件")
    publish_parser.add_argument("--publish-timeout", type=float, default=120.0)
    subparsers.add_parser("history", help="读取 Agent 与原生撤销状态")
    subparsers.add_parser("undo", help="撤销")
    subparsers.add_parser("redo", help="重做")

    update_parser = subparsers.add_parser("update", help="从源仓库拉取最新代码并同步插件与 Skill 到工程")
    update_parser.add_argument(
        "--pull",
        action="store_true",
        help="在同步前从 Git 源仓库执行 git pull --ff-only 并更新依赖",
    )
    update_parser.add_argument("--skill-root", help="可选：安装 Skill 的目标仓库根目录")
    update_parser.add_argument("--apply", action="store_true", help="实际写入；省略时仅输出预览")

    for command in ("get-image-settings", "set-image-settings"):
        p = subparsers.add_parser(command, help="读取/修改图片资源九宫格及缩放；保存作用于整个包")
        p.add_argument("url")
        if command.startswith("set-"):
            p.add_argument("settings", help="JSON 设置对象")
            p.add_argument("--save", action="store_true")
    native = subparsers.add_parser("create-object", help="在当前组件创建原生节点，默认不保存")
    native.add_argument("object_type", choices=["text", "richtext", "inputtext", "loader", "loader3d", "list", "group", "graph"])
    native.add_argument("--name")
    for flag, default in (("x", 0), ("y", 0), ("width", 100), ("height", 30)):
        native.add_argument("--" + flag, type=float, default=default)
    native.add_argument("--insert-index", type=int)
    native.add_argument("--group-member-ids", help="JSON 对象 ID 数组；保存分组时必填")
    native.add_argument("--save", action="store_true")
    subparsers.add_parser("get-child-order", help="读取完整直属对象顺序、ID 和分组")
    order = subparsers.add_parser("reorder-objects", help="按完整 JSON ID 清单重排直属对象")
    order.add_argument("ordered_ids")
    order.add_argument("--save", action="store_true")
    duplicate = subparsers.add_parser("duplicate-objects", help="复制直属对象或组，不经过系统剪贴板")
    duplicate.add_argument("targets", help="JSON 定位数组，每项仅 id/path/name")
    duplicate.add_argument("--offset-x", type=float, default=0)
    duplicate.add_argument("--offset-y", type=float, default=0)
    duplicate.add_argument("--naming-policy", choices=("auto_rename", "error"), default="auto_rename")
    duplicate.add_argument("--external-references", choices=("reject", "preserve"), default="reject")
    duplicate.add_argument("--names", help="JSON 源 ID 到新名称")
    duplicate.add_argument("--refs", help="JSON 源 ID 到返回别名")
    duplicate.add_argument("--save", action="store_true")
    for command in ("get-button-settings", "set-button-settings", "get-button-state-resources", "set-button-state-resources", "get-progress-settings", "set-progress-settings", "get-slider-settings", "set-slider-settings", "get-combo-settings", "set-combo-settings"):
        p = subparsers.add_parser(command, help="扩展控件定义/实例设置或按钮六态图；省略目标为当前定义")
        if command.endswith("settings"):
            _add_target_arguments(p, required=False)
        if command.startswith("set-"):
            p.add_argument("settings", help="JSON 设置补丁；省略保持，明确空串清除")
            p.add_argument("--save", action="store_true")
    for command in ("set-properties", "get-button-binding", "set-button-binding", "get-list-settings", "set-list-settings", "get-list-item-resources", "set-list-item-resources", "get-scroll-settings", "set-scroll-settings", "get-group", "set-group", "get-graph-settings", "set-graph-settings", "get-image-display", "set-image-display", "get-filter-settings", "set-filter-settings", "get-group-settings", "set-group-settings", "get-input-settings", "set-input-settings", "get-mask-settings", "set-mask-settings", "get-container-settings", "set-container-settings", "get-relations", "add-relation", "remove-relation", "get-loader", "set-loader"):
        p = subparsers.add_parser(command, help="读取/编辑当前文档直属对象，默认不保存")
        if command not in ("get-mask-settings", "set-mask-settings", "get-container-settings", "set-container-settings"):
            _add_target_arguments(p)
        if command.startswith("set-"):
            help_text = "JSON：defaultItem、最终有序 items（sourceIndex 保留原项；可改 url/标题/图标/properties/树 level）" if command == "set-list-item-resources" else "分组 ID（空串解除）或 JSON 设置"
            if command == "set-list-settings": help_text = "JSON 列表布局/选择与树设置：selectionController、treeViewEnabled、indent、clickToExpand 等"
            p.add_argument("group_id" if command == "set-group" else "settings", help=help_text)
        if command in ("add-relation", "remove-relation"):
            p.add_argument("relation_type")
            p.add_argument("--relation-target-id", default="parent")
            if command == "add-relation": p.add_argument("--use-percent", action="store_true")
        if not command.startswith("get-"): p.add_argument("--save", action="store_true")

    for command in ("get-component-instance", "set-component-instance-controller", "set-component-instance-property",
                    "get-component-properties", "upsert-component-property", "remove-component-property", "set-controller-properties"):
        p = subparsers.add_parser(command, help="组件实例覆盖值或当前根组件属性定义，默认不保存")
        if "instance" in command:
            _add_target_arguments(p)
        if command in ("set-component-instance-controller", "set-controller-properties"):
            p.add_argument("controller_name")
        if command == "set-component-instance-controller":
            selector = p.add_mutually_exclusive_group(required=True)
            selector.add_argument("--page-id")
            selector.add_argument("--page-name")
            selector.add_argument("--page-index", type=int)
        if command in ("set-component-instance-property", "upsert-component-property", "remove-component-property"):
            p.add_argument("child_path", help="实例内部/组件定义中的点分元件路径")
            p.add_argument("property_id", type=int, choices=(0, 1), help="0=文本，1=图标")
        if command == "set-component-instance-property":
            p.add_argument("value", help="原始字符串；允许空串，不作为 JSON 解析")
        if command == "upsert-component-property":
            p.add_argument("--label")
        if command == "set-controller-properties":
            p.add_argument("settings", help='JSON 对象，例如 {"exported":true,"alias":"状态","pageRemarks":{"0":"默认"}}')
        if not command.startswith("get-"):
            p.add_argument("--save", action="store_true")

    call_parser = subparsers.add_parser("call", help="调试用：调用原始 action")
    call_parser.add_argument("action")
    call_parser.add_argument("--params", default="{}", help="JSON 对象")
    batch = subparsers.add_parser("apply-batch", help="一条请求执行 JSON 文件中的批量计划")
    batch.add_argument("plan_file")
    batch.add_argument("--dry-run", action="store_true")
    batch.add_argument("--save", action="store_true")
    batch.add_argument("--verbose", action="store_true")
    result = subparsers.add_parser("get-batch-result", help="查询批量回执，unknown 不代表未执行")
    result.add_argument("document_url")
    result.add_argument("operation_key")
    result.add_argument("--verbose", action="store_true")
    query = subparsers.add_parser("get-objects", help="按对象/字段批量读取及取得 revision")
    query.add_argument("document_url")
    query.add_argument("targets", help='JSON 数组，例如 [{"id":"n1"}]')
    query.add_argument("--fields", help='JSON 字段数组，例如 ["x","y"]')
    capture = subparsers.add_parser("capture-states", help="一次请求截取多个状态，输出原图路径；不保存")
    capture.add_argument("document_url")
    capture.add_argument("states", help="JSON 状态数组")
    capture.add_argument("--scale", type=float, default=0.5)
    begin = subparsers.add_parser("begin-external-edit", help="干净文档的 XML 编辑交接，不保存")
    begin.add_argument("document_url")
    finish = subparsers.add_parser("finish-external-edit", help="内存快照未变时重载外部 XML")
    finish.add_argument("document_url")
    finish.add_argument("token")
    finish.add_argument("--allow-unchanged-dirty", action="store_true")
    diagnostics = subparsers.add_parser("diagnostics", help="当前 CLI 进程的计时记录；不连接 Editor")
    diagnostics.add_argument("--limit", type=int, default=20)
    return parser


def main() -> int:
    args = build_parser().parse_args()
    locator = ProjectLocator(args.project)
    client = BridgeClient(locator, EditorLauncher(args.editor), timeout=args.timeout)

    try:
        if args.command == "status":
            print_result(client.describe_status())
            return 0
        if args.command == "diagnostics":
            print_result(client.diagnostics(args.limit))
            return 0

        if args.command == "update":
            context = locator.resolve()
            repo_root = Path(__file__).resolve().parents[2]
            if str(repo_root) not in sys.path:
                sys.path.insert(0, str(repo_root))
            try:
                from scripts.sync_to_project import perform_sync
            except ImportError:
                import importlib.util

                sync_script = repo_root / "scripts" / "sync_to_project.py"
                if not sync_script.is_file():
                    raise RuntimeError(f"未找到同步脚本：{sync_script}")
                spec = importlib.util.spec_from_file_location("sync_to_project", sync_script)
                if spec is None or spec.loader is None:
                    raise RuntimeError(f"无法加载同步脚本：{sync_script}")
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
                perform_sync = mod.perform_sync

            perform_sync(
                project_value=str(context.project_file),
                skill_root_value=args.skill_root,
                apply=args.apply,
                pull=args.pull,
                repo_root=repo_root,
            )
            return 0

        action = args.command
        params: dict[str, Any] = {}
        command_timeout = args.timeout

        if args.command == "apply-batch":
            params = json.loads(Path(args.plan_file).read_text(encoding="utf-8"))
            if not isinstance(params, dict) or set(params) - {"documentUrl", "expectedRevision", "operationKey", "operations", "save", "dryRun", "verbose"}:
                raise ValueError("plan_file 必须是批量计划对象，包含文档、revision、操作键及 operations")
            validate_batch(params.get("operations"), params.get("operationKey"))
            for key, flag in (("dryRun", args.dry_run), ("save", args.save), ("verbose", args.verbose)):
                if type(params.get(key, False)) is not bool:
                    raise ValueError(f"{key} 必须是布尔值")
                params[key] = params.get(key, False) or flag
            action, command_timeout = "apply_batch", max(args.timeout, 60)
        elif args.command == "get-batch-result":
            validate_operation_key(args.operation_key)
            action = "get_batch_result"
            params = {"documentUrl": args.document_url, "operationKey": args.operation_key, "verbose": args.verbose}
        elif args.command == "get-objects":
            action = "get_objects"
            params = {"documentUrl": args.document_url, "targets": json.loads(args.targets)}
            if args.fields is not None:
                params["fields"] = json.loads(args.fields)
        elif args.command == "capture-states":
            action, command_timeout = "capture_states", max(args.timeout, 60)
            params = {"documentUrl": args.document_url, "states": json.loads(args.states), "scale": args.scale}
        elif args.command == "begin-external-edit":
            action = "begin_external_edit"
            params = {"documentUrl": args.document_url}
        elif args.command == "finish-external-edit":
            action = "finish_external_edit"
            params = {"documentUrl": args.document_url, "token": args.token, "allowUnchangedDirty": args.allow_unchanged_dirty}
        elif args.command == "project":
            action = "get_project"
        elif args.command == "packages":
            action = "list_packages"
        elif args.command == "items":
            action = "list_items"
            params = {"packageName": args.package_name}
            if args.item_type:
                params["type"] = args.item_type
        elif args.command == "open":
            action = "open_document"
            params = {"packageName": args.package_name, "itemName": args.item_name}
        elif args.command == "create-package":
            action = "create_package"
            params = {
                "packageName": args.package_name,
                "conflictPolicy": args.conflict_policy,
                "save": not args.no_save,
            }
        elif args.command == "create-component":
            action = "create_component"
            params = {
                "packageName": args.package_name,
                "componentName": args.component_name,
                "width": args.width,
                "height": args.height,
                "folderPath": args.folder_path,
                "exported": not args.not_exported,
                "autoRename": args.auto_rename,
                "createFolders": not args.no_create_folders,
                "openAfterCreate": not args.no_open,
            }
            if args.extension_id:
                params["extensionId"] = args.extension_id
        elif args.command == "move-resource":
            action = "move_resource"
            if args.move_timeout <= 0 or args.move_timeout > 1800:
                raise ValueError("--move-timeout 必须在 0 到 1800 之间")
            if args.url and args.url.strip():
                if args.package_name or args.item_name or args.item_path or args.item_id:
                    raise ValueError("--url 不能与 --package-name/--item-name/--item-path/--item-id 同时提供")
                target_fields: dict[str, Any] = {"url": args.url.strip()}
            else:
                if not args.package_name or not args.package_name.strip():
                    raise ValueError("必须提供 --url，或 --package-name 与 --item-name/--item-path/--item-id")
                choices = [("itemName", args.item_name), ("itemPath", args.item_path), ("itemId", args.item_id)]
                selected = [(key, value.strip()) for key, value in choices if value and value.strip()]
                if len(selected) != 1:
                    raise ValueError("使用 --package-name 时，--item-name、--item-path、--item-id 必须且只能提供一个")
                key, value = selected[0]
                target_fields = {"packageName": args.package_name.strip(), key: value}
            params = {
                **target_fields,
                "targetFolder": args.target_folder,
                "createFolders": not args.no_create_folders,
                "conflictPolicy": args.conflict_policy,
                "dependencyMode": args.dependency_mode,
                "save": not args.no_save,
            }
            if args.target_package and args.target_package.strip():
                params["targetPackage"] = args.target_package.strip()
            command_timeout = args.move_timeout
        elif args.command == "copy-resource":
            action = "copy_resource"
            if args.copy_timeout <= 0 or args.copy_timeout > 1800:
                raise ValueError("--copy-timeout 必须在 0 到 1800 之间")
            if args.url and args.url.strip():
                if args.package_name or args.item_name or args.item_path or args.item_id:
                    raise ValueError("--url 不能与 --package-name/--item-name/--item-path/--item-id 同时提供")
                target_fields = {"url": args.url.strip()}
            else:
                if not args.package_name or not args.package_name.strip():
                    raise ValueError("必须提供 --url，或 --package-name 与 --item-name/--item-path/--item-id")
                choices = [("itemName", args.item_name), ("itemPath", args.item_path), ("itemId", args.item_id)]
                selected = [(key, value.strip()) for key, value in choices if value and value.strip()]
                if len(selected) != 1:
                    raise ValueError("使用 --package-name 时，--item-name、--item-path、--item-id 必须且只能提供一个")
                key, value = selected[0]
                target_fields = {"packageName": args.package_name.strip(), key: value}
            params = {
                **target_fields,
                "createFolders": not args.no_create_folders,
                "conflictPolicy": args.conflict_policy,
                "dependencyMode": args.dependency_mode,
                "save": not args.no_save,
            }
            if args.target_package and args.target_package.strip():
                params["targetPackage"] = args.target_package.strip()
            if args.target_folder is not None:
                params["targetFolder"] = args.target_folder
            if args.target_name is not None:
                params["targetName"] = args.target_name
            if args.exported_flag is not None:
                params["exported"] = args.exported_flag
            command_timeout = args.copy_timeout
        elif args.command == "import-image":
            action = "import_image"
            source_path = str(Path(args.source_path).expanduser().resolve())
            params = {
                "packageName": args.package_name,
                "sourcePath": source_path,
                "folderPath": args.folder_path,
                "conflictPolicy": args.conflict_policy,
                "exported": not args.not_exported,
                "createFolders": not args.no_create_folders,
            }
            if args.resource_name:
                params["resourceName"] = args.resource_name
            command_timeout = args.import_timeout
        elif args.command == "import-font":
            action = "import_font"
            source_path = str(Path(args.source_path).expanduser().resolve())
            params = {
                "packageName": args.package_name,
                "sourcePath": source_path,
                "folderPath": args.folder_path,
                "conflictPolicy": args.conflict_policy,
                "exported": not args.not_exported,
                "createFolders": not args.no_create_folders,
            }
            if args.resource_name:
                params["resourceName"] = args.resource_name
            command_timeout = args.import_timeout
        elif args.command == "create-button":
            action = "create_button"
            params = {
                "packageName": args.package_name,
                "buttonName": args.button_name,
                "width": args.width,
                "height": args.height,
                "folderPath": args.folder_path,
                "mode": args.mode,
                "imageUrls": args.image_urls or [],
                "createText": not args.no_text,
                "createIcon": not args.no_icon,
                "createRelations": not args.no_relations,
                "asListItem": args.as_list_item,
                "exported": not args.not_exported,
                "autoRename": args.auto_rename,
                "createFolders": not args.no_create_folders,
                "openAfterCreate": not args.no_open,
            }
            if args.extension_id:
                params["extensionId"] = args.extension_id
        elif args.command == "import-sound":
            action = "import_sound"
            params = {
                "packageName": args.package_name,
                "sourcePath": str(Path(args.source_path).expanduser().resolve()),
                "folderPath": args.folder_path,
                "conflictPolicy": args.conflict_policy,
                "exported": not args.not_exported,
                "createFolders": not args.no_create_folders,
            }
            if args.resource_name:
                params["resourceName"] = args.resource_name
            command_timeout = args.import_timeout
        elif args.command == "import-spine":
            action = "import_spine"
            params = {
                "packageName": args.package_name,
                "sourcePath": str(Path(args.source_path).expanduser().resolve()),
                "folderPath": args.folder_path,
                "conflictPolicy": args.conflict_policy,
                "exported": not args.not_exported,
                "createFolders": not args.no_create_folders,
                "fixSpine": not args.no_fix_spine,
                "save": not args.no_save,
            }
            if args.atlas_path:
                params["atlasPath"] = str(Path(args.atlas_path).expanduser().resolve())
            if args.texture_paths:
                params["texturePaths"] = [str(Path(path).expanduser().resolve()) for path in args.texture_paths]
            if args.resource_name:
                params["resourceName"] = args.resource_name
            command_timeout = args.import_timeout
        elif args.command == "reload-package":
            action = "reload_package"
            params = {
                "unloadAssets": not args.keep_assets,
                "timeoutMs": int(min(60000, max(500, args.reload_timeout * 1000))),
            }
            if args.package_name:
                params["packageName"] = args.package_name
            if args.package_id:
                params["packageId"] = args.package_id
            command_timeout = args.reload_timeout + 5
        elif args.command == "create-movieclip":
            action = "create_movieclip"
            params = {
                "packageName": args.package_name,
                "movieClipName": args.movieclip_name,
                "framePaths": [str(Path(path).expanduser().resolve()) for path in args.frame_paths],
                "folderPath": args.folder_path,
                "fps": args.fps,
                "repeatDelay": args.repeat_delay,
                "swing": args.swing,
                "conflictPolicy": args.conflict_policy,
                "exported": not args.not_exported,
                "createFolders": not args.no_create_folders,
            }
            if args.frame_delays:
                params["frameDelays"] = json.loads(args.frame_delays)
            command_timeout = args.animation_timeout
        elif args.command == "get-movieclip":
            action = "get_movieclip"
            params = {"url": args.url}
        elif args.command == "update-movieclip":
            action = "update_movieclip"
            params = {"url": args.url}
            if args.frame_paths:
                params["framePaths"] = [str(Path(path).expanduser().resolve()) for path in args.frame_paths]
            for key, value in (("fps", args.fps), ("speed", args.speed), ("repeatDelay", args.repeat_delay), ("swing", args.swing), ("exported", args.exported)):
                if value is not None:
                    params[key] = value
            if args.frame_delays:
                params["frameDelays"] = json.loads(args.frame_delays)
            command_timeout = args.animation_timeout
        elif args.command == "remove-movieclip":
            action = "remove_movieclip"
            params = {"url": args.url, "force": args.force}
        elif args.command == "transitions":
            action = "list_transitions"
        elif args.command == "get-transition":
            action = "get_transition"
            params = {"name": args.name}
        elif args.command == "upsert-transition":
            action = "upsert_transition"
            definition = json.loads(args.definition)
            if not isinstance(definition, dict):
                raise ValueError("definition 必须是 JSON 对象")
            params = {"transition": definition}
        elif args.command == "remove-transition":
            action = "remove_transition"
            params = {"name": args.name}
        elif args.command == "add-transition-item":
            action = "add_transition_item"
            item = json.loads(args.item)
            if not isinstance(item, dict):
                raise ValueError("item 必须是 JSON 对象")
            params = {"name": args.name, "item": item}
        elif args.command == "update-transition-item":
            action = "update_transition_item"
            item = json.loads(args.item)
            if not isinstance(item, dict):
                raise ValueError("item 必须是 JSON 对象")
            params = {"name": args.name, "itemIndex": args.item_index, "item": item}
        elif args.command == "remove-transition-item":
            action = "remove_transition_item"
            params = {"name": args.name, "itemIndex": args.item_index}
        elif args.command == "preview-transition":
            action = "preview_animation"
            params = {"kind": "transition", "operation": args.operation, "target": {"name": args.name}}
            if args.document_url:
                params["target"]["documentUrl"] = args.document_url
            for key, value in (("frame", args.frame), ("times", args.times), ("delay", args.delay), ("startFrame", args.start_frame), ("endFrame", args.end_frame)):
                if value is not None:
                    params[key] = value
        elif args.command == "preview-movieclip":
            action = "preview_animation"
            params = {"kind": "movieclip", "operation": args.operation, "target": target_from_args(args)}
            if args.frame is not None:
                params["frame"] = args.frame
        elif args.command == "active":
            action = "get_active_document"
        elif args.command in ("get-component-instance", "set-component-instance-controller", "set-component-instance-property",
                              "get-component-properties", "upsert-component-property", "remove-component-property", "set-controller-properties"):
            action = args.command.replace("-", "_")
            if "instance" in args.command:
                params["target"] = target_from_args(args)
            if not args.command.startswith("get-"):
                params["save"] = args.save
            if args.command in ("set-component-instance-controller", "set-controller-properties"):
                params["controllerName"] = args.controller_name
            if args.command == "set-component-instance-controller":
                for key, value in (("pageId", args.page_id), ("pageName", args.page_name), ("pageIndex", args.page_index)):
                    if value is not None:
                        params[key] = value
            if args.command in ("set-component-instance-property", "upsert-component-property", "remove-component-property"):
                params.update(childPath=args.child_path, propertyId=args.property_id)
            if args.command == "set-component-instance-property":
                params["value"] = args.value
            if args.command == "upsert-component-property" and args.label is not None:
                params["label"] = args.label
            if args.command == "set-controller-properties":
                params["settings"] = load_json_value(args.settings)
        elif args.command in ("get-controller-references", "rename-controller", "remove-controller", "remove-controller-page", "reorder-controller-pages", "reorder-controller-actions"):
            action = args.command.replace("-", "_")
            params = {"controllerName": args.controller_name}
            if args.command != "get-controller-references":
                params["save"] = args.save
            for key, attr in (("name", "name"), ("pageId", "page_id"), ("replacementPageId", "replacement_page_id"), ("referencePolicy", "reference_policy")):
                if getattr(args, attr, None) is not None:
                    params[key] = getattr(args, attr)
            if args.command.startswith("reorder-"):
                params["orderedPageIds" if args.command.endswith("pages") else "orderedIndices"] = load_json_value(args.order)
        elif args.command == "controllers":
            action = "get_controllers"
        elif args.command in ("get-controller-actions", "upsert-controller-action", "remove-controller-action"):
            action = args.command.replace("-", "_")
            params = {"controllerName": args.controller_name}
            if args.command != "get-controller-actions":
                params["save"] = args.save
                if args.action_index is not None:
                    params["actionIndex"] = args.action_index
            if args.command == "upsert-controller-action":
                params["action"] = load_json_value(args.action_config)
        elif args.command == "get-gears":
            action = "get_gears"
            params = {"target": target_from_args(args)}
        elif args.command == "set-gear":
            action = "set_gear"
            config = load_json_value(args.config)
            if not isinstance(config, dict) or set(config) - {"defaultValue", "pageValues", "visiblePageIds", "positionsInPercent", "tween", "condition"}:
                raise ValueError("config 仅支持 defaultValue/pageValues/visiblePageIds/positionsInPercent/tween/condition")
            params = {**config, "target": target_from_args(args), "gearType": args.gear_type, "controllerName": args.controller_name, "save": args.save}
        elif args.command == "remove-gear":
            action = "remove_gear"
            params = {"target": target_from_args(args), "gearType": args.gear_type, "save": args.save}
        elif args.command == "create-controller":
            action = "create_controller"
            params = {"name": args.name, "pages": args.pages, "save": args.save}
            if args.page_remarks is not None:
                params["pageRemarks"] = args.page_remarks
        elif args.command in ("add-controller-page", "rename-controller-page", "set-controller-page"):
            action = args.command.replace("-", "_")
            params = {"controllerName": args.controller_name, "save": args.save}
            if args.command != "set-controller-page":
                params["name"] = args.name
            if args.command == "add-controller-page" and args.remark is not None:
                params["remark"] = args.remark
            for key, value in (("pageId", getattr(args, "page_id", None)), ("pageName", getattr(args, "page_name", None)), ("pageIndex", getattr(args, "page_index", None))):
                if value is not None:
                    params[key] = value
        elif args.command == "tree":
            action = "get_tree"
            params = {"maxDepth": args.max_depth}
        elif args.command == "select":
            action = "select_object"
            params = {"target": target_from_args(args)}
        elif args.command == "replace-object-resource":
            action = "replace_object_resource"
            params = {"target": target_from_args(args), "resourceURL": args.resource_url, "expectedType": args.expected_type, "verify": not args.no_verify, "save": args.save, "preserveSize": not args.no_preserve_size}
            if args.state: params["state"] = args.state
        elif args.command == "convert-object":
            action = "convert_object"
            params = {"target": target_from_args(args), "preserveSize": not args.no_preserve_size, "save": args.save}
            if args.target_resource_url:
                params["targetResourceURL"] = args.target_resource_url
            if args.target_type:
                params["targetType"] = args.target_type
        elif args.command == "get-text-style":
            action = "get_text_style"
            params = {"target": target_from_args(args)}
        elif args.command in ("get-child-order", "reorder-objects", "duplicate-objects"):
            action = args.command.replace("-", "_")
            params = {}
            if args.command == "reorder-objects":
                params = {"orderedIds": load_json_value(args.ordered_ids), "save": args.save}
            elif args.command == "duplicate-objects":
                params = {"targets": load_json_value(args.targets), "offset": {"x": args.offset_x, "y": args.offset_y}, "namingPolicy": args.naming_policy,
                          "externalReferences": args.external_references, "save": args.save}
                if args.names is not None: params['names'] = load_json_value(args.names)
                if args.refs is not None: params['refs'] = load_json_value(args.refs)
        elif args.command in ("get-button-settings", "set-button-settings", "get-button-state-resources", "set-button-state-resources", "get-progress-settings", "set-progress-settings", "get-slider-settings", "set-slider-settings", "get-combo-settings", "set-combo-settings"):
            action = args.command.replace("-", "_")
            params = {}
            if args.command.endswith("settings"):
                params["target"] = target_from_args(args) if any(getattr(args, k, None) for k in ("target_id", "target_path", "target_name")) else {"path": "root"}
            if args.command.startswith("set-"):
                params.update(settings=load_json_value(args.settings), save=args.save)
        elif args.command in ("get-image-settings", "set-image-settings", "create-object", "set-properties", "get-button-binding", "set-button-binding", "get-list-settings", "set-list-settings", "get-list-item-resources", "set-list-item-resources", "get-scroll-settings", "set-scroll-settings", "get-group", "set-group", "get-graph-settings", "set-graph-settings", "get-image-display", "set-image-display", "get-filter-settings", "set-filter-settings", "get-group-settings", "set-group-settings", "get-input-settings", "set-input-settings", "get-mask-settings", "set-mask-settings", "get-container-settings", "set-container-settings", "get-relations", "add-relation", "remove-relation", "get-loader", "set-loader"):
            action = args.command.replace("-", "_")
            if args.command == "create-object":
                params = {"objectType": args.object_type, "x": args.x, "y": args.y, "width": args.width, "height": args.height, "save": args.save}
                if args.name is not None: params["name"] = args.name
                if args.insert_index is not None: params["insertIndex"] = args.insert_index
                if args.group_member_ids is not None: params["groupMemberIds"] = load_json_value(args.group_member_ids)
            elif args.command in ("get-mask-settings", "set-mask-settings", "get-container-settings", "set-container-settings"):
                params = {}
            elif "image-settings" in args.command:
                params = {"url": args.url}
            else:
                params = {"target": target_from_args(args)}
            if args.command.startswith("set-"):
                params["save"] = args.save
                if args.command == "set-group": params["groupId"] = args.group_id
                else: params["properties" if args.command == "set-properties" else "settings"] = load_json_value(args.settings)
            elif args.command in ("add-relation", "remove-relation"):
                params.update(relationType=args.relation_type, relationTargetId=args.relation_target_id, save=args.save)
                if args.command == "add-relation": params["usePercent"] = args.use_percent
        elif args.command == "get-loader3d":
            action = "get_loader3d"
            params = {"target": target_from_args(args), "includeAssetInfo": not args.no_asset_info}
            command_timeout = 12
        elif args.command == "set-loader3d":
            action = "set_loader3d"
            fields = load_json_value(args.fields)
            if not isinstance(fields, dict) or set(fields) - {"url", "animationName", "skinName", "playing", "loop", "frame"}:
                raise ValueError("fields 必须是 Loader3D 字段对象")
            params = {**fields, "target": target_from_args(args), "save": args.save, "skipNameValidation": args.skip_name_validation, "fixSpine": not args.no_fix_spine}
            command_timeout = 12
        elif args.command == "fix-spine-anchor":
            action = "fix_spine_anchor"
            params = {"url": args.url}
        elif args.command == "capture-document":
            action = "capture_document"
            params = {"scale": args.scale, "expectedDocumentUrl": args.expected_document_url}
            command_timeout = 20
        elif args.command == "set-text-style":
            action = "set_text_style"
            params = {"target": target_from_args(args), "style": load_json_value(args.style), "save": args.save, "verify": True}
        elif args.command == "verify-document":
            action = "verify_document"
            params = {"maxDepth": args.max_depth, "readXml": not args.editor_only}
            if args.include_tree:
                params["includeTree"] = True
            if args.expected is not None:
                if not any((args.path, args.id, args.name)):
                    raise ValueError("--expected 必须指定目标")
                params["expected"] = load_json_value(args.expected)
            target = {k: v for k, v in (("path", args.path), ("id", args.id), ("name", args.name)) if v}
            if len(target) > 1: raise ValueError("verify-document 的 target 参数只能提供一个")
            if target: params["target"] = target
        elif args.command == "set":
            action = "set_property"
            params = {
                "target": target_from_args(args),
                "property": args.property,
                "value": load_json_value(args.value),
            }
        elif args.command == "insert":
            action = "insert_object"
            params = {"url": args.url, "x": args.x, "y": args.y, "fixSpine": not args.no_fix_spine}
            if args.name:
                params["name"] = args.name
            if args.insert_index is not None:
                params["insertIndex"] = args.insert_index
        elif args.command == "remove":
            action = "remove_object"
            params = {"target": target_from_args(args)}
        elif args.command == "save":
            action = "save_document"
        elif args.command == "discard":
            action = "discard_document"
        elif args.command == "save-all":
            action = "save_all"
        elif args.command == "publish-settings":
            action = "get_publish_settings"
            if args.package_name:
                params["packageName"] = args.package_name
        elif args.command == "publish":
            action = "publish"
            params = {
                "scope": args.scope,
                "saveBeforePublish": not args.no_save,
                "publishDescOnly": args.desc_only,
            }
            if args.package_names:
                params["packageNames"] = args.package_names
            if args.branch is not None:
                params["branch"] = args.branch
            command_timeout = args.publish_timeout
        elif args.command == "history":
            action = "get_history"
        elif args.command == "call":
            action = args.action
            decoded = json.loads(args.params)
            if not isinstance(decoded, dict):
                raise ValueError("--params 必须是 JSON 对象")
            params = decoded

        response = client.call_raw(action, params, timeout=command_timeout)
        print_result(response)
        if action == "apply_batch" and response.get("result", {}).get("status") not in {"succeeded", "preflight"}:
            return 1
        return 0 if response.get("ok") else 1
    except (BridgeError, OSError, TimeoutError, ValueError, json.JSONDecodeError) as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
