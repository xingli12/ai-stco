# Ansys 2020 R2 安装目录：APDL 示例宏库、GUI 导览与命令词典使用手册

> 配套文档：[ansys_2020r2_install_resources.md](ansys_2020r2_install_resources.md)（资源总清单）
> 探索对象：`D:\ProgramData\ANSYS Inc\v202\ansys`（Mechanical APDL 产品目录）
> 探索日期：2026-12-27

本文档收录从安装目录中提取的**可直接使用的示例内容**：358 个 APDL 宏的完整清单与分组、Mechanical Toolbar 官方工作流导览全文、单文件闭环示例 `plate.mac` 全文，以及 `msgtxt` 命令词典的检索方法。

---

## 1. APDL 宏库 —— `ansys\apdl\`（358 个文件，完整清单见附录 A）

### 1.1 启动定制示例 —— `start.ans` 节选

ANSYS 启动自动执行的定制脚本（官方注释版，去掉 `!` 即生效）：

```apdl
!/NOPR                            ! Suppresses printout of the START.ANS file
! Suggested ANSYS abbreviations for the Toolbar:
!*ABBR,REPLOT  ,/REPLOT           ! Replots the last graphics display
!*ABBR,ISO     ,/VIEW,,1,1,1      ! Changes the view to isometric
!*ABBR,FRONT   ,/VIEW,,0,0,1      ! Changes the view to front view
!*ABBR,VECTOR  ,/DEVICE,VECT,ON   ! Specifies vector mode for graphics displays
!*ABBR,RASTER  ,/DEVICE,VECT,OFF  ! Specifies raster mode for graphics displays
!*ABBR,NOERASE ,/NOERASE          ! Does not erase the screen between plots
!*ABBR,ERASE   ,/ERASE            ! Erases the screen between plots
```

同目录还有 `info.ans`（显示 ANSYS 版本信息的官方样例）、`exunit.ans`、`start.dsp`（对话框定制）。这四组文件展示了 ANSYS 定制机制的三件套：`*ABBR`（工具栏缩写）、`/NOPR`（静默）、启动钩子。

### 1.2 性能计时宏范式 —— `_SOLVE.MAC` 全文（10 行，最简计时模板）

```apdl
! ANSYS $RCSfile: _SOLVE.MAC,v $
! Modified on $Date$
! Source ID = $Revision$
*get,cpu1,      active,,time,cpu
*get,wall1,     active,,time,wall
SOLVE
*get,cpu2,      active,,time,cpu
*get,wall2,     active,,time,wall
cp_solve =  cpu2  - cpu1
wl_solve = (wall2 - wall1)*3600
```

计时范式 = `*get,...,time,cpu`（CPU 秒）/ `*get,...,time,wall`（墙钟秒），包裹目标命令。注意 `_MSOLVE.MAC` 用的是增强版：三段子求解器序列 `SFSCALE/DSCALE/FSCALE + SOLVE` 一次跑三个工况并计时——**多工况批量循环求解的官方写法**。

### 1.3 宏清单分组索引（速查）

完成宏看附录 A 全清单。按前缀/功能速查：

| 前缀/关键词 | 功能域 |
|--------------|--------|
| `_` 开头（13 个） | 计时/绘图/求解钩子宏（`_SOLVE` `_SET` `_EPLOT` `_GPLOT` `_PLDISP` `_PLSIGE` `_PLTEMP` `_MSHEND` `_MODEND` `_MSOLVE` `_SLVEND` `_TBGEN` `_TIMSTR` `_BENCHRP` `_BENCHWEBRP`） |
| `A*`（30+） | 任意瞬态/谐波分析链（ANBUILD/ANDISP/ANSANIM/ANPOST/ANTIME…）、Aqwa/ASAS 互导 |
| `CYCSUP*`（25 个） | 循环对称全链路（准备/求解/扩展/力/用户求解器） |
| `MT*`（60+） | **Mechanical Toolbar 胶水宏**：MTLOAD/MTENVADD/MTCHGMSH/MTRESET/MTRESUME/MTPLOT… |
| `MAG*`/`EM*`/`HH*` | 电磁场求解链 |
| `HF*` | 高频电磁（扫频/功率/参数） |
| `PILE*`（12 个） | 土-结构相互作用（桩基）全链 |
| `QA*`（30+） | **质量保证（Quality Assurance）**：QAMESH/QAGETGEO/QAMIN/QAMAX/QAVTST… |
| `RM*` | 缩减/模态（模态叠加、振型提取） |
| `TZ*` | T 区建模（TZZ/网域） |
| `UX*`/`PL*` | 后处理与绘图 |

---

## 2. Mechanical Toolbar 官方工作流导览 —— `docu\en-us\tours\`（31 个 .rc）

以下是从 `.rc` 导览脚本中提取的**官方分步工作流文本**（去掉 DSL 标记，\t = 制表符，\{BODY1\} 等为样式标记）。

### 2.1 总览（`mt_mt_construc.rc`）

> **Running an Analysis** —— 使用 Mechanical Toolbar 运行分析，五大步骤：
> 1. Specify analysis settings.（指定分析设置）
> 2. Import and define the model.（导入并定义模型）
> 3. Apply loads and boundary conditions.（施加载荷与边界条件）
> 4. Solve the analysis.（求解）
> 5. Review the results.（查看结果）

### 2.2 Model 页（`mt_mo_*.rc`）

**导入与定义模型**：Import the model → Defeature the model（去特征） → Set model attributes.
**导入模型步骤**：1. Select the correct system/units → 2. Select import options.
**去特征步骤**：1. Select the clean-up tool → 2. Remove（去除）多余特征.
**设置模型属性七步**：1. 选单元形状（以单元形状为中心）→ 2. 给所选区域赋单元 → 3. 选材料 → 4. 赋材料 → 5. 设整体单元尺寸（Element Size）→ 6. 现在给模型划分网格 → 7. 指定高级网格设置.
**Model Tab 用法**：Import the model → Defeature the model → Set model attributes.

### 2.3 Load 页（`mt_lo_*.rc`）

**环境（Environment）管理四级操作**：

* **新建环境**：1. Click New Environment... → 2. Enter the new environment name → 3. Click OK.
* **复制环境**：1. Click Copy Environment... → 2. Select the environment you want to copy → 3. Type the name of the new → 4. Click OK.
* **删除环境**：1. Click Delete Environment... → 2. Select the environment you want to delete → 3. Click OK.
* **重命名环境**：1. Click Rename Environment... → 2. Select the environment → 3. Type the new name → 4. Click OK.

**施加载荷四步**：1. Define an environment → 2. Select a load state → 3. Apply the loads → 4. Assign model symmetry.（模型对称性）
**加/删边界条件**：Click the Add B.C. button / Delete B.C. button.

### 2.4 Settings 页（`mt_se_*.rc`）

设置分析类型（Analysis Type）、单元类型（Material/Structural/…）、单元尺寸（Element Sizes/System/Setup/Environment 分层管理）、单位系统（Unit System）。

### 2.5 Solve 页（`mt_so_solve.rc`）

> **Solving the Analysis** —— 点击 Solve Problem 按钮开始求解当前 Load 页所选环境。**如果模型还没划分网格，Mechanical Toolbar 会在此时自动划分网格**。求解结束后，**Mechanical Toolbar 会自动打开 Results 页并显示默认结果云图**。

### 2.6 Results 页（`mt_re_*.rc`）

可以绘制（Plot）、查询（Query）、动画（Animate）、列表（List）结果。

> 项目结合点：五步总览与本项目五阶段验证向导一一对应；"未划网格自动补齐"是 AI 接管前的官方容错语义，可在 Agent prompt 中引用。

---

## 3. 命令帮助词典 —— `docu\en-us\msgtxt`（约 12.5 万行纯文本）

**格式**：`命令名.消息编号` 紧邻 `{{ 帮助文本 }}` 块。典型样例：

```
AGraphDisplay.5000
{{
No areas selected to display.  The %C1 command is ignored.
}}
SOLID185. Verify results carefully.
```

### 3.1 检索用法

```bash
# 按命令名查帮助（含错误提示）
rg "^SOLID185\.|SOLID185\. " "D:/ProgramData/ANSYS Inc/v202/ansys/docu/en-us/msgtxt"

# 查所有出现某命令的行
rg "SOLID185" msgtxt

# 统计命令条目规模
rg -c "" msgtxt        # ≈ 125689 行
```

### 3.2 配套文件

| 文件 | 说明 |
|------|------|
| `ansys.def` | 消息分类定义（Information/Note/Warning/Error） |
| `msgidx`、`msgfnm`、`msgcat` | 二进制索引/文件名/分类，**不可直接读**，只能通过 `msgtxt` 全文检索 |

> 注意：`msgtxt` 主要是**错误提示与命令说明**库，不是完整的语法手册；完整语法需 ANSYS Help（`ansys.exe -doc` 或 Help 菜单）。但对 AI 命令生成场景，"官方对命令的措辞"已足够有价值。

---

## 4. 单文件闭环示例 —— `ansys\data\models\plate.mac`（全文）

官方"单文件最小示例"：参数化 → 前处理建网格 → 边界条件 → 求解 → 后处理提取极值。适合作为桥接打通后的**第一个冒烟测试用例**：

```apdl
!
! Define the APDL parameters
LENGTH    = 100.0
YOUNG     = 210000.0
THICKNESS = 1.0
FORCE     = 100.0
DENSITY   = 8.0e-6
!
! PREPROCESSING
! ==============
/PREP7
/title,Simple plate with single force load
!
! Define the Material properties
! ------------------------------
MP,EX,  1,YOUNG
MP,NUXY,1,0.3
MP,DENS,1,DENSITY
!
! Define element type and properties
! ----------------------------------
et,1,shell181
KEYOPT,1,3,2
SECTYPE,1,SHELL
SECDATA,THICKNESS
!
! Build up the geometry of the plate
! Keypoints
k,1,   0.0,   0.0
k,2,LENGTH,   0.0
k,3,LENGTH,LENGTH
k,4,   0.0,LENGTH
!
! Area
A,1,2,3,4
!
! Mesh definitions and meshing of area
LSEL,ALL
lesize,all,,,16
amesh,all
FINISH
!
! BOUNDARY CONDITIONS AND SOLVE
! =============================
/SOLU
!
! kinematic boundary conditions
! select the nodes at x=0.0 and fix them
nsel,s,loc,x,0.0,0.0
D,ALL,ALL,0.0
!
! select the nodes at x=100.0 and fix them
nsel,s,loc,x,LENGTH,LENGTH
D,ALL,ALL,0.0
!
! select the center node and apply single force
nsel,s,loc,x,0.5*LENGTH,0.5*LENGTH
nsel,r,loc,y,0.5*LENGTH,0.5*LENGTH
F,ALL,FZ,FORCE
allsel
!
! Solve the problem
SOLVE
FINISH
!
! POSTPROCESSING AND DIG OUT RESULT PARAMETERS
! =============================================
/POST1
/dsc,,10.0
PLNSOL,U,Z,0,1
!
! Retrieve maximum deflection
nsel,all
! Sort the displacements at nodes in ascending
! order according to absolute values
nsort,U,Z,1,1
! Dig out the maximum absolute displacement
*get,MaxDeflection,sort,0,max
!
! select the nodes at the constrained edges
nsel,s,loc,x,0.0
nsel,a,loc,x,LENGTH,LENGTH
! Sort the stresses at nodes in ascending
! order according to absolute values
nsort,S,EQV,1,1
! Dig out the maximum absolute stress
*get,MaxStress,sort,0,max
```

**教学要点**（AI 生成 APDL 时可直接复用这套骨架）：

1. **参数全部顶格定义**（LENGTH/YOUNG/FORCE），改参数不改结构——参数化建模入口；
2. **三个分屏纪律**：`/PREP7`（前处理）→ `/SOLU`（求解）→ `/POST1`（后处理），`FINISH` 收尾；
3. **单元链**：`ET,1,SHELL181` + `KEYOPT` + `SECTYPE/SECDATA`（壳单元厚度走 SECT 而非 KEYOPT）；
4. **选择集纪律**：`NSEL,S,LOC,X,…` → `D/F` → `ALLSEL`，节点选择用 `LOC` 定位，余弦半径筛选用 `NSEL,R`；
5. **极值提取范式**：`NSORT,U,Z,1,1` 按绝对值升序 → `*get,MaxDeflection,sort,0,max`。`/dsc,,10` 控制云图变形缩放。

---

## 5. 验证案例库 —— `ansys\data\verif\` 入口样例

`vm-nr1677-1-1a-a.dat` 头部（Verification Manual 标准案例）：

```apdl
/COM,ANSYS MEDIA REL. 2020R2 (05/08/2020) REF. VERIF. MANUAL: REL. 2020R2
/verify,vm-nr1677-1-1a-a
/title,vm-nr1677-1-1a-a,NRC Piping Benchmark Problems,Volume 1,Problem 1
/com, Reference: Piping Benchmark Problems NUREG/CR--1677-Vol.1
/com, 	     P.Bezier, M.Hartzman, M.Reich, August 1980
/com,  Elements used: Pipe16, Pipe18 and Mass21
```

用法：以 `/verify,vm-xxx` 开头即注册为验证案例（调用 VM 参考值做比对），适合做求解器精度回归测试。系列文件：`vm-nr1677-*.dat`（NRC 管道基准）、`vm-*.dat`（官方 VM 集）。

---

## 附录 A：`ansys\apdl\` 完整文件清单（358 个）

<details>
<summary>点击展开</summary>

```
_BENCHRP.MAC  _BENCHWEBRP.MAC  _EPLOT.MAC  _GPLOT.MAC  _MODEND.MAC  _MSHEND.MAC
_MSOLVE.MAC  _PLDISP.MAC  _PLSIGE.MAC  _PLTEMP.MAC  _SET.MAC  _SLVEND.MAC
_SOLVE.MAC  _TBGEN.MAC  _TIMSTR.MAC
AANIM.MAC  ABBC.MAC  ABELEM.MAC  ABELEM10.MAC  ABELEM4.MAC  ABELEM8.MAC
ABELSET.MAC  ABEXTRACT.MAC  ABMATPROP.MAC  ABNODE.MAC  ABNSET.MAC  ABSURF.MAC
ABTOANS.MAC  ABTYPE.MAC  ABWARN.MAC  ADAMS.MAC  ADAPT.MAC  ADAPTD.MAC  ADPT.MAC
AFSURF.MAC  AL110WA.MAC  AMCONNECT.MAC  ANADAPT.MAC  ANBUILD.MAC  ANCD.MAC
ANCNTR.MAC  ANCONT.MAC  ANCUT.MAC  ANDATA.MAC  ANDISP.MAC  ANDSCL.MAC  ANDYNA.MAC
ANEX.MAC  ANFLOW.MAC  ANFRAM.MAC  ANHARM.MAC  ANISOS.MAC  ANMAC.MAC  ANMODE.MAC
ANMRES.MAC  ANPOST.MAC  ANPRES.MAC  ANSANIM.MAC  ANSTOAQWA.MAC  ANSTOASAS.MAC
ANTIME.MAC  ANUSER.MAC  ANWALK.MAC  APPLYD.MAC  APPLYF.MAC  AREMCN90.MAC
AREMESH.MAC  AREMESH2.MAC  AREMESHCN.MAC  ARENLAD.MAC  ASECTTOASAS.MAC  AXI.MAC
BEARINGROMAC.MAC  BEMCAP.MAC  BEMCAPG.MAC  BIN7.MAC  BLK7.MAC  BSRF.MAC  CFG7.MAC
CHK_DIAG_MAT_MSUP.MAC  CHK_DIAG_MAT_MSUP_BOTH.MAC  CHKMODAL.MAC  CHKMSH.MAC
CKELM.MAC  CLRMSHLN.MAC  CMATRIX.MAC  CMPIVOT.MAC  CNT7.MAC  CRITICALSPEEDMM.MAC
CRITSPEEDMAP.MAC  CRPLOT.MAC  CSOLVE.MAC  CT2OPT.MAC  CTMESH.MAC  CTMESH_S.MAC
CTMESH_SH.MAC  CTMESH_SQ.MAC  CTMESH_T.MAC  CTMESH_TH.MAC  CTMESH_TQ.MAC  CTMOPT.MAC
CURR2D.MAC  CWZDELE.MAC  CYCGEN.MAC  CYCMSUPAEROCOEFFS.MAC  CYCMSUPAEROMAT.MAC
CYCMSUPCMMPREP.MAC  CYCMSUPCOMPMODES.MAC  CYCMSUPCYCXPAND.MAC
CYCMSUPCYCXPANDCOMPLX.MAC  CYCMSUPCOMPMAT.MAC  CYCMSUPDBLXPAND.MAC
CYCMSUPEOALIAS.MAC  CYCMSUPMISTMATFORM.MAC  CYCMSUPNODECONVERT.MAC
CYCMSUPSOLVE.MAC  CYCMSUPTWFORCE.MAC  CYCMSUPUSERSOLVE.MAC  CYCMSUPUSERXPAND.MAC
CYCMSUPXPANDUSYMCMPLX.MAC  CYCSOL.MAC  D2D3INTF.MAC  DCVSWP.MAC  DEFPL.MAC
DISKFIT.MAC  DMPEXT.MAC  EDPC.MAC  EDPL.MAC  EDTP.MAC  EMAGERR.MAC  EMF.MAC
EMFN.MAC  EMFT.MAC  EMTGEN.MAC  ERRRES.MAC  ESSOLV.MAC  exunit.ans  FIELD.MAC
FLUXV.MAC  FMAG_SUM.MAC  FMAGBC.MAC  FMAGSUM.MAC  FMGN.MAC  FMODIF.MAC  FOR2D.MAC
FORCES.MAC  FSELECT.MAC  FSSOLV.MAC  FSSPARM.MAC  FXC7.MAC  G7ASPEC.MAC  G7EANGL.MAC
G7ELENG.MAC  G7ESTRA.MAC  G7EVOLU.MAC  G7EWARP.MAC  G7FAREA.MAC  GENGEAR27.MAC
GETCMCC.MAC  GETMASSSUMMARY.MAC  GMATRIX.MAC  HEX2PYR.MAC  HFEREFINE.MAC  HFFAR2.MAC
HFMODPRT.MAC  HFOUTP.MAC  HFPARM.MAC  HFPCSWP.MAC  HFPOWER.MAC  HFSWEEP.MAC
HFVSWP.MAC  HMAGSOLV.MAC  HRCPLX.MAC  IMPD.MAC  IMPORTBEARING1.MAC  info.ans
JPGPRF.MAC  LFSURF.MAC  LMATRIX.MAC  LMATRIXW.MAC  LNK7.MAC  LOADHB.MAC  LSSOLV.MAC
MADAPT.MAC  MAGLIB.MAC  MAGSOLV.MAC  MAKEFIELDS.MAC  MAKEFKW.MAC  MDPLOT.MAC  MMF.MAC
MODCYC.MAC  MODFUL.MAC  MODROM.MAC  MPFERRITE.MAC  MPTOOL.MAC  MSTOLE.MAC  MT_VAVOL.MAC
MTALOAD.MAC  MTBCSYMB.MAC  MTBODYLD.MAC  MTCHGMSH.MAC  MTCHKBC.MAC  MTCSYS.MAC
MTCUTBC.MAC  MTDPTOCH.MAC  MTDUMPENV.MAC  MTDUMPLD.MAC  MTDUMPSH.MAC  MTENVACT.MAC
MTENVADD.MAC  MTENVCMP.MAC  MTENVCPY.MAC  MTENVDEL.MAC  MTENVPRP.MAC  MTENVPTH.MAC
MTEXFAC.MAC  MTFACET.MAC  MTIMPORT.MAC  MTINIT.MAC  MTJPEG.MAC  MTKLOAD.MAC  MTLLOAD.MAC
MTLOAD.MAC  MTMATADD.MAC  MTMATCPY.MAC  MTMATDEF.MAC  MTMATL.MAC  MTMESHP.MAC
MTMKCONT.MAC  MTMRCHKZ.MAC  MTPARTS.MAC  MTPLOT.MAC  MTPLTTYP.MAC  MTPRTMAS.MAC
MTREPORT.MAC  MTRESDB.MAC  MTRESET.MAC  MTRESUME.MAC  MTRMSPC.MAC  MTRSTENV.MAC
MTRSTNAM.MAC  MTSETUP.MAC  MTSHAPE.MAC  MTSHPADD.MAC  MTSHPCPY.MAC  MTSHPSET.MAC
MTSOLVE.MAC  MTSWITCH.MAC  MTSYMCUT.MAC  MTTO_ANS.MAC  MTTRANBC.MAC  MTTRAND.MAC
MTTRANF.MAC  MTTRANTH.MAC  MTUNITS.MAC  MULTIPRO.MAC  NDSURF.MAC  NDVOLRAT.MAC
OUTAERO.MAC  PARTSEL.MAC  PERBC2D.MAC  PEXAUTO.MAC  PILECALC.MAC  PILEDISPSET.MAC
PILEGEN.MAC  PILELOAD.MAC  PILEMASS.MAC  PILERUN.MAC  PILESEL.MAC  PILESTIF.MAC
PLB7.MAC  PLF2D.MAC  PLG7.MAC  PLIMITS.MAC  PLSP.MAC  PLVFRC.MAC  PLVJ3D.MAC
PMGTRAN.MAC  PMLMSH.MAC  POWERH.MAC  PROFF.MAC  PRTTOCMP.MAC  PSWITCH.MAC  PYR2TET.MAC
QAACLNUP.MAC  QACMPGEO.MAC  QACOMP.MAC  QAEND.MAC  QAFSUM.MAC  QAGETELM.MAC
QAGETGEO.MAC  QAHEX2PYR.MAC  QAHEX2TET.MAC  QAHEX2WEG.MAC  QALGET.MAC  QAMAX.MAC
QAMESH.MAC  QAMIN.MAC  QANGET.MAC  QAONERR.MAC  QAPRVAR.MAC  QAQAD2TRI.MAC
QAVTST.MAC  QAVTTH.MAC  QFACT.MAC  QSENERGY.MAC  QUALITY.MAC  RACE.MAC  REFLCOEF.MAC
report.lib  report_pds.lib  RESCOMBINE.MAC  RMDMPEXT.MAC  RMEXPAND.MAC  RMFLVEC.MAC
RMFSMP.MAC  RMMSELECT.MAC  RMNDISP.MAC  RMNEVEC.MAC  RMSH2D2.MAC  RTPARM.MAC
SENERGY.MAC  SETNPROC.MAC  SLIDVEL.MAC  SLV7.MAC  SPADP.MAC  SPARM.MAC  SPFSS.MAC
SPMODPRT.MAC  SPSCAN.MAC  SPSWP.MAC  SPSWPVT.MAC  SRCS.MAC  SSLN.MAC  start.ans
start.dsp  SWITCH2D.MAC  TBFPLOT.MAC  TLSPRM.MAC  TMPEXT.MAC  TORQ2D.MAC  TORQC2D.MAC
TORQSUM.MAC  TRANSMIT.MAC  TZAMESH.MAC  TZDELE.MAC  TZEGEN.MAC  uadapt.mac
umptool.mac  UXC7.MAC  UXE7.MAC  UXP7.MAC  UXS7.MAC  WED2PYR.MAC  WSPRINGS.MAC
WTBCREATE.MAC  XMODCYC.MAC  XTR7.MAC
```

（含 3 个非宏文件：`exunit.ans`、`info.ans`、`start.ans`、`start.dsp`、`report.lib`、`report_pds.lib`、`uadapt.mac`、`umptool.mac`。）

</details>
