# HPC 许可池、并发端口与工程运维知识

## 1. `anshpc` 许可口径与 `lmutil` 路径（`已真机证实`）

- **核数扣减口径**：**1 核 = 1 支 `anshpc`**（不是 `cores - 4`）。当请求 10 核而池中只有 8 支可用时，`solve.out` 会报 `10/8`，重试目标应为 **`max(4, min(cur, avail))` = 8 核**。
- **`lmutil.exe` 路径**：本机通常不在 `PATH` 中，常见位于 `D:\ProgramData\ANSYS Inc\Shared Files\Licensing\winx64\lmutil.exe`、`C:\Program Files\Ansys Inc\Shared Files\Licensing\winx64\lmutil.exe` 或 `%AWP_ROOT202%` 相邻目录。统一使用 `warpage_pipeline.py::resolve_lmutil_exe()` 解析。

## 2. `lmstat` 多 server 超时坑点（`已真机证实`）

- **现象**：直接执行 `lmutil lmstat -a -f anshpc`（不带 `-c`）在多服务器 `ANSYSLMD_LICENSE_FILE` 环境下会遍历全量输出，导致 **15s 超时** → fail-closed 永远降到 4 核。
- **正确做法**：按 `;` 拆分 `ANSYSLMD_LICENSE_FILE`，逐 server 执行 **`lmutil lmstat -c <server> -f anshpc`**（带单 server 超时与总 deadline，策略 `first_responding`），并把 `servers_tried`（每台状态 `no_anshpc` / `parse_ok` / `timeout`）与最终 `selected_server` 写入 `slot_receipts/hpc_precheck.json`。
- **真机实测效果**：由 `15s` 超时降至 **`~0.1s`**，正确识别 `2325@hfrdap102:no_anshpc`、`1091@hl10:parse_ok (issued:128, in_use:128, available:0)` 并安全降为 4 核。

## 3. `solve.out` 才是 HPC 失败权威根因（`已真机证实`）

- **现象**：Mechanical 在 HPC 许可不足时仅抛通用文本 `"An unknown error occurred during solution..."`，不含 `hpc` / `license` 关键字，仅靠报错文本匹配无法触发自动降核。
- **权威路径与防护**：
  - 真实日志位于 `<wbpj>_files\dp0\<SYS-x>\MECH\solve.out`（system 名空格转 `-`，如 `SYS 6` → `SYS-6`）。
  - 托管空白工程必须在 bootstrap 完成后立即 `save_project` 并把 `wbpj_path` 写回 `request_plan.json` / `checkpoint_manifest.json` / `result.json`，否则 `wbpj_hint` 为空导致找不到 `solve.out`。
  - 读取 `solve.out` 前必须校验 **`mtime >= solve_start_ts`**，防止旧运行残留日志误判。
  - 命中后按 `max(4, min(cur, avail))` 更新 `solver.cores`（使用 `.update` 避免丢键），只重跑 `settings + solve`，**不重跑 `import_trace`/`mesh`（避免重映射）**。
  - 若 `rc=5`（`BLOCKED_LICENSE`）或失败，`calib_direct` 必须抛 `LicenseBlockedError` / 返回失败，**不得**把 FAIL 字典写入 `done_solves` 缓存或造成 `KeyError`。

## 4. 并发 `--manage-wb --port auto` 端口竞态（`已真机证实`）

- **现象**：两个实例同时执行仅靠 `connect_ex` / 瞬时 `bind` 的 `find_free_bridge_port()` 时，会选到同一端口，导致并发启动失败（`WinError 10054` 或系统冲突）。
- **做法**：`wb_lifecycle.py::find_free_bridge_port()` 选中端口后通过 `O_CREAT | O_EXCL` 原子创建端口锁文件（带 TTL 过期清理，并在 `graceful_close_wb()` 时释放）。

## 5. `process_record.txt` 监听 PID 与安全开关

- `process_record.txt` 中 `port_owner_pid` 可能记录 `RunWB2.exe` 根 PID，运行中实际监听桥端口的通常是其子进程 `AnsysFWW.exe`（两者同属自有 PID 树，`is_pid_in_subtree()` 均能通过校验）。
- `ANSYS_BRIDGE_ALLOW_CUSTOM_EXEC` 默认为 `"1"`（仅绑定 `127.0.0.1`）；高安全环境可设为 `"0"` 禁用 `exec_custom_script`，并配合 `ANSYS_BRIDGE_TOKEN` 启用请求鉴权。
- `ai_assist.py::assert_own_bridge()` 会校验目标端口监听 PID 是否在 `assist_session.json` 记录的 `bridge_pid` 子树内，拒绝盲连他人桥。
