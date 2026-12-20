# M3 前端盖提案 CAD 工作页

在启用本机提案的工作台中，打开「前端盖设计 · 提案」。页面使用 [DesignEditor.tsx](../frontend/src/DesignEditor.tsx) 和 [designEditor.css](../frontend/src/designEditor.css)。主线 R04 设计与历史归档仍走只读页。

## 从 4 mm 到提案 R05

1. 在「特征与历史」选「加强筋厚度」。公开端盖使用示例铝，SolidCraft 的 `ribThickness` 控制八条径向加强筋的宽度。只开放从 4 mm 改为 5 mm。
2. 选「5 mm」先试改。尚未保存时，视口和质量继续标明 R04。可撤销、重做，或点参数窗的叉放弃本次修改。此时用页内「返回关系图」可选择保存草稿并返回、放弃修改并返回或取消。
3. 点「保存草稿」或参数窗的勾。等 SolidCraft 完成重建、重开和 STEP 回读。重建失败时先点「恢复编辑」，再检查参数并重新保存。恢复动作不会自行重建。
4. 重新打开同一提案，核对草稿编号、原生件、STEP、来源摘要和材料版本。用「版本对比」核对体积和质量变化。点「放弃草稿」还需另行确认。取消保留草稿。
5. 点「发布 R05」，在确认窗核对提案号、草稿号和摘要，再点「确认发布 R05」。取消不写入。发布后从「进入 CAE」查看八孔安装模态。此时 CAD 为 R05，CAE 仍用 R04，主线保持 4 mm。采用、预检、人工复核和提交分别在 CAE 处理。

## 接口与防错

- 组件使用 [IterationProps](../frontend/src/iteration.ts)。写入仅经 `act`。保存调用 `edit` 并传入 `{ rib_mm: 5 }`。放弃、发布和失败恢复依次对应 `discard`、`publish`、`retry`。控制器绑定提案、预期版本及草稿号。显示状态以回读为准，发布前检查草稿来源、参数和摘要。提案、版本或草稿改变会使旧确认失效。
- CAD 模型取自当前提案的 `/api/iteration/model/cad`。除通用 `SurfaceModel` 字段外，[显示面导出](../scripts/m3_surface.py)附带 `revision` 与 `step_sha256`。缺失或不符时停止显示并禁用发布。没有新草稿时不读取历史 R05。
- 复用 `ModalViewport` 和 `useCamera`，始终以几何模式显示。平移、旋转、指针缩放、线框、场景树显隐、孔壁高亮和剖切都不改变工程。剖切只裁剪三角面，不封口。单独查看加强筋使用本模板盘面上方的原始三角面。孔位标注用于定位，求解支承须在 CAE 中单独核对。
- 已保存草稿由提案工作区恢复。试选和撤销记录仅存在于打开的 CAD 标签中。页内返回有未存检查，直接关闭全局标签或切换提案由工作台管理，当前组件无法拦截这两种卸载。

## 本地检查

从 CE 根目录运行类型检查。下列两个脚本保存在本机窗口 04 的临时目录，使用已有依赖和离线 Chromium，不启动服务。先运行第一项生成独立公开件及验证记录，再用第二项检查异常与取消路径。

```powershell
node .\frontend\node_modules\typescript\bin\tsc -p frontend --noEmit
node E:\VibeCAE\tmp\ce-m3\w04\live.mjs
node E:\VibeCAE\tmp\ce-m3\w04\check.mjs
```

| 验证范围 | 结果 |
| --- | --- |
| 界面演练 | 按 [CAD 原型](E:/VibeCAE/tmp/ce-r05/visual-ref/doc-3-cad.png)核对 1440 × 880 和 1280 × 720 的工作台。另查 680 和 390 像素宽度的组件容器。窄窗自动收起两棵树。 |
| 受控回调 | `check.mjs` 用新提案的显示面与设计记录，验证暂存、撤销重做、放弃、取消、延迟回读、失败恢复、过期确认、错版或缺失摘要、平移退出、指针缩放和孔位浏览。没有生成模拟频率。 |
| 本机 CAD 专项 | `live.mjs` 加载工作台和控制器，经离线进程适配器调用本地提案逻辑。实际从 R04 原生件改参，经 SolidCraft 重开、Gmsh 回读、刷新恢复、取消发布和再次确认发布。设计质量由 180.7794 g 变为 183.6306 g，草稿与发布件的原生件和 STEP 摘要分别一致。写入仅有一次改参、一次发布。进入 CAE 后读取 R04，`adopted=false`，`review` 和 `result` 均为空。 |
| 未覆盖 | HTTP 传输、正式工作台全局关页保护、实际支承复核、预检、人工签署、求解与独立参照验收。专项验证只涉及公开单实体、示例铝和八孔场景。 |

本轮本地记录见[动作清单](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/checked.json)、[提案快照](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/proposals/P0001/state.json)、[草稿重开](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/reopened.png)、[发布确认](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/confirm.png)、[发布后 CAD](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/compact.png)和[进入 CAE](E:/VibeCAE/tmp/ce-m3/w04/proposal-1797692336561/cae.png)。复跑会另建目录。

## 开发依据

采用本地 [产品文档源文件](E:/VibeCAE/vibe-engineering-docs/docs/产品文档源文件/)中的《两阶段开发路线》§2、《MVP 开发计划 v2.7》§3、§4 M3–M5、§6、《工程空间与工作页 v2.7》“在 CAD 里试改加强筋厚度”“从 CAD 提交到一项仿真的复算”及 §7–8、《产品需求文档 v2.7》§2.2、§5、T07、T10、T11 和《第一版开工终审 v2.7》工作页终审、§2–3。视口组织参考 Vibe-CAE 的 ModelView，直接使用 CE 已有渲染器。
