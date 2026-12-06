#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Automated Protocol & Resilience Unit Tests for Ansys2020BridgeClient
Covers:
1. UTF-8 Chinese material names + .NET UTF-8 BOM tolerance
2. Multi-packet TCP fragmented stream (> 64KB response payload)
3. Strict request/response ID correlation check
4. Structured subprocess exception & traceback propagation
5. Socket timeout -> AnsysBridgeError conversion (no leaked raw socket.timeout)
6. Token authentication pass & rejection
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
import unittest
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai_controller"))

from ansys_client import Ansys2020BridgeClient, AnsysBridgeError  # noqa: E402


class _OneShotMockBridge:
    def __init__(self, handler: Callable[[socket.socket, dict], None]) -> None:
        self._srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._srv.bind(("127.0.0.1", 0))
        self._srv.listen(2)
        self.port = self._srv.getsockname()[1]
        self._handler = handler
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            conn, _ = self._srv.accept()
            with conn:
                raw = b""
                while b"\n" not in raw:
                    chunk = conn.recv(4096)
                    if not chunk:
                        break
                    raw += chunk
                req = json.loads(raw.decode("utf-8").strip())
                self._handler(conn, req)
        finally:
            self._srv.close()


class BridgeProtocolTests(unittest.TestCase):
    def test_utf8_chinese_and_bom_tolerance(self) -> None:
        def handler(conn: socket.socket, req: dict) -> None:
            resp = {
                "id": req["id"],
                "ok": True,
                "action": req["action"],
                "data": {"materials": [{"name": "用户自定义钛合金_Ti6Al4V"}]},
            }
            conn.sendall(("\ufeff" + json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))

        srv = _OneShotMockBridge(handler)
        client = Ansys2020BridgeClient("127.0.0.1", srv.port)
        res = client.list_materials()
        self.assertEqual(res["materials"][0]["name"], "用户自定义钛合金_Ti6Al4V")

    def test_multi_packet_large_payload(self) -> None:
        large_list = [f"Body_{i:04d}" for i in range(8000)]

        def handler(conn: socket.socket, req: dict) -> None:
            resp = {"id": req["id"], "ok": True, "action": req["action"], "data": {"bodies": large_list}}
            raw_bytes = (json.dumps(resp) + "\n").encode("utf-8")
            # Send in small slices to force multiple recv() iterations
            step = 4096
            for idx in range(0, len(raw_bytes), step):
                conn.sendall(raw_bytes[idx : idx + step])
                time.sleep(0.002)

        srv = _OneShotMockBridge(handler)
        client = Ansys2020BridgeClient("127.0.0.1", srv.port)
        res = client.inspect_mechanical()
        self.assertEqual(len(res["bodies"]), 8000)
        self.assertEqual(res["bodies"][-1], "Body_7999")

    def test_id_correlation_mismatch_raises(self) -> None:
        def handler(conn: socket.socket, req: dict) -> None:
            resp = {"id": "wrong_stale_id", "ok": True, "action": req["action"], "data": {}}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

        srv = _OneShotMockBridge(handler)
        client = Ansys2020BridgeClient("127.0.0.1", srv.port)
        with self.assertRaises(AnsysBridgeError) as ctx:
            client.ping()
        self.assertIn("correlation mismatch", str(ctx.exception))

    def test_subprocess_traceback_propagation(self) -> None:
        def handler(conn: socket.socket, req: dict) -> None:
            resp = {
                "id": req["id"],
                "ok": False,
                "action": req["action"],
                "error": "Named Selection 'NS_FixedFace' not found in Mechanical.",
                "traceback": "Traceback (most recent call last):\n  File '<mechanical>', line 42\nRuntimeError",
            }
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

        srv = _OneShotMockBridge(handler)
        client = Ansys2020BridgeClient("127.0.0.1", srv.port)
        with self.assertRaises(AnsysBridgeError) as ctx:
            client.setup_and_solve_beam(material_name="My_Alloy")
        self.assertIn("NS_FixedFace", str(ctx.exception))
        self.assertIn("File '<mechanical>'", ctx.exception.remote_traceback)

    def test_socket_timeout_wrapped_in_ansys_bridge_error(self) -> None:
        def handler(conn: socket.socket, req: dict) -> None:
            time.sleep(6.0)  # Exceed client's 0.2s + 5.0s grace = 5.2s socket timeout

        srv = _OneShotMockBridge(handler)
        client = Ansys2020BridgeClient("127.0.0.1", srv.port)
        with self.assertRaises(AnsysBridgeError) as ctx:
            client.call_action("setup_and_solve_beam", {}, timeout_sec=0.2)
        self.assertIn("timed out", str(ctx.exception))

    def test_token_authentication_passed_in_payload(self) -> None:
        def handler(conn: socket.socket, req: dict) -> None:
            if req.get("token") != "secret-123":
                resp = {"id": req["id"], "ok": False, "error": "Unauthorized: invalid bridge token."}
            else:
                resp = {"id": req["id"], "ok": True, "data": {"pong": True}}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))

        srv1 = _OneShotMockBridge(handler)
        bad_client = Ansys2020BridgeClient("127.0.0.1", srv1.port, auth_token="wrong")
        with self.assertRaises(AnsysBridgeError):
            bad_client.ping()

        srv2 = _OneShotMockBridge(handler)
        ok_client = Ansys2020BridgeClient("127.0.0.1", srv2.port, auth_token="secret-123")
        self.assertTrue(ok_client.ping()["pong"])


if __name__ == "__main__":
    unittest.main()
