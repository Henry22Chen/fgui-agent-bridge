"""v0.21.4 组件根节点 customData/remark 读写与持久化验证测试。"""
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace

from fairygui_agent.bridge_client import BridgeClient, BridgeError

ROOT = Path(__file__).resolve().parents[1]


class RootCustomDataSurfaceTests(unittest.TestCase):
    def _legacy_client(self) -> BridgeClient:
        client = BridgeClient.__new__(BridgeClient)
        client.project_context = lambda: SimpleNamespace(queue_root=ROOT)
        client.ensure_ready = lambda: {
            "capabilities": [
                "get_objects",
                "get_container_settings",
                "set_container_settings",
                "set_properties",
                "set_property",
                "verify_document",
                "apply_batch",
                "move_resource",
                "create_package",
            ]
        }
        return client

    def test_legacy_plugin_rejects_root_custom_data_and_remark_extensions(self) -> None:
        client = self._legacy_client()
        cases = [
            ("get_objects", {"documentUrl": "ui://p1c1", "targets": [{"path": "root"}], "fields": ["customData"]}),
            ("get_objects", {"documentUrl": "ui://p1c1", "targets": [{"path": "root"}], "fields": ["remark"]}),
            ("set_container_settings", {"settings": {"customData": "abc"}}),
            ("set_container_settings", {"settings": {"remark": "备注"}}),
            ("set_properties", {"target": {"path": "root"}, "properties": {"remark": "备注"}}),
            ("set_property", {"target": {"path": "root"}, "property": "remark", "value": "备注"}),
            ("verify_document", {"target": {"path": "root"}, "expected": {"customData": "abc"}}),
            ("verify_document", {"target": {"path": "root"}, "expected": {"remark": "备注"}}),
            (
                "apply_batch",
                {
                    "documentUrl": "ui://p1c1",
                    "expectedRevision": "rev1",
                    "operationKey": "op1",
                    "operations": [{"action": "set_container_settings", "params": {"settings": {"customData": "x"}}}],
                },
            ),
        ]
        for action, params in cases:
            with self.subTest(action=action, params=params):
                with self.assertRaisesRegex(BridgeError, "0.21.4"):
                    client.call_raw(action, params)

    def test_host_harness_passes(self) -> None:
        completed = subprocess.run(
            ["node", str(ROOT / "tests/root_custom_data_host_harness.cjs")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + "\n" + completed.stderr)


if __name__ == "__main__":
    unittest.main()
