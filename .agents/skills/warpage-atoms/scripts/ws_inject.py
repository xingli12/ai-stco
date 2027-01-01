#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Non-Blocking Mechanical WebSocket Injection Channel (ws_inject.py, P0-1).
Why this exists (confirmed on Ansys 2020 R2 large 100k+ node models):
- Running analysis.Solve(True) via Workbench UI-thread model_container.SendCommand()
  blocks the WB UI thread (freezing HUD) and deadlocks on large models (writes .rst
  then SendCommand never returns).
- Running analysis.Solve(False) via SendCommand is a no-op in 2020 R2.
- Injecting the solve slot script directly to Mechanical's ACT WebSocket listener
  keeps the Workbench UI thread completely free so CopilotHudForm continues ticking
  and avoids the SendCommand Solve(True) deadlock.

Pure Python stdlib (zero third-party dependencies):
- Minimal RFC 6455 client-side WebSocket handshake + masked text frame sender
- ACT port discovery (env ANSYS_MECH_WS_PORT -> explicit port -> AnsysWBU/Mechanical listener scan)
- Delivery-evidence detection: watches sentinel `slot_<slot>_ws.txt` / `result_json_path`
  so even if the WS ACK drops, observed file creation/growth counts as delivered
- Clean injectable transport (`send_fn`) for deterministic zero-license offline testing.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import socket
import struct
import subprocess
import sys
import tempfile
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def discover_mech_ws_port(
    explicit_port: Optional[int] = None,
    port_probe_fn: Optional[Callable[[], Optional[int]]] = None,
) -> Optional[int]:
    """Resolve Mechanical ACT WebSocket port: explicit -> env ANSYS_MECH_WS_PORT -> probe_fn -> netstat scan."""
    if explicit_port is not None and int(explicit_port) > 0:
        return int(explicit_port)
    env_p = os.environ.get("ANSYS_MECH_WS_PORT", "").strip()
    if env_p.isdigit() and int(env_p) > 0:
        return int(env_p)
    if port_probe_fn is not None:
        return port_probe_fn()
    if os.name != "nt":
        return None
    # Best-effort read-only discovery of AnsysWBU.exe (Mechanical) local loopback listener
    try:
        ps = (
            "$pids = (Get-Process -Name AnsysWBU -ErrorAction SilentlyContinue).Id; "
            "if ($pids) { Get-NetTCPConnection -State Listen -LocalAddress 127.0.0.1 -ErrorAction SilentlyContinue | "
            "Where-Object { $pids -contains $_.OwningProcess } | Select-Object -ExpandProperty LocalPort }"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True, timeout=10)
        if res.returncode == 0:
            for ln in res.stdout.splitlines():
                s = ln.strip()
                if s.isdigit() and int(s) > 1024:
                    return int(s)
    except Exception:
        pass
    return None


def _encode_ws_text_frame(payload_text: str) -> bytes:
    """Encode a masked RFC 6455 client-to-server text frame."""
    data = payload_text.encode("utf-8")
    mask_key = os.urandom(4)
    length = len(data)
    header = bytearray([0x81])  # FIN=1, opcode=0x1 (text)
    if length < 126:
        header.append(0x80 | length)
    elif length < 65536:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask_key)
    masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))
    return bytes(header) + masked


def send_ws_text_stdlib(
    host: str,
    port: int,
    message: str,
    path: str = "/",
    timeout_sec: float = 15.0,
) -> Dict[str, Any]:
    """Perform RFC 6455 HTTP Upgrade handshake and send one masked text frame using Python stdlib only."""
    key_b64 = base64.b64encode(os.urandom(16)).decode("ascii")
    expected_accept = base64.b64encode(hashlib.sha1((key_b64 + WS_GUID).encode("ascii")).digest()).decode("ascii")
    req = (
        f"GET {path} HTTP/1.1\r\n"
        f"Host: {host}:{int(port)}\r\n"
        f"Upgrade: websocket\r\n"
        f"Connection: Upgrade\r\n"
        f"Sec-WebSocket-Key: {key_b64}\r\n"
        f"Sec-WebSocket-Version: 13\r\n\r\n"
    ).encode("ascii")

    with socket.create_connection((host, int(port)), timeout=timeout_sec) as sock:
        sock.settimeout(timeout_sec)
        sock.sendall(req)
        hdr = bytearray()
        while b"\r\n\r\n" not in hdr:
            chunk = sock.recv(4096)
            if not chunk:
                break
            hdr.extend(chunk)
        hdr_text = hdr.decode("latin-1", errors="replace")
        if "101" not in hdr_text.splitlines()[0] if hdr_text else True:
            raise RuntimeError(f"WS_HANDSHAKE_FAILED: {hdr_text[:200]}")
        m_acc = re.search(r"Sec-WebSocket-Accept:\s*(\S+)", hdr_text, re.I)
        if m_acc and m_acc.group(1).strip() != expected_accept:
            raise RuntimeError("WS_ACCEPT_MISMATCH")
        sock.sendall(_encode_ws_text_frame(message))
        return {"sent": True, "bytes": len(message.encode("utf-8")), "port": int(port)}


def ws_delivery_seen(sentinel_path: str, result_json_path: str, min_mtime: float) -> Tuple[bool, str]:
    """Check delivery evidence: sentinel file or result_json_path created/updated >= min_mtime."""
    for label, p in (("result_json", result_json_path), ("sentinel", sentinel_path)):
        if p and os.path.isfile(p):
            try:
                if os.path.getmtime(p) >= (min_mtime - 1.0):
                    return True, label
            except OSError:
                pass
    return False, "none"


def inject_mech_slot_ws(
    slot_name: str,
    script_code: str,
    result_json_path: str,
    host: str = "127.0.0.1",
    ws_port: Optional[int] = None,
    timeout_sec: float = 1200.0,
    poll_interval_sec: float = 0.5,
    send_fn: Optional[Callable[[str, int, str], Dict[str, Any]]] = None,
    port_probe_fn: Optional[Callable[[], Optional[int]]] = None,
) -> Dict[str, Any]:
    """
    Inject a bundled Mechanical slot script via WebSocket (off the WB UI thread) and
    poll `result_json_path` until completion.
    Even if the WS ACK fails/drops, seeing `slot_<slot>_ws.txt` or `result_json_path`
    proves delivery and continues waiting cleanly.
    """
    out_dir = os.path.dirname(os.path.abspath(result_json_path))
    os.makedirs(out_dir, exist_ok=True)
    sentinel_path = os.path.join(out_dir, f"slot_{slot_name}_ws.txt")
    script_file = os.path.join(out_dir, f"slot_{slot_name}_ws.py")

    esc_sent = sentinel_path.replace("\\", "\\\\").replace('"', '\\"')
    wrapped = (
        f'with open("{esc_sent}", "w") as _wsf:\n'
        f'    _wsf.write("DELIVERED\\n")\n'
        + script_code
    )
    with open(script_file, "w", encoding="utf-8") as sf:
        sf.write(wrapped)

    start_ts = time.time()
    port = discover_mech_ws_port(explicit_port=ws_port, port_probe_fn=port_probe_fn)
    if port is None:
        raise RuntimeError(
            "WS_PORT_NOT_FOUND: Mechanical ACT WebSocket port not discovered "
            "(set ANSYS_MECH_WS_PORT or ensure Mechanical GUI is open)."
        )

    esc_script = script_file.replace("\\", "\\\\").replace('"', '\\"')
    exec_cmd = f'exec(compile(open("{esc_script}", "rb").read(), "{esc_script}", "exec"))'

    transport = send_fn if send_fn is not None else (lambda h, p, m: send_ws_text_stdlib(h, p, m))
    ws_err: Optional[str] = None
    try:
        transport(host, int(port), exec_cmd)
    except Exception as ex:
        ws_err = str(ex)
        # Delivery-evidence fallback: wait briefly to see if script actually started despite ACK drop
        time.sleep(min(1.0, max(0.05, poll_interval_sec)))
        seen, _how = ws_delivery_seen(sentinel_path, result_json_path, start_ts)
        if not seen:
            raise RuntimeError(f"WS_INJECT_FAILED (port={port}): {ws_err}") from ex

    deadline = start_ts + max(1.0, float(timeout_sec))
    while time.time() < deadline:
        if os.path.isfile(result_json_path) and os.path.getmtime(result_json_path) >= (start_ts - 1.0):
            try:
                with open(result_json_path, "r", encoding="utf-8-sig") as rf:
                    data = json.load(rf)
                if isinstance(data, dict) and data.get("slot_ok") is False:
                    raise RuntimeError(
                        f"Mechanical WS slot '{slot_name}' failed: {data.get('error', 'unknown')}"
                    )
                return {
                    "channel": "ws",
                    "ws_port": int(port),
                    "ws_ack_error": ws_err,
                    "slot_data": data,
                }
            except json.JSONDecodeError:
                pass
        time.sleep(max(0.02, float(poll_interval_sec)))

    raise TimeoutError(f"WS slot '{slot_name}' timed out after {timeout_sec}s waiting for {result_json_path}")


def inject_mech_slot_direct_tcp(
    slot_name: str,
    script_code: str,
    result_json_path: str,
    mech_port: int,
    host: str = "127.0.0.1",
    timeout_sec: float = 1200.0,
    poll_interval_sec: float = 0.5,
) -> Dict[str, Any]:
    """
    Send a Mechanical slot script directly to our in-process Mechanical TCP listener
    (started via bridge.ensure_mech_listener), keeping the Workbench UI thread 100% free!
    Uses async_ack=True so neither Workbench nor socket waits block HUD/watchdog polling.
    """
    import re as _re
    import uuid

    out_dir = os.path.dirname(os.path.abspath(result_json_path))
    os.makedirs(out_dir, exist_ok=True)
    req_id = uuid.uuid4().hex[:12]
    sentinel_path = os.path.join(out_dir, f"slot_{slot_name}_{req_id}_mech_tcp.txt")
    script_file = os.path.join(out_dir, f"slot_{slot_name}_{req_id}_mech_tcp.py")
    req_result_path = os.path.join(out_dir, f"slot_{slot_name}_{req_id}_result.json")

    # Redirect bundled script's out_path to match req_result_path so sender, script & poller agree!
    req_out_esc = os.path.abspath(req_result_path).replace("\\", "\\\\").replace('"', '\\"')
    patched_script, n_sub = _re.subn(
        r'^(\s*out_path\s*=\s*)"[^"]*"',
        lambda m: f'{m.group(1)}"{req_out_esc}"',
        script_code,
        count=1,
        flags=_re.MULTILINE,
    )
    if n_sub == 0:
        # Unbundled script fallback: poll result_json_path directly so we never deadlock on mismatch
        req_result_path = os.path.abspath(result_json_path)
        patched_script = script_code

    with open(script_file, "w", encoding="utf-8") as sf:
        sf.write(patched_script)

    start_ts = time.time()
    payload = {
        "req_id": req_id,
        "action": "run_script",
        "script_file": os.path.abspath(script_file),
        "result_file": os.path.abspath(req_result_path),
        "sentinel_file": os.path.abspath(sentinel_path),
        "async_ack": True,
    }
    raw_req = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
    with socket.create_connection((host, int(mech_port)), timeout=15.0) as sock:
        sock.settimeout(15.0)
        sock.sendall(raw_req)
        buf = bytearray()
        while True:
            ch = sock.recv(4096)
            if not ch:
                break
            buf.extend(ch)
            if b"\n" in ch:
                break
    ack_txt = buf.decode("utf-8-sig", errors="replace").strip()
    ack_obj = json.loads(ack_txt) if ack_txt else {}
    if not ack_obj.get("ok"):
        raise RuntimeError(f"MECH_DIRECT_TCP_REJECTED (port={mech_port}, req_id={req_id}): {ack_obj}")

    deadline = start_ts + max(1.0, float(timeout_sec))
    while time.time() < deadline:
        if os.path.isfile(req_result_path) and os.path.getmtime(req_result_path) >= (start_ts - 1.0):
            try:
                with open(req_result_path, "r", encoding="utf-8-sig") as rf:
                    data = json.load(rf)
                # Mirror verified per-request result into canonical result_json_path
                try:
                    with open(result_json_path, "w", encoding="utf-8") as wf:
                        json.dump(data, wf, ensure_ascii=False, indent=2)
                except OSError:
                    pass
                if isinstance(data, dict) and data.get("slot_ok") is False:
                    raise RuntimeError(
                        f"Mechanical direct slot '{slot_name}' failed (req_id={req_id}): {data.get('error', 'unknown')}"
                    )
                return {
                    "channel": "mech_direct_tcp",
                    "mech_port": int(mech_port),
                    "req_id": req_id,
                    "slot_data": data,
                }
            except json.JSONDecodeError:
                pass
        time.sleep(max(0.05, float(poll_interval_sec)))

    raise TimeoutError(
        f"Mechanical direct slot '{slot_name}' (req_id={req_id}) timed out after {timeout_sec}s waiting for {req_result_path}"
    )


def _self_test() -> int:
    import shutil

    td = tempfile.mkdtemp(prefix="ws_inj_st_")
    try:
        res_p = os.path.join(td, "solve.json")
        # 1. Normal WS delivery via injectable transport
        def _fake_send(_h: str, _p: int, _msg: str) -> Dict[str, Any]:
            with open(res_p, "w", encoding="utf-8") as f:
                json.dump({"slot_ok": True, "slot": "solve", "preview_uz_range_um": 42.0}, f)
            return {"sent": True}

        out = inject_mech_slot_ws(
            "solve",
            "pass\n",
            res_p,
            ws_port=19999,
            timeout_sec=5.0,
            poll_interval_sec=0.02,
            send_fn=_fake_send,
        )
        assert out["channel"] == "ws" and out["slot_data"]["slot_ok"] is True

        # 2. Delivery-evidence fallback: WS ACK raises error AFTER sentinel/result written -> still succeeds!
        res_p2 = os.path.join(td, "solve2.json")
        def _ack_drop_send(_h: str, _p: int, _msg: str) -> Dict[str, Any]:
            with open(res_p2, "w", encoding="utf-8") as f:
                json.dump({"slot_ok": True, "slot": "solve"}, f)
            raise ConnectionResetError("ws ack dropped after delivery")

        out2 = inject_mech_slot_ws(
            "solve",
            "pass\n",
            res_p2,
            ws_port=19999,
            timeout_sec=5.0,
            poll_interval_sec=0.02,
            send_fn=_ack_drop_send,
        )
        assert out2["slot_data"]["slot_ok"] is True and out2["ws_ack_error"] is not None

        # 3. RFC 6455 frame encoder sanity
        frame = _encode_ws_text_frame("hello")
        assert frame[0] == 0x81 and (frame[1] & 0x80) == 0x80 and (frame[1] & 0x7F) == 5
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] ws_inject self-test")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        sys.exit(_self_test())
