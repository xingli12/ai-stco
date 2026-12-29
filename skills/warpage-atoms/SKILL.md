---
name: warpage-atoms
description: Use when running a single Ansys 2020 R2 package warpage simulation, switching thermal load temperatures on an existing mesh, expanding warpage case plans, or extracting single-surface directional Z warpage and quarter-symmetry signed bow metrics without multi-round calibration or batch DOE orchestration.
---

# warpage-atoms：单次封装翘曲原子流水线（中文交互协议）

## 核心红线与口径
1. **单测量面为主口径**：主指标一律取单测量面（默认 `dd_scope=bottom`，最大面积底面；1/4 对称外角内缩 5% 全尺寸 = `0.90*Hx, 0.90*Hy`）的 `UZ max - min` 与 `signed_bow = uz_center - uz_outer_corner`；全模型极值仅作诊断参考（3D WebGL 云图图例已显式区隔）。
2. **禁止 `Model.RefreshMaterials()`**：本机 Ansys 2020 R2 实测确认该函数会冻死 Mechanical UI / 挂死 SendCommand；改材料后只在 Workbench 侧执行 `Model.Refresh()`。
3. **路径与核数纪律**：`--out-dir` / `--run-dir` 必须为纯 ASCII 不可变目录（防 IronPython 注入乱码与静默覆盖）；核数上限 `12`（默认 `4`）；单 run 独占桥端口（`--bridge-port auto` 自动跳过监听与 `WinError 10013` 端口）；绝不关闭无关 Ansys 进程或弹窗。
4. **通道与暂停**：主通道默认同步 `bridge`（已实测稳定），保留 `--channel ws` 可选接口；支持 `--auto`/`--no-auto` 与 `waiting_<slot>.flag` / `continue_<slot>.flag`（强制几何暂停 `continue_geometry.flag` 不受 `--auto` 跳过），失败冻结产出 `fail_diag.json` + `ai_context.json`，`--autofix on` 仅允许 4 核安全重试一次。

## 口述参数卡与 Preflight 工作流
1. **查原子目录**：读取 `atoms/registry.json`（由 `scripts/gen_registry.py` 生成，禁手改），向用户展示参数卡（如 `element_size_mm 默认 0.4（范围 0.05–5.0）`、`cores 默认 4（1–12）`）。
2. **回读确认**：对用户口述参数（如 `mesh-res=3`、`40um=0.04mm`、`CTE=13.5 ppm/℃`）进行量级换算与回读确认。
3. **Preflight 拒止**：执行 `python -X utf8 scripts/atom_runner.py --plan plan.json --run-dir <dir> --dry-run`，拦截未知原子、越界参数、乱序插槽、对象句柄及非 ASCII 参数。
4. **执行与产物**：运行 `warpage_pipeline.py --atoms-plan ... --out-dir ... [--mock]`，自动产出 `result.json`、`warpage_3d.html`（离线 WebGL，含 XYZ 坐标轴、Max/Min 标点、Z 轴爆炸图）、`warpage_3d.vtu` 与 4 视角 Mechanical PNG。
5. **桥安全开关**：`ANSYS_BRIDGE_ALLOW_CUSTOM_EXEC` 默认 `"1"`（仅绑定 `127.0.0.1`）；高安全环境可设 `ANSYS_BRIDGE_ALLOW_CUSTOM_EXEC=0` 禁用 `exec_custom_script`（`calib_direct` 的 WB 侧 `refresh_models` 走专用 action，不受影响），并配合 `ANSYS_BRIDGE_TOKEN` 启用请求鉴权。
6. **生命周期与全栈原子 CLI（`wb_atoms.py`，33 个子命令）**：
   - 生命周期：`open-wb` / `close-wb` / `status` / `inspect` / `open-project` / `save-project` / `refresh-models` / `open-mech` / `close-mech` / `hold-ai` / `reset-project` / `check-flags`
   - SpaceClaim：`build-sip-1q` / `import-geom` / `close-sc`
   - Engineering Data：`list-materials` / `get-material` / `set-cte` / `upsert-material` / `delete-material` / `share-ed-chain` / `export-xml` / `import-xml`
   - Mechanical / 拓扑 / HUD：`inspect-mech` / `run-atomic-op` / `create-ss` / `create-ed-anf` / `link-ed-to-model` / `hud-status` / `hud-continue`
   - 零许可诊断：`hpc-precheck` / `read-solve-out` / `fit-surface`
