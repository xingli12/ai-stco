# Ansys 2020 R2 端到端真机验证报告（A-01 公开算例）

- **验证日期**：2026-12-29
- **目标环境**：Windows x64 + `D:\ProgramData\ANSYS Inc\v202`（Ansys Workbench / SpaceClaim / Mechanical 2020 R2）
- **对标基准**：`CAD&Graphics 2012 Hanamicro PoP A-01`（`11.0 × 11.5 × 0.68 mm`，1/4 对称，`Tref = 175 ℃`，29 只样本实测均值：`25 ℃ = 26.4 µm`、`250 ℃ = 17.0 µm`）
- **残差统一口径**：`residual_um = sim_um − measured_um`（正值 = 仿真偏高，负值 = 仿真偏低）
- **网格指纹**：全程固定 `nodes = 3339`（除首轮 `25 ℃ r=1` 划网外，其余 **10 次求解零重网格**）

---

## 1. 全流程结果总览

- **总状态**：`PASS` | **DOE 门禁状态**：`FINAL` | **复现资格等级**：**`Q3`**（Full Multi-Temp Calibrated & Verified）
- **基线恢复校验**：`clean_saved = True`（`restore_status = OK`，已验证 `.wbpj` 落盘且 `EMC_A01` 温变快照零漂移）
- **总耗时**：`3m20s`（11 次真实 Mechanical 2020 R2 求解 + SpaceClaim 建模 + ED 刷新 + 保存校验）

---

## 2. 标定与二次拟合收敛过程（`Core-A` 标定腿，容差 `±1.0 µm`）

### 2.1 `25 ℃` 工况（目标实测均值 `26.4 µm`）

| 轮次 | 阶段 | `EMC_A01` CTE (`ppm/℃`) | 仿真 `uz_range_um` | 残差 (`sim - meas`) | 拟合动作 |
|---:|---|---:|---:|---:|---|
| r1 | 初始探针 | `15.5000` | `62.3492 µm` | `+35.9492 µm` | 偏高 |
| r2 | 初始探针 | `9.0000` | `2.8709 µm` | `-23.5291 µm` | 线性拟合 `R²=1.0`（`9.1505 µm/(ppm/℃)`）→ 建议 `11.5713` |
| r3 | 二次标定 | `11.5713` | `24.9848 µm` | `-1.4152 µm` | **二次曲线拟合** `R²=1.0` → 建议 `11.7289` |
| r4 | 二次标定 | **`11.7289`** | **`26.4837 µm`** | **`+0.0837 µm`** | **`CONVERGED`** |

### 2.2 `250 ℃` 工况（目标实测均值 `17.0 µm`）

| 轮次 | 阶段 | `EMC_A01` CTE (`ppm/℃`) | 仿真 `uz_range_um` | 残差 (`sim - meas`) | 拟合动作 |
|---:|---|---:|---:|---:|---|
| r1 | 初始探针 | `42.0000` | `21.1835 µm` | `+4.1835 µm` | 偏高 |
| r2 | 初始探针 | `36.0000` | `12.1649 µm` | `-4.8351 µm` | 线性拟合 `R²=1.0`（`1.5031 µm/(ppm/℃)`）→ 建议 `39.2168` |
| r3 | 二次标定 | **`39.2168`** | **`16.7775 µm`** | **`-0.2225 µm`** | **`CONVERGED`** |

---

## 3. 门禁 DOE 批量对比结果（`Core-A` vs `Core-B`，两温度分列不加权）

### `CALIBRATED` — `25 ℃`

| Leg | `uz_range_um` | `signed_bow_um` | 网格节点 | 标定状态 | `forced` |
|---|---:|---:|---:|---|---|
| `Core-B` | `20.7080 µm` | `-19.4572 µm` | `3339` | `CALIBRATED` | `False` |
| `Core-A` | `26.4837 µm` | `-23.4712 µm` | `3339` | `CALIBRATED` | `False` |

### `CALIBRATED` — `250 ℃`

| Leg | `uz_range_um` | `signed_bow_um` | 网格节点 | 标定状态 | `forced` |
|---|---:|---:|---:|---|---|
| `Core-B` | `10.9900 µm` | `+0.3848 µm` | `3339` | `CALIBRATED` | `False` |
| `Core-A` | `16.7775 µm` | `+8.0798 µm` | `3339` | `CALIBRATED` | `False` |

---

## 4. 全套离线质量闸门状态（2026-12-29）

| 套件 | 命令 | 结果 |
|---|---|---|
| Bridge & SDK | `python -X utf8 ai_controller/test_ansys_client.py` | **5/5 OK** |
| `sip-to-anf` | `python -X utf8 skills/sip-to-anf/scripts/check_all.py` | **`[ALL GREEN]`** |
| `warpage-atoms` | `python -X utf8 skills/warpage-atoms/scripts/check_all.py` | **`[ALL GREEN]`** |
| `warpage-tune` | `python -X utf8 skills/warpage-tune/scripts/check_all.py` | **`[ALL GREEN]`** |
| `warpage-study` | `python -X utf8 skills/warpage-study/scripts/check_all.py` | **`[ALL GREEN]`** |

## 5. 真机验证捕获并固化的关键经验

1. **ED 改值后必刷 WB 侧 `Model.Refresh()`**：复用已打开的 Mechanical 2020 R2 窗口时，`ed_set_cte_point()` 后必须调用 WB 侧 `sync_and_open_mechanical()`（`model_comp.Refresh()`），绝不能依赖 Mechanical 内旧内存缓存（亦严禁调用会冻死 UI 的 `RefreshMaterials`）。
2. **`Zero-Thermal-Strain Reference Temperature` 写入位置**：WB 2020 R2 中它位于 `Coefficient of Thermal Expansion` 属性下的 `SheetName="Zero-Thermal-Strain Reference Temperature"`。
3. **组件路径体名匹配**：SpaceClaim 组件内实体在 Mechanical 中名为 `Comp_EMC\EMC`，配材映射需兼容短名匹配。
4. **反力哨兵值过滤**：`reader.GetResult("F")` 对无约束节点返回 `Infinity`，需过滤 `NaN/Inf/>1e20`。
5. **单一 `ThermalCondition` 实测闭环**：跨 11 次连续温度切换求解，`TC_count` 始终严格为 `1`。
