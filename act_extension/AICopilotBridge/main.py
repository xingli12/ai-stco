# -*- coding: utf-8 -*-
"""
Ansys 2020 R2 Project-Level ACT Extension Entrypoint
Auto-loads bridge_server.wbjn inside Workbench's official Project lifecycle.
"""

import os

_BRIDGE_LOADED = False


def _resolve_bridge_path():
    candidates = []

    try:
        if "ExtAPI" in globals() and ExtAPI is not None:
            if hasattr(ExtAPI, "ExtensionManager") and ExtAPI.ExtensionManager is not None:
                cur_ext = getattr(ExtAPI.ExtensionManager, "CurrentExtension", None)
                if cur_ext is not None and getattr(cur_ext, "InstallDir", None):
                    candidates.append(cur_ext.InstallDir)
            if hasattr(ExtAPI, "Extension") and ExtAPI.Extension is not None:
                if getattr(ExtAPI.Extension, "InstallDir", None):
                    candidates.append(ExtAPI.Extension.InstallDir)
    except Exception:
        pass

    try:
        f = globals().get("__file__")
        if f:
            candidates.append(os.path.dirname(os.path.abspath(f)))
    except Exception:
        pass

    appdata = os.environ.get("APPDATA", "")
    if appdata:
        candidates.append(os.path.join(appdata, "Ansys", "v202", "ACT", "extensions", "AICopilotBridge"))

    for base_dir in candidates:
        p1 = os.path.join(base_dir, "bridge_server.wbjn")
        if os.path.exists(p1):
            return p1
        p2 = os.path.abspath(os.path.join(base_dir, "..", "..", "ansys_bridge", "bridge_server.wbjn"))
        if os.path.exists(p2):
            return p2

    raise IOError("Cannot locate bridge_server.wbjn in candidate directories: " + str(candidates))


def _ensure_bridge_module_loaded(context=None):
    global _BRIDGE_LOADED
    if _BRIDGE_LOADED and globals().get("start_bridge") is not None:
        return

    bridge_path = _resolve_bridge_path()
    os.environ["ANSYS_BRIDGE_NO_AUTOSTART"] = "1"
    with open(bridge_path, "rb") as fp:
        raw_bytes = fp.read()
    code_str = raw_bytes.decode("utf-8").lstrip(u"\ufeff")
    exec(compile(code_str, bridge_path, "exec"), globals())
    _BRIDGE_LOADED = True


def on_project_init(context):
    """Automatically invoked by Ansys Workbench when Project schematic initializes."""
    try:
        _ensure_bridge_module_loaded(context)
        start_bridge()
    except Exception as ex:
        try:
            ExtAPI.Log.WriteError("[AICopilotBridge] on_project_init error: " + str(ex))
        except Exception:
            print("[AICopilotBridge] on_project_init error: " + str(ex))


def on_start_bridge(entity=None):
    """Toolbar button callback: start or restore AI Copilot Bridge."""
    _ensure_bridge_module_loaded()
    start_bridge()


def on_stop_bridge(entity=None):
    """Toolbar button callback: cleanly stop TCP listener and UI timer."""
    if globals().get("stop_bridge") is not None:
        stop_bridge()
