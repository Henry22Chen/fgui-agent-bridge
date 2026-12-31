from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fairygui_agent import mcp_server
from fairygui_agent.bridge_client import BridgeClient, BridgeError, REQUIRED_CAPABILITIES
from fairygui_agent.cli import build_parser

ROOT = Path(__file__).resolve().parents[1]


class FakeClient:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict, float | None]] = []

    def call(self, action: str, params: dict | None = None, *, timeout: float | None = None):
        payload = params or {}
        self.calls.append((action, payload, timeout))
        return {"action": action, "params": payload, "timeout": timeout}


class SpineImportAndReloadMcpTests(unittest.TestCase):
    def test_import_spine_maps_all_parameters(self) -> None:
        fake = FakeClient()
        with patch.object(mcp_server, "_client", fake):
            result = mcp_server.fgui_import_spine(
                "SpinePkg",
                "~/spine/hero.skel.bytes",
                atlas_path="~/spine/hero.atlas.txt",
                texture_paths=["~/spine/hero.png", "~/spine/hero2.png"],
                folder_path="Role/Hero",
                resource_name="HeroAnim",
                conflict_policy="replace",
                exported=False,
                create_folders=False,
                fix_spine=False,
                save=False,
                timeout_seconds=90,
            )
        self.assertEqual(result["action"], "import_spine")
        action, params, timeout = fake.calls[-1]
        self.assertEqual(action, "import_spine")
        self.assertEqual(timeout, 90)
        self.assertEqual(params["packageName"], "SpinePkg")
        self.assertTrue(Path(params["sourcePath"]).is_absolute())
        self.assertTrue(Path(params["atlasPath"]).is_absolute())
        self.assertEqual(len(params["texturePaths"]), 2)
        self.assertTrue(all(Path(p).is_absolute() for p in params["texturePaths"]))
        self.assertEqual(params["folderPath"], "Role/Hero")
        self.assertEqual(params["resourceName"], "HeroAnim")
        self.assertEqual(params["conflictPolicy"], "replace")
        self.assertEqual(params["exported"], False)
        self.assertEqual(params["createFolders"], False)
        self.assertEqual(params["fixSpine"], False)
        self.assertEqual(params["save"], False)

    def test_import_spine_rejects_invalid_arguments(self) -> None:
        with self.assertRaisesRegex(ValueError, "texture_paths"):
            mcp_server.fgui_import_spine("Pkg", "/tmp/a.skel", texture_paths=[])
        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            mcp_server.fgui_import_spine("Pkg", "/tmp/a.skel", timeout_seconds=0)

    def test_reload_package_maps_parameters_and_validates_timeout(self) -> None:
        fake = FakeClient()
        with patch.object(mcp_server, "_client", fake):
            mcp_server.fgui_reload_package(package_name="SpinePkg", unload_assets=False, timeout_seconds=20)
            mcp_server.fgui_reload_package()
        self.assertEqual(
            fake.calls[0],
            ("reload_package", {"unloadAssets": False, "timeoutMs": 20000, "packageName": "SpinePkg"}, 25),
        )
        self.assertEqual(
            fake.calls[1],
            ("reload_package", {"unloadAssets": True, "timeoutMs": 15000}, 20),
        )
        with self.assertRaisesRegex(ValueError, "timeout_seconds"):
            mcp_server.fgui_reload_package(timeout_seconds=0.5)

    def test_capability_guards_require_0_21_5(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            client = BridgeClient.__new__(BridgeClient)
            context = SimpleNamespace(queue_root=Path(directory), project_file=Path(directory) / "FairyGUI.fairy")
            client.project_context = lambda: context
            client.ensure_ready = lambda: {
                "protocolVersion": "2.0",
                "bridgeVersion": "0.21.4",
                "capabilities": sorted(REQUIRED_CAPABILITIES),
            }
            with self.assertRaisesRegex(BridgeError, "import_spine.*0.21.5"):
                client.call_raw("import_spine", {"packageName": "Pkg", "sourcePath": "/tmp/a.skel"})
            with self.assertRaisesRegex(BridgeError, "reload_package.*0.21.5"):
                client.call_raw("reload_package", {"packageName": "Pkg"})


class SpineImportAndReloadCliTests(unittest.TestCase):
    def test_cli_parses_import_spine_and_reload_package(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "import-spine",
                "SpinePkg",
                "/tmp/hero.skel",
                "--atlas",
                "/tmp/hero.atlas.txt",
                "--texture",
                "/tmp/hero.png",
                "--texture",
                "/tmp/hero2.png",
                "--folder",
                "Chars",
                "--name",
                "Hero",
                "--conflict",
                "auto_rename",
                "--no-fix-spine",
                "--no-save",
            ]
        )
        self.assertEqual(args.command, "import-spine")
        self.assertEqual(args.package_name, "SpinePkg")
        self.assertEqual(args.conflict_policy, "auto_rename")
        self.assertEqual(len(args.texture_paths), 2)
        self.assertTrue(args.no_fix_spine)
        self.assertTrue(args.no_save)

        reload_args = parser.parse_args(["reload-package", "--package", "SpinePkg", "--keep-assets", "--reload-timeout", "25"])
        self.assertEqual(reload_args.command, "reload-package")
        self.assertEqual(reload_args.package_name, "SpinePkg")
        self.assertTrue(reload_args.keep_assets)
        self.assertEqual(reload_args.reload_timeout, 25.0)


class SpineHostHarnessTests(unittest.TestCase):
    def test_spine_fix_and_import_reload_host_harnesses_pass(self) -> None:
        for script in ("tests/spine_fix_harness.cjs", "tests/spine_import_reload_host_harness.cjs"):
            completed = subprocess.run(
                ["node", str(ROOT / script)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(
                completed.returncode,
                0,
                f"{script} failed:\nSTDOUT:\n{completed.stdout}\nSTDERR:\n{completed.stderr}",
            )


if __name__ == "__main__":
    unittest.main()
