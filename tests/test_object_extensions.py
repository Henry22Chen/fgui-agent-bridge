"""v0.21.1 对象创建/转换与控制器页面备注的 MCP、CLI、能力协商、批量与 Host Harness 测试。"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fairygui_agent import mcp_server as m
from fairygui_agent.bridge_client import BridgeClient, BridgeError
from fairygui_agent.cli import build_parser
from fairygui_agent.performance import validate_batch

ROOT = Path(__file__).resolve().parents[1]


class ObjectExtensionSurfaceTests(unittest.TestCase):
    def test_mcp_parameter_mapping_for_loader3d_remarks_and_convert(self) -> None:
        with patch.object(m, "_client", Mock()) as client:
            m.fgui_create_object("loader3d", name="SpineFrame", x=0, y=0, width=256, height=256, save=True)
            client.call.assert_called_with(
                "create_object",
                {"objectType": "loader3d", "name": "SpineFrame", "x": 0, "y": 0, "width": 256, "height": 256, "save": True},
            )

            m.fgui_create_controller("ResType", page_names=["Default", "Spine"], page_remarks=["图片或组件", "Spine 动画"], save=True)
            client.call.assert_called_with(
                "create_controller",
                {"name": "ResType", "pages": ["Default", "Spine"], "pageRemarks": ["图片或组件", "Spine 动画"], "save": True},
            )

            m.fgui_add_controller_page("ResType", "Extra", remark="扩展页", save=False)
            client.call.assert_called_with(
                "add_controller_page",
                {"controllerName": "ResType", "name": "Extra", "remark": "扩展页", "save": False},
            )

            m.fgui_set_controller_properties("ResType", {"alias": "资源类型", "pageRemarks": {"0": "默认"}}, save=True)
            client.call.assert_called_with(
                "set_controller_properties",
                {"controllerName": "ResType", "settings": {"alias": "资源类型", "pageRemarks": {"0": "默认"}}, "save": True},
            )

            m.fgui_convert_object(object_id="n17_lk0z", target_resource_url="ui://a75smy6pgdkqmzz1au", preserve_size=True, save=True)
            client.call.assert_called_with(
                "convert_object",
                {"target": {"id": "n17_lk0z"}, "targetResourceURL": "ui://a75smy6pgdkqmzz1au", "preserveSize": True, "save": True},
            )

            m.fgui_convert_object(object_name="Slot", target_type="loader3d", preserve_size=False)
            client.call.assert_called_with(
                "convert_object",
                {"target": {"name": "Slot"}, "targetType": "loader3d", "preserveSize": False, "save": False},
            )

        with self.assertRaisesRegex(ValueError, "target_resource_url"):
            m.fgui_convert_object(object_id="n1")
        with self.assertRaisesRegex(ValueError, "target_resource_url"):
            m.fgui_convert_object(object_id="n1", target_resource_url="ui://pkg/item", target_type="loader")

    def test_legacy_plugin_rejects_new_capabilities_in_direct_and_batch_calls(self) -> None:
        client = BridgeClient.__new__(BridgeClient)
        client.project_context = lambda: SimpleNamespace(queue_root=ROOT)
        client.ensure_ready = lambda: {
            "capabilities": [
                "create_object",
                "create_controller",
                "add_controller_page",
                "set_controller_properties",
                "apply_batch",
            ]
        }
        operations = [
            {"action": "create_object", "params": {"objectType": "loader3d"}},
            {"action": "create_object", "params": {"objectType": "Loader3D"}},
            {"action": "create_controller", "params": {"name": "ResType", "pages": ["A"], "pageRemarks": ["默认"]}},
            {"action": "add_controller_page", "params": {"controllerName": "ResType", "name": "B", "remark": "次页"}},
            {"action": "set_controller_properties", "params": {"controllerName": "ResType", "settings": {"pageRemarks": {"0": "默认"}}}},
            {"action": "convert_object", "params": {"target": {"id": "n1"}, "targetType": "loader3d"}},
        ]
        for op in operations:
            with self.subTest(op=op):
                with self.assertRaisesRegex(BridgeError, "0.21.1"):
                    client.call_raw(op["action"], op["params"])
                with self.assertRaisesRegex(BridgeError, "0.21.1"):
                    client.call_raw("apply_batch", {"operations": [op]})

    def test_cli_and_batch_whitelist(self) -> None:
        parser = build_parser()
        self.assertEqual(parser.parse_args(["create-object", "loader3d", "--name", "Spine"]).object_type, "loader3d")
        ctrl = parser.parse_args(["create-controller", "ResType", "--pages", "Default", "Spine", "--page-remark", "图", "--page-remark", "动"])
        self.assertEqual(ctrl.page_remarks, ["图", "动"])
        added = parser.parse_args(["add-controller-page", "ResType", "Extra", "--remark", "补充"])
        self.assertEqual(added.remark, "补充")
        conv1 = parser.parse_args(["convert-object", "--id", "n1", "--target-resource-url", "ui://pkg/frame", "--save"])
        self.assertEqual(conv1.target_resource_url, "ui://pkg/frame")
        self.assertTrue(conv1.save)
        conv2 = parser.parse_args(["convert-object", "--name", "Slot", "--target-type", "loader3d", "--no-preserve-size"])
        self.assertEqual(conv2.target_type, "loader3d")
        self.assertTrue(conv2.no_preserve_size)

        validate_batch(
            [
                {"action": "create_object", "params": {"objectType": "loader3d", "name": "SpineSlot"}, "ref": "sp"},
                {"action": "create_controller", "params": {"name": "ResType", "pages": ["Default", "Spine"], "pageRemarks": ["图", "动"]}},
                {"action": "add_controller_page", "params": {"controllerName": "ResType", "name": "Extra", "remark": "补充"}},
                {"action": "convert_object", "params": {"target": {"id": "$sp"}, "targetResourceURL": "ui://pkg/frame", "preserveSize": True}},
            ],
            "v0211-batch-ok",
        )
        with self.assertRaises(ValueError):
            validate_batch(
                [{"action": "convert_object", "params": {"target": {"id": "n1"}, "targetType": "loader", "save": True}}],
                "v0211-batch-no-save",
            )

    def test_host_harness_passes(self) -> None:
        completed = subprocess.run(
            ["node", str(ROOT / "tests/object_extension_host_harness.cjs")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)


if __name__ == "__main__":
    unittest.main()
