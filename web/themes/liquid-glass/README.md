# 液态玻璃

在「设置 → 应用设置 → 外观」选择「液态玻璃」并点击「应用主题」。恢复时选择「基础样式」；切换无需重启。也可在已有 `config.json` 中合并 `"theme": "liquid-glass"`。

以 Apple Liquid Glass 为视觉目标，按 [skill-liquid-glass](https://github.com/JUEMING-006/skill-liquid-glass/blob/main/SKILL.md) 的材质和交互规则实现 Web 适配：色彩增强 → 2px 低模糊 → 圆角透镜折射与轻微色散，再叠加边缘高光、内外阴影、按压放大和带阻尼的方向性拖动。系统浅色与深色外观分别使用浅彩与深彩背景，打开页面时切换系统外观即可更新控件和图谱。

该 skill 的 Backdrop 2.0.0 模板面向 Kotlin / Compose Multiplatform。当前应用使用 HTML/CSS/JS，因此没有引入 Compose、Gradle 或 Android RuntimeShader，也没有复制 Kotlin 组件；透镜以独立编写的 SVG 位移滤镜实现。它会采样导航背后的实际页面和自定义背景，再沿圆角边带弯曲背景，前景文字保持清晰。RGB 三通道使用略有差异的位移强度，模拟玻璃边缘色散；仅顶栏与侧栏使用此效果，正文卡片使用更实的磨砂材质，避免长列表产生大量滤镜。

这是 Web 近似实现，不能保证与原生 Apple Liquid Glass 或 skill 的 Compose Demo 逐像素一致，也不包含原生材质融合。默认背景由本项目 CSS 渐变生成，没有外部图片、字体或运行时网络依赖；字体优先使用设备系统字体。Skill 作为设计与参数参考，来源为 JUEMING-006/skill-liquid-glass（其声明采用 Apache-2.0，基于 Kyant0/AndroidLiquidGlass）。

## 自定义背景

选择本地 PNG、JPEG、WebP 或 GIF（最大 4 MiB），预览后应用。图片会居中裁切铺满页面。勾选「移除已保存的背景图片」再应用可恢复默认渐变。图片仅存本机 `config.json`，不会写入项目媒体库。切换主题保留图片，未开放背景能力的主题暂时隐藏图片。

主题根目录的 `theme.json` 中 `allow_custom_background` 控制是否允许修改背景；设为 `false` 或删除字段后关闭。要禁止所有外观修改，在根配置中设置 `"allow_theme_changes": false`；改回 `true` 并刷新后解锁。

## 文件与参数

| 文件 | 内容 |
| --- | --- |
| `theme.json` | 中文名称和背景修改能力 |
| `10-colors.css` | 系统明暗语义色、字体及控件参数 |
| `20-components.css` | 控件、卡片、弹窗、详情等组件状态 |
| `25-graph.css` | 项目及项目组图谱的完整配色 |
| `30-material.css` | 透明材质、渐变背景、悬浮布局与兼容降级 |
| `35-refraction.js` | 圆角距离场位移图、RGB 折射滤镜、尺寸缓存和辅助模式降级 |
| `40-light.js` | 鼠标高光、按压放大、tanh 阻尼位移，以及取消/失焦清理 |

可在 `30-material.css` 调整：

- `--liquid-material`：正文面板透明度。
- `--liquid-navigation`：导航面板透明度。
- `--liquid-blur`：导航模糊半径，默认 2px，参考 skill 的低模糊规则。
- `--liquid-content-blur`：正文模糊半径，默认 12px。
- `--liquid-refraction-height`：边缘折射带宽，默认 12px，运行时限制在圆角半径内。
- `--liquid-refraction-amount`：位移滤镜强度，默认 24px，运行时限制在组件短边内；设为 0 并刷新可关闭透镜。
- `--liquid-dispersion`：RGB 折射强度差，默认 1.5px；设为 0 并刷新可关闭色散。
- `--liquid-edge`、`--liquid-shadow`：边缘高光和阴影。
- `--liquid-wallpaper`：默认背景渐变。
- `--custom-background-overlay`：自定义图片遮罩，浅色和深色分别设置。
- `--panel-radius`：面板圆角，默认 24px。

长导航可滚动且不显示滚动条。手机侧栏在正文上方自然展开。按钮按压只做视觉反馈，不阻止业务事件；支持鼠标、键盘和触屏，拖动超过阈值后让触屏继续原生滚动。松开、取消、滚动、失焦或关闭弹窗均清理按压状态。

系统减少动态效果时停止指针高光、按压形变及过渡，保留静态材质；减少透明度或强制颜色模式停用折射。减少透明度或不支持背景模糊时使用实色面板，脚本不可用时保留 CSS 低模糊导航。SVG URL 背景滤镜的实际支持依赖浏览器，主要验证目标为桌面应用使用的 Chromium/Edge。未支持时无需加载额外库。

位移图最长边最多 768px、最多缓存 8 张；只在导航尺寸变化时重新计算。全页最多两条透镜效果链，不为角色卡片逐项创建滤镜。高光在指针事件后合并到一帧更新，没有持续动画循环。

## 验证

运行以下检查，测试使用临时资料库和配置：

```powershell
python -B -X utf8 -m unittest discover -s tests -p test_themes.py -v
python -B -X utf8 -m tests.browser_themes
```

浏览器检查需安装 Playwright 和 Microsoft Edge。覆盖背景预览、上传保存、刷新恢复、移除、超限反馈、锁定与 API 拒绝、侧栏滚动、系统明暗切换、减少动态效果，以及 1440/820/390px 下项目页、设置、角色、角色详情、剧情、时间线、项目图谱、项目组图谱和导入导出页的布局。测试截图通过 `--capture <目录>` 输出，不放进正式资料库。

新增玻璃验证使用临时生成的网格图片，比较启用和关闭透镜后的真实渲染像素，验证背景折射实际生效；同时检查按压和键盘仍能打开原有编辑弹窗、原生触屏滚动不被拦截、窗口缩放不增加滤镜数量、减少透明度/强制颜色停用滤镜，以及可选折射脚本加载失败时界面继续工作。

2026-12-16 验证记录：Windows / Microsoft Edge 无头模式下，54 项布局检查、背景与权限流程、主题单元测试 9 项均通过，无页面脚本错误。Skill 适配后的网格背景对照中，顶栏上缘带有 5874 个像素随透镜启停而变化；鼠标和键盘激活、原生触屏滚动、滤镜数量限制、减少动态效果、模拟减少透明度、强制颜色和折射脚本失败降级均通过。首次完整 Python 测试为 82 项（其中 1 项跳过），随后增加的尺寸边界用例单独通过。尚未在 Safari、Firefox、Apple 原生系统设备或缺少背景模糊支持的实机浏览器上验证。

完整加载契约和开发约束见 [主题开发指南](../../../docs/主题开发指南.md)。
