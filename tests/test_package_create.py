"""v0.21.3 创建包（create_package）的 MCP、CLI、能力协商、批量限制与 Host Harness 测试。"""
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


class PackageCreateSurfaceTests(unittest.TestCase):
    def test_mcp_parameter_mapping(self) -> None:
        with patch.object(m, "_client", Mock()) as client:
            m.fgui_create_package("BattleUI")
            client.call.assert_called_with(
                "create_package",
                {"packageName": "BattleUI", "conflictPolicy": "error", "save": True},
            )

            m.fgui_create_package("CommonUI", conflict_policy="reuse", save=False)
            client.call.assert_called_with(
                "create_package",
                {"packageName": "CommonUI", "conflictPolicy": "reuse", "save": False},
            )

    def test_legacy_plugin_rejects_create_package(self) -> None:
        client = BridgeClient.__new__(BridgeClient)
        client.project_context = lambda: SimpleNamespace(queue_root=ROOT)
        client.ensure_ready = lambda: {
            "capabilities": ["list_packages", "create_component", "move_resource"]
        }
        with self.assertRaisesRegex(BridgeError, "0.21.3"):
            client.call_raw("create_package", {"packageName": "NewPkg"})

    def test_cli_parsing_and_batch_exclusion(self) -> None:
        parser = build_parser()
        default_args = parser.parse_args(["create-package", "BattleUI"])
        self.assertEqual(default_args.command, "create-package")
        self.assertEqual(default_args.package_name, "BattleUI")
        self.assertEqual(default_args.conflict_policy, "error")
        self.assertFalse(default_args.no_save)

        custom_args = parser.parse_args(["create-package", "SharedUI", "--conflict", "auto_rename", "--no-save"])
        self.assertEqual(custom_args.conflict_policy, "auto_rename")
        self.assertTrue(custom_args.no_save)

        # 建包属于工程级写操作，禁止进入单文档 apply_batch 白名单
        with self.assertRaises(ValueError):
            validate_batch(
                [{"action": "create_package", "params": {"packageName": "NewPkg"}}],
                "v0213-batch-disallow-create-pkg",
            )

    def test_host_harness_passes(self) -> None:
        completed = subprocess.run(
            ["node", str(ROOT / "tests/package_create_host_harness.cjs")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)


if __name__ == "__main__":
    unittest.main()
