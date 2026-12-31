"""v0.21.4 资源克隆（copy_resource）的 MCP、CLI、能力协商、批量限制与 Host Harness 测试。"""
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


class ResourceCopySurfaceTests(unittest.TestCase):
    def test_mcp_parameter_mapping_and_validation(self) -> None:
        with patch.object(m, "_client", Mock()) as client:
            m.fgui_copy_resource(
                url="ui://srcpkg01cmpA",
                target_package="TargetPkg",
            )
            client.call.assert_called_with(
                "copy_resource",
                {
                    "url": "ui://srcpkg01cmpA",
                    "targetPackage": "TargetPkg",
                    "createFolders": True,
                    "conflictPolicy": "error",
                    "dependencyMode": "same_package_unexported",
                    "save": True,
                },
                timeout=120,
            )

            m.fgui_copy_resource(
                package_name="SourcePkg",
                item_name="HeroCard",
                target_package="TargetPkg",
                target_folder="/Cloned/",
                target_name="EventHeroCard",
                create_folders=False,
                conflict_policy="auto_rename",
                dependency_mode="same_package",
                exported=False,
                save=False,
                timeout_seconds=90,
            )
            client.call.assert_called_with(
                "copy_resource",
                {
                    "packageName": "SourcePkg",
                    "itemName": "HeroCard",
                    "targetPackage": "TargetPkg",
                    "targetFolder": "/Cloned/",
                    "targetName": "EventHeroCard",
                    "createFolders": False,
                    "conflictPolicy": "auto_rename",
                    "dependencyMode": "same_package",
                    "exported": False,
                    "save": False,
                },
                timeout=90,
            )

        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            m.fgui_copy_resource(url="ui://srcpkg01cmpA", timeout_seconds=0)
        with self.assertRaisesRegex(ValueError, "url"):
            m.fgui_copy_resource(url="ui://srcpkg01cmpA", package_name="SourcePkg", item_name="HeroCard")
        with self.assertRaisesRegex(ValueError, "package_name"):
            m.fgui_copy_resource()

    def test_legacy_plugin_rejects_copy_resource(self) -> None:
        client = BridgeClient.__new__(BridgeClient)
        client.project_context = lambda: SimpleNamespace(queue_root=ROOT)
        client.ensure_ready = lambda: {
            "capabilities": ["create_component", "move_resource", "create_package"]
        }
        with self.assertRaisesRegex(BridgeError, "0.21.4"):
            client.call_raw("copy_resource", {"url": "ui://srcpkg01cmpA", "targetPackage": "TargetPkg"})

    def test_cli_parsing_and_batch_exclusion(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args(["copy-resource", "--url", "ui://srcpkg01cmpA", "--target-package", "TargetPkg"])
        self.assertEqual(default_args.command, "copy-resource")
        self.assertEqual(default_args.url, "ui://srcpkg01cmpA")
        self.assertEqual(default_args.target_package, "TargetPkg")
        self.assertIsNone(default_args.target_folder)
        self.assertIsNone(default_args.target_name)
        self.assertEqual(default_args.conflict_policy, "error")
        self.assertEqual(default_args.dependency_mode, "same_package_unexported")
        self.assertIsNone(default_args.exported_flag)
        self.assertFalse(default_args.no_save)

        full_args = parser.parse_args([
            "copy-resource",
            "--package-name",
            "SourcePkg",
            "--item-id",
            "cmpA",
            "--target-package",
            "TargetPkg",
            "--target-folder",
            "/Cloned/",
            "--target-name",
            "EventHeroCard",
            "--conflict",
            "auto_rename",
            "--dependency-mode",
            "selection",
            "--not-exported",
            "--no-create-folders",
            "--no-save",
        ])
        self.assertEqual(full_args.target_folder, "/Cloned/")
        self.assertEqual(full_args.target_name, "EventHeroCard")
        self.assertEqual(full_args.conflict_policy, "auto_rename")
        self.assertEqual(full_args.dependency_mode, "selection")
        self.assertIs(full_args.exported_flag, False)
        self.assertTrue(full_args.no_create_folders)
        self.assertTrue(full_args.no_save)

        # 包级资源克隆禁止进入单文档 apply_batch 白名单
        with self.assertRaises(ValueError):
            validate_batch(
                [{"action": "copy_resource", "params": {"url": "ui://srcpkg01cmpA", "targetPackage": "TargetPkg"}}],
                "v0214-batch-disallow-copy",
            )

    def test_host_harness_passes(self) -> None:
        completed = subprocess.run(
            ["node", str(ROOT / "tests/resource_copy_host_harness.cjs")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)


if __name__ == "__main__":
    unittest.main()
