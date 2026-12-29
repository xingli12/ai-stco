# AI-STCO 翘曲仿真知识库 (`kb/`)

本目录沉淀在 **Ansys 2020 R2** 真机验证、主线交叉复测与离线审计中确认的**高价值工程经验与已证实坑点**。所有条目均标明来源与验证状态，避免把猜测或未复测假设混入事实。

## 文档索引

- [ansys_2020r2_api_gotchas.md](ansys_2020r2_api_gotchas.md) — Ansys Workbench / Mechanical 2020 R2 真实 API 坑点、冻死陷阱与可靠替代写法
- [hpc_license_and_cli_ops.md](hpc_license_and_cli_ops.md) — 共享机 `anshpc` 许可池、`lmstat` 探测、`solve.out` 动态降核、端口锁与安全开关
- [warpage_metrology_and_workflow.md](warpage_metrology_and_workflow.md) — 单测量面/双共面选面口径、1/4 对称 `signed_bow`、`fit.json` 拟合与写入-读取成对审计经验

## 维护约定

- **只记录有证据的结论**：每条尽量附报错原文、实测耗时/数值或对应代码/commit 引用。
- **状态标签**：
  - `已真机证实`：已在本地或主线 Ansys 2020 R2 上实际复现或验证通过。
  - `待主线复测`：已按机制修复并补离线单测，但因本地缺少真实输入（如 `.anf`）仍待主线真机回传。
- 涉及跨 skill 共用经验或新踩到的 2020 R2 坑，优先补充到对应主题文件并在本索引更新。
