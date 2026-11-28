# HermiteTwin-Uni · Low-Cost (<$200) Desktop Multi-View & Force-Gauge Real-to-Sim Capture Bench SOP

本指南用于搭建一套总预算 **< \$200（约 ¥950–¥1,300）** 的桌面级多视角视觉 + 数显推拉力计真值采集平台，配合 `scripts/run_real_bench_pipeline.py` 一键完成 **多机标定 → 3D 软管与 Brazier 椭圆压扁三角化 → 视觉+力学联合 Real-to-Sim 辨识 → 未见管径/未见载荷 Zero-Shot 泛化评测**，可直接生成 SIGGRAPH / SIGGRAPH Asia Table 3 物理实验数据。

---

## 1. 硬件采购清单（BOM，总计约 ¥1,050 / \$145）

| 序号 | 器材 | 推荐规格 / 型号 | 数量 | 参考单价 | 用途 |
| :--- | :--- | :--- | :---: | :---: | :--- |
| 1 | 智能手机（或 1080p60 USB 摄像头） | 现有 2–3 台手机（锁定焦距+曝光）或罗技 C920/UVC 摄像头 | 2–3 | ¥0（已有）或 ¥220×2 | 正面 + 顶斜 60°–90° 双/三视角拍摄，正交视角可直接测 Brazier 椭圆长短轴 |
| 2 | 桌面小型三脚架 + 手机夹 | 25 cm 桌面金属小三脚架 | 3 | ¥25×3 = ¥75 | 固定三机位，保证标定后相机外参不动 |
| 3 | **USB 数显推拉力计** | 智取 ZHIQU HP-50 / SF-50 / 山度 SH-50（量程 `0–50 N`，精度 `0.01 N`，带 USB 串口连续输出） | 1 | ¥320 | 实测三橄榄玻璃宝塔嘴插入/拔脱力曲线 `F(t)` 与软管屈曲载荷 |
| 4 | 手动丝杠直线滑台 | 行程 `100 mm` 铝合金丝杠滑台（可装夹推拉力计） | 1 | ¥180 | 匀速直线拉拔三橄榄宝塔嘴，提供精确位移刻度 `disp_mm` |
| 5 | 硼硅玻璃三橄榄宝塔嘴 + 硅胶/乳胶软管套装 | 玻璃冷凝管宝塔嘴（OD 7–9 mm）+ 医用琥珀色乳胶管（ID 6 mm / OD 8 mm & OD 9.5 mm 两种壁厚） | 1 套 | ¥55 | 训练集管径 vs Zero-Shot 未见管径对比 + $\mu\approx 0$ 肥皂水润滑反事实测试 |
| 6 | 哑光中性背景垫 + 补光灯 | 深灰/黑色哑光桌垫 + 小型 LED 常亮补光灯 | 1 | ¥80 | 避免玻璃反光过曝、让琥珀色/彩色硅胶管 HSV 轮廓一刀切干净 |
| 7 | **A4 300-DPI ChArUco 标定垫** | 由本仓库 `run_real_bench_pipeline.py --generate-board` 自动生成，普通激光打印机 **100% 实际尺寸** 打印并贴平在硬纸板上 | 1 | **¥0** | 统一全球公制坐标系（`100.0 mm` 卡尺校验尺确保零缩放误差） |

---

## 2. 十分钟采集标准流程（SOP）

### Step 1：打印并校验 ChArUco 标定垫
```bash
python scripts/run_real_bench_pipeline.py --generate-board --out-dir ./my_bench_run
```
打印 `hermitetwin_a4_charuco_300dpi.pdf`（务必选 **Actual Size / 100%**），用直尺量底部的 `100.0 mm` 校验条误差 `< 0.5 mm`。将其平放于桌面中心。

### Step 2：布设 3 台手机机位与时间同步
- **Cam 0（正前微俯）**：距离桌面中心 `~45 cm`，俯角 `25°`，完整拍到 ChArUco 标定板与软管侧面弯曲曲线；
- **Cam 1（侧斜 45°–60°）**：与 Cam 0 夹角 `55°–75°`，用于高精度 3D 三角化；
- **Cam 2（高位俯拍 70°–85°）**：从上方垂直俯视软管折瘪/打结面，**与 Cam 0 形成近似正交视图，直接量出 Brazier 椭圆压扁后的长轴 $2a$ 与短轴 $2b$**！
- **时间同步**：三台手机同时开始录 `1080p 30fps`（关闭自动对焦/防抖裁切），开始实验前在镜头前**清脆拍手一次**（或快速闪一次手机手电筒），管线自动用 `estimate_audio_clap_offsets_s` 或 `detect_flash_sync_frames` 对齐到 `< 8 ms`！

### Step 3：拍摄 3 组 SIGGRAPH 物理实验
1. **Exp R0（标定 10 秒）**：三机同时拍摄平放的 ChArUco 标定垫 1 秒，再把标定板在视野内轻缓倾斜 5–6 个角度（可同时算出内参畸变 + 全局外参，重投影误差 `< 0.35 px`）。移走标定板（勿碰三脚架！）。
2. **Exp R1（空心硅胶管悬臂/折瘪弯曲 — 视觉辨识 $E$）**：
   - 左侧夹紧软管，末端依次挂 `50 g`、`100 g` 砝码或做大角度对折折瘪再撒手回弹，全程三机同步录像。
3. **Exp R2（三橄榄玻璃宝塔嘴拔脱 — 推拉力计联合辨识 $\mu$ + Zero-Shot）**：
   - 将推拉力计通过 USB 接入电脑，运行串口采集：
     ```bash
     python scripts/run_real_bench_pipeline.py --record-force --port COM3 --duration 15 --out-csv ./my_bench_run/force_train.csv
     ```
   - 摇动丝杠滑台匀速将套入 25 mm 的 **OD 8 mm 干燥软管** 从三橄榄玻璃宝塔嘴匀速拉脱，记录 `force_train.csv`（训练集）。
   - **Zero-Shot 测试集**：换一根同材质但**壁厚不同（OD 9.5 mm）**的软管重测一次拔脱力峰值，另做一次**涂抹肥皂水/甘油（$\mu\to 0$）**对比，记录 `force_zeroshot.csv`。

### Step 4：一键跑通全自动标定 + 联合辨识 + Zero-Shot 报告
```bash
python scripts/run_real_bench_pipeline.py \
  --calib-dir ./my_bench_run/calib_imgs \
  --trial-dir ./my_bench_run/trial_bent_imgs \
  --force-csv ./my_bench_run/force_train.csv \
  --zeroshot-force-csv ./my_bench_run/force_zeroshot.csv \
  --out-dir ./my_bench_run/results
```
管线自动输出：`calibration_rig.json`、`real2sim_sysid_report.json` 与论文级多视角叠加图 + 力曲线对比图。

