# 公开端盖 R05 四孔独立工程参照交接

依据[《MVP 开发计划》v2.7 §6.2](../../vibe-engineering-docs/docs/产品文档源文件/Vibe-Engineering-MVP开发计划-v2.7.md#62-实际工程验收与证据)。**独立工程验收待完成。** 这是本机内部检查清单。两次 CalculiX 2.24 实跑均使用 `PYTEST-SIMULATION-ONLY` 模拟确认，无工程师签署或采信。既有结果不能补作计算前约定。

## 工程师待办与缺证

| 顺序 | 操作 | 仍需留存 |
| --- | --- | --- |
| 1　计算前约定 | 固定参照软件和版本。由工程师约定总质量与频率的容差、单位、绝对或相对误差口径，以及振型对应、跨网格映射、近重根和未配对处理方法。 | 具名、注明实际日期的约定。容差和配对判据均待定。 |
| 2　独立建模 | 仅用公开 R05 单实体 STEP 和物理条件起步。筋厚 5 mm，示例铝覆盖全体，E 为 70 000 MPa，泊松比 0.33，密度 2 700 kg/m³，采用 mm、N、MPa、t、s，无外载，求约束模态前六阶。自行选面、划网格、生成输入，不复用自动选面、网格或输入生成逻辑。 | 参照模型、版本、网格与质量检查、输入摘要、原始输出和日志。 |
| 3　复核实际约束 | 在半径 50 mm 的分布圆上自 +Y 向 +X 每 45° 编号。固定 H01、H03、H05、H07 的完整孔壁（半径 4 mm，Z 为 0–6 mm）三个平移自由度。其余四孔无约束。按位置核查实际单元侧、角点和中间节点，检查遗漏、重叠和额外约束。 | 独立选区图、约束清单及与四孔实交 INP 的逐孔对照。异网格按物理覆盖比对。 |
| 4　独立参照比对 | 先核对单位、材料、约束、总质量，分别记录几何质量与求解模型质量。再对照**四孔与独立四孔**前六阶振型，按预先约定配对后比较频率。近重根保留子空间依据，未配对项列为待核。 | 同工况质量差、振型配对依据、逐对频差、偏差解释及工程师结论。 |
| 5　同次读回另存 | 分运行核对工作台与原始 `model.dat` 的六阶 CYCLES/TIME（Hz），误差不得超过原文件显示精度。核对 `model.frd` 与显示振型的运行归属、节点覆盖和相对量标识。 | 各阶原始显示值、工作台值、误差及场核对记录。与第 4 项分开归档。 |

## 本机证据索引

根目录为 `E:\VibeCAE\outputs\Vibe-Engineering-CE\Fixed-Conditions`。两个作业都叫 `J20261219-001`，按复核目录、运行号和摘要联合定位。原始文件位于各目录的 `jobs/J20261219-001/run/<运行号>/ccx/`。

| 工况与复核记录 | 运行号 | review.json SHA-256 |
| --- | --- | --- |
| [四孔 P0001](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/work/validation/P0001/1962c372e916918f/review/review.json) | `Rfukhnj88` | `798f3c0e5533ed996e131566e51345d2a66c4e9208f140d21d73004bb90f79e2` |
| [八孔 P0001](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/work/proposals/P0001/jobs/d017c3e760cbc3ec/review/review.json) | `R01w3zf7t` | `8b0f02b60a44444143d5a80bcf0fefca2df0fbd58fede333319b55d7cf30639f` |

- [四孔源几何](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/work/validation/P0001/1962c372e916918f/review/source/R05.step) SHA-256 为 `14d1fcdc13a462ad19a24eb3f6b04b3d4e6d9ec35d4b7384a25868ffb5072804`。
- [support_report.json](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/support_report.json) 记录同一 C3D10 网格的两份实交 INP 仅差四行边界。四孔 704 个、八孔 1 408 个固定节点六阶位移均为零。释放孔归一化峰值仅供回归。
- [pair.json](../../outputs/Vibe-Engineering-CE/Fixed-Conditions/pair.json) 在八孔与四孔之间仅配到第一阶，四孔第 3、4 阶属近频组。跨工况结果及脚本阈值不能代替独立参照或工程容差。

**§6.2 其余范围**　上述两次均为 R05。两版公开几何独立参照、R04 主线与 R05 提案各自人工复核提交、确认前后及启动摘要一致性仍需另证。故障与恢复、自由模态、干净机器交付按第 3–4 项另验。T01c 如纳入、T01d 按里程碑分别留证。本交接不据此作发布判定。
