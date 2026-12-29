#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Always-On-Top Live Run Progress & Pause/Resume Control Window (watch_run.py).
Uses the exact same <direct_dir>/pause_request contract as warpage-tune and calib_direct.pause_checkpoint_gate():
- Clicking [⏸ Pause] writes {"stop_at": "next"} (takes effect at the next checkpoint, never kills running solve).
- Clicking [▶ Resume] deletes pause_request.
- Refreshes run_log.txt tail every 2s, highlighting the latest PROG / PAUSE / IRQ status line.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

_STATUS_PREFIXES = ("PROG", "SOLVE", "STAGE", "BRIDGE", "ckpt", "ws_save", "PAUSE", "IRQ")
_NEW_ROUND_MARKERS = ("=== NEW RUN", "=== ROUND", "[STAGE] start", "[PROG] starting")


def _matches_step_prefix(line: str) -> bool:
    s = line.strip()
    if not s:
        return False
    parts = s.split(" ", 1)
    head = parts[1].strip() if (len(parts) == 2 and (parts[0].endswith("Z") or ":" in parts[0])) else s
    cleaned = head.lstrip("[").strip()
    return any(cleaned.startswith(p) for p in _STATUS_PREFIXES)


class IncrementalLogTailer:
    """
    Offline-testable mirror of CopilotHudForm's byte-cursor incremental run_log.txt tailer.
    Supports: incremental append, file truncation/switch reset, new-round clear, 40-line cap,
    StepLabel prefix extraction, and redraw-only-on-change semantics.
    """

    def __init__(self, max_lines: int = 40) -> None:
        self.max_lines = max(1, int(max_lines))
        self.file_path: str = ""
        self.byte_offset: int = 0
        self.lines: List[str] = []
        self.current_step: str = "等待任务启动..."
        self._last_rendered: str = ""

    def poll(self, log_path: str) -> Dict[str, Any]:
        if not log_path or not os.path.isfile(log_path):
            return {"changed": False, "current_step": self.current_step, "lines": list(self.lines)}
        if log_path != self.file_path:
            self.file_path = log_path
            self.byte_offset = 0
            self.lines = []
            self._last_rendered = ""
        size = os.path.getsize(log_path)
        if size < self.byte_offset:
            self.byte_offset = 0
            self.lines = []
        if size == self.byte_offset:
            return {"changed": False, "current_step": self.current_step, "lines": list(self.lines)}

        with open(log_path, "rb") as f:
            f.seek(self.byte_offset)
            raw = f.read()
            self.byte_offset = f.tell()

        text = raw.decode("utf-8", errors="replace")
        for ln in text.splitlines():
            clean = ln.replace("\x00", "").rstrip()
            if not clean:
                continue
            if any(m in clean for m in _NEW_ROUND_MARKERS):
                self.lines = []
            self.lines.append(clean)
            if _matches_step_prefix(clean):
                self.current_step = clean
        if len(self.lines) > self.max_lines:
            self.lines = self.lines[-self.max_lines:]
        rendered = "\n".join(self.lines)
        changed = rendered != self._last_rendered
        self._last_rendered = rendered
        return {"changed": changed, "current_step": self.current_step, "lines": list(self.lines)}


class RunMonitorController:
    """Headless testable controller for watch_run.py GUI buttons and log tailing."""

    def __init__(self, direct_dir: str) -> None:
        self.direct_dir = os.path.abspath(direct_dir)

    @property
    def pause_request_path(self) -> str:
        return os.path.join(self.direct_dir, "pause_request")

    @property
    def run_log_path(self) -> str:
        return os.path.join(self.direct_dir, "run_log.txt")

    def list_waiting_slot_flags(self) -> List[str]:
        """Detect single-run warpage-atoms waiting_<slot>.flag files in direct_dir."""
        if not os.path.isdir(self.direct_dir):
            return []
        return sorted(
            fn for fn in os.listdir(self.direct_dir)
            if fn.startswith("waiting_") and fn.endswith(".flag")
        )

    def is_paused(self) -> bool:
        return os.path.exists(self.pause_request_path) or bool(self.list_waiting_slot_flags())

    def click_pause(self, stop_at: str = "next", leg: Optional[str] = None) -> Dict[str, Any]:
        os.makedirs(self.direct_dir, exist_ok=True)
        payload: Dict[str, Any] = {"stop_at": str(stop_at)}
        if leg:
            payload["leg"] = str(leg)
        with open(self.pause_request_path, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)
        return payload

    def click_resume(self) -> bool:
        resumed = False
        if os.path.exists(self.pause_request_path):
            os.remove(self.pause_request_path)
            resumed = True
        for wf in self.list_waiting_slot_flags():
            slot = wf[len("waiting_"):-len(".flag")]
            cf = os.path.join(self.direct_dir, f"continue_{slot}.flag")
            with open(cf, "w", encoding="utf-8") as f:
                f.write("CONTINUE\n")
            resumed = True
        return resumed

    def read_snapshot(self, max_lines: int = 16) -> Dict[str, Any]:
        lines: List[str] = []
        if os.path.isfile(self.run_log_path):
            with open(self.run_log_path, "r", encoding="utf-8", errors="replace") as f:
                lines = [ln.rstrip("\r\n") for ln in f.readlines() if ln.strip()]

        current_step = "等待日志输出..."
        for ln in reversed(lines):
            stripped = ln.strip()
            if any(stripped.startswith(p) for p in _STATUS_PREFIXES):
                current_step = stripped
                break
        if current_step == "等待日志输出..." and lines:
            current_step = lines[-1].strip()

        return {
            "paused": self.is_paused(),
            "current_step": current_step,
            "tail_lines": lines[-max_lines:],
        }


def launch_hud_window(direct_dir: str, refresh_ms: int = 2000) -> int:
    """Launch zero-dependency Tkinter always-on-top monitor window."""
    import tkinter as tk
    from tkinter import scrolledtext

    ctl = RunMonitorController(direct_dir)
    root = tk.Tk()
    root.title("Ansys 翘曲跑批监控 — watch_run")
    root.geometry("560x320")
    root.attributes("-topmost", True)

    status_var = tk.StringVar(value="初始化...")
    badge_var = tk.StringVar(value="● 运行中 (直通)")

    top_frame = tk.Frame(root, padx=10, pady=8)
    top_frame.pack(fill=tk.X)

    badge_lbl = tk.Label(top_frame, textvariable=badge_var, font=("Microsoft YaHei UI", 10, "bold"), fg="#15803d")
    badge_lbl.pack(side=tk.LEFT)

    btn_resume = tk.Button(top_frame, text="▶ 继续", width=10, command=lambda: (ctl.click_resume(), _refresh()))
    btn_resume.pack(side=tk.RIGHT, padx=(6, 0))
    btn_pause = tk.Button(top_frame, text="⏸ 暂停", width=10, command=lambda: (ctl.click_pause("next"), _refresh()))
    btn_pause.pack(side=tk.RIGHT)

    step_lbl = tk.Label(
        root,
        textvariable=status_var,
        font=("Microsoft YaHei UI", 9, "bold"),
        anchor="w",
        justify=tk.LEFT,
        bg="#f1f5f9",
        padx=10,
        pady=6,
    )
    step_lbl.pack(fill=tk.X, padx=10)

    log_box = scrolledtext.ScrolledText(root, height=11, font=("Consolas", 9), state=tk.DISABLED)
    log_box.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)

    def _refresh() -> None:
        snap = ctl.read_snapshot(max_lines=20)
        if snap["paused"]:
            badge_var.set("● 已请求暂停 (下一检查点生效)")
            badge_lbl.config(fg="#b45309")
        else:
            badge_var.set("● 运行中 (默认直通)")
            badge_lbl.config(fg="#15803d")
        status_var.set(f"当前步骤: {snap['current_step']}")

        log_box.config(state=tk.NORMAL)
        log_box.delete("1.0", tk.END)
        log_box.insert(tk.END, "\n".join(snap["tail_lines"]))
        log_box.see(tk.END)
        log_box.config(state=tk.DISABLED)

    def _tick() -> None:
        _refresh()
        root.after(refresh_ms, _tick)

    _tick()
    root.mainloop()
    return 0


def _self_test() -> int:
    import shutil
    import tempfile

    td = tempfile.mkdtemp(prefix="watch_run_st_")
    try:
        ctl = RunMonitorController(td)
        ctl.click_pause("next")
        assert ctl.is_paused()
        ctl.click_resume()
        assert not ctl.is_paused()
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("[PASS] watch_run self-test")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    raw = argv if argv is not None else sys.argv[1:]
    if "--self-test" in raw or "self-test" in raw:
        return _self_test()

    parser = argparse.ArgumentParser(description="Live progress HUD & Pause/Resume control window.")
    parser.add_argument("--direct-dir", required=True, help="Path to 03_runs/direct directory.")
    parser.add_argument("--refresh-ms", type=int, default=2000)
    args = parser.parse_args(raw)
    return launch_hud_window(args.direct_dir, refresh_ms=args.refresh_ms)


if __name__ == "__main__":
    sys.exit(main())
