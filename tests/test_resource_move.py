"""v0.21.2 通用资源移动（move_resource）的 MCP、CLI、能力协商、批量限制与 Host Harness 测试。"""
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


class ResourceMoveSurfaceTests(unittest.TestCase):
    def test_mcp_parameter_mapping_and_validation(self) -> None:
        with patch.object(m, "_client", Mock()) as client:
            m.fgui_move_resource(
                target_folder="Icons/Avatar",
                url="ui://pkgAimg01",
            )
            client.call.assert_called_with(
                "move_resource",
                {
                    "url": "ui://pkgAimg01",
                    "targetFolder": "Icons/Avatar",
                    "createFolders": True,
                    "conflictPolicy": "error",
                    "dependencyMode": "selection",
                    "save": True,
                },
                timeout=120,
            )

            m.fgui_move_resource(
                target_folder="/Migrated/",
                package_name="MainPkg",
                item_id="cmp01",
                target_package="TargetPkg",
                create_folders=False,
                conflict_policy="auto_rename",
                dependency_mode="same_package_unexported",
                save=False,
                timeout_seconds=60,
            )
            client.call.assert_called_with(
                "move_resource",
                {
                    "packageName": "MainPkg",
                    "itemId": "cmp01",
                    "targetFolder": "/Migrated/",
                    "targetPackage": "TargetPkg",
                    "createFolders": False,
                    "conflictPolicy": "auto_rename",
                    "dependencyMode": "same_package_unexported",
                    "save": False,
                },
                timeout=60,
            )

        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            m.fgui_move_resource(target_folder="/", url="ui://pkgAimg01", timeout_seconds=0)
        with self.assertRaisesRegex(ValueError, "url"):
            m.fgui_move_resource(target_folder="/", url="ui://pkgAimg01", package_name="MainPkg", item_name="Hero")
        with self.assertRaisesRegex(ValueError, "package_name"):
            m.fgui_move_resource(target_folder="/")

    def test_legacy_plugin_rejects_move_resource(self) -> None:
        client = BridgeClient.__new__(BridgeClient)
        client.project_context = lambda: SimpleNamespace(queue_root=ROOT)
        client.ensure_ready = lambda: {
            "capabilities": ["create_component", "import_image", "convert_object"]
        }
        with self.assertRaisesRegex(BridgeError, "0.21.2"):
            client.call_raw("move_resource", {"url": "ui://pkgAimg01", "targetFolder": "/Icons/"})

    def test_cli_parsing_and_batch_exclusion(self) -> None:
        parser = build_parser()
        same_pkg = parser.parse_args(["move-resource", "/Icons/", "--url", "ui://pkgAimg01"])
        self.assertEqual(same_pkg.command, "move-resource")
        self.assertEqual(same_pkg.target_folder, "/Icons/")
        self.assertEqual(same_pkg.url, "ui://pkgAimg01")
        self.assertEqual(same_pkg.conflict_policy, "error")
        self.assertFalse(same_pkg.no_save)

        cross_pkg = parser.parse_args([
            "move-resource",
            "/Migrated/",
            "--package-name",
            "MainPkg",
            "--item-name",
            "HeroCard",
            "--target-package",
            "TargetPkg",
            "--conflict",
            "auto_rename",
            "--dependency-mode",
            "same_package_unexported",
            "--no-create-folders",
            "--no-save",
        ])
        self.assertEqual(cross_pkg.target_package, "TargetPkg")
        self.assertEqual(cross_pkg.conflict_policy, "auto_rename")
        self.assertEqual(cross_pkg.dependency_mode, "same_package_unexported")
        self.assertTrue(cross_pkg.no_create_folders)
        self.assertTrue(cross_pkg.no_save)

        # 包级资源移动禁止进入单文档 apply_batch 白名单
        with self.assertRaises(ValueError):
            validate_batch(
                [{"action": "move_resource", "params": {"url": "ui://pkgAimg01", "targetFolder": "/Icons/"}}],
                "v0212-batch-disallow-move",
            )

    def test_host_harness_passes(self) -> None:
        completed = subprocess.run(
            ["node", str(ROOT / "tests/resource_move_host_harness.cjs")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)


if __name__ == "__main__":
    unittest.main()
