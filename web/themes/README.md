# 样式修改说明书

开发者与 AI 请优先阅读 [主题开发指南](../../docs/主题开发指南.md)：包含加载契约、页面地图、完整图谱变量、可复制模板、AI 任务描述和验收清单。

最后核对：2026-12-16。

## 选择主题

打开「程序设置 → 外观」，选择主题后点击「应用主题」。当前页面会自动重新加载，打开的其他页面在刷新后使用新主题。该设置对同一档案库服务下的项目生效，不改变独立画布的主题。

也可以手动编辑项目根目录 `config.json`，保存为 UTF-8：

```json
{
  "theme": "cathedral-glass"
}
```

- `cathedral-glass`：暮光回廊，包含背景图、磨砂玻璃样式、侧栏指针光效和点击扩散光波。点击页面或按钮可看到冰蓝光环，约 0.85 秒后消失。若系统启用了减少动态效果，则不显示光波。
- `default`：只加载系统基础样式。
- `apple`：Apple 风格，跟随系统明暗外观，支持自定义背景。
- `liquid-glass`：液态玻璃，包含悬浮导航、透明材质、边缘高光和指针柔光，跟随系统明暗外观，支持自定义背景。参数及与原生材质的区别见 [主题说明](liquid-glass/README.md)。
- 不提供配置文件、缺少 `theme`、设置为 `null`、空字符串或纯空格：使用默认基础样式，不加载主题目录中的 CSS/JS；保存过自定义背景时会额外加载背景外链。
- `cathedral-glass` 仅在显式配置时启用，不是系统默认回退主题。
- 自定义主题：将文件夹名填写到 `theme`，仅使用英文字母、数字、短横线或下划线。

手动修改配置、新增或删除主题文件后刷新页面即可，无需重启。目录不可用会记录日志并退回基础样式。配置文件不应填写接口密钥。

## 自定义背景与锁定

在外观中选择支持自定义背景的主题，选择 PNG、JPEG、WebP 或 GIF 图片（最大 4 MiB），预览后点击「应用主题」。勾选「移除已保存的背景图片」并应用可恢复主题自带背景。图片在本机配置中保存，同一服务的项目共用；切换到不支持背景的主题会暂时隐藏图片，切回来时恢复。

主题可以用根目录 `theme.json` 声明是否允许背景修改：

```json
{ "label": "我的主题", "allow_custom_background": true }
```

缺少清单或未明确写 `true` 时不开放背景修改。基础样式和现有内置主题均已支持。需要锁定主题和背景时，在已有 `config.json` 中添加 `"allow_theme_changes": false`；界面和 API 都会禁止修改。手动改为 `true` 并刷新后解锁。完整接口和保存规则见 [开发指南](../../docs/主题开发指南.md)。

所有主题的侧边栏滚动条均隐藏，长导航仍可正常滚动。

## 一套主题一个文件夹

```text
web/themes/
  cathedral-glass/
    10-cathedral-glass.css
    20-graph.css
    30-effects.js
    40-click-wave.css
    40-click-wave.js
    cathedral-background.jpg
  my-theme/
    10-colors.css
    20-layout.css
    30-effects.js
    images/background.jpg
```

返回档案页面 HTML 时递归扫描已选目录。CSS 和 JS 按相对路径名称排序，以标准外链方式加载；其他文件作为图片、字体等配套资源按引用读取，不会将图片或说明书当代码执行。未选中的主题不会自动加载。

CSS 在 `web/css/style.css` 之后覆盖相同规则，不删除基础样式、不创建动态 style 标签。CSS 使用相对路径即可，如 `url('./images/background.jpg')`。同一属性优先级相同时，后加载的文件优先。

JS 通过独立 `defer` 脚本加载，不会替换应用脚本。使用普通浏览器脚本格式，推荐以立即执行函数包裹，避免全局变量冲突。应用部分内容为异步生成，建议采用事件委托。原生 ES 模块请用动态 `import()` 引用；被递归加载的每个 `.js` 都会独立执行，请勿将仅供导入的模块也保存为 `.js`，可改用 `.mjs` 并主动导入。

## 可修改的样式

| 内容 | 变量或选择器 | 可调整项 |
| --- | --- | --- |
| 页面底色、文字 | `--paper`、`--ink`、`--muted` | 背景、主文字、辅助文字颜色 |
| 卡片与强调色 | `--panel`、`--line`、`--accent`、`--pale`、`--red` | 面板、边框、强调、选中、错误颜色 |
| 磨砂参数 | `--glass`、`--glass-blur`、`--glass-radius` | 透明度、模糊半径、圆角 |
| 背景图 | `body::before` | 图片路径、遮罩、缩放、位置 |
| 顶栏 | `.site-head`、`.brand` | 高度、间距、背景、品牌字体 |
| 悬浮侧栏 | `.shell`、`#side`、`.current-project` | 宽度、悬浮距离、内边距、滚动高度 |
| 项目切换 | `.site-head a[href="/projects.html"]` | 统一使用顶部「项目」按钮；侧栏 `.current-project` 只显示名称，不再有切换按钮 |
| 角色列表 | `.character-grid`、`.character-card`、`.character-results`、`.character-name-cover` | 数量提示、长名称截断；卡片封面固定 108px，选择图片不改变尺寸 |
| 角色详情 | `.character-profile-layout`、`.character-profile-side`、`.character-identity`、`.character-basics`、`.character-narratives`、`.character-wardrobe` | 身份与资料、服装与设定分区；1000px/600px 适配，详情封面独立为 220px |
| 导航 | `.nav-btn`、`.nav-btn.active`、`.nav-section` | 选中效果、按钮间距、图标 |
| 全局按钮 | `button`、`.button`、`.primary`、`.danger` | 圆角、磨砂、边框、悬停和禁用状态 |
| 输入控件 | `input`、`textarea`、`select` | 背景、文字、圆角、提示文字 |
| 资料卡片 | `.panel`、`.tile`、`.project-card` | 卡片背景、边框、阴影、间距 |
| 媒体详情 | `.media-detail`、`.media-detail-info`、`.media-associations` | 栏宽、信息行距、关联项间距 |
| 剧情详情 | `.story-detail-cards`、`.prose` | 卡片间距、正文字号和行高 |
| 关系图谱 | `--graph-edge`、`--graph-selected`、`--graph-label`、`--graph-label-bg`、`--graph-node`、`--graph-node-border`、`--graph-node-text`、`--graph-text`、`--graph-muted`、`--graph-group-fill`、`--graph-group-border` | 关系线、箭头、选中高亮、标签、节点与分组边框；模板见 `20-graph.css` |
| 时间线 | `.world-events` | 时间轴、节点、事件卡片 |
| 弹窗 | `dialog`、`dialog::backdrop` | 面板、遮罩、圆角 |
| 手机布局 | `@media (max-width: 760px)` | 导航展开、单列布局、留白 |
| 页面特效 | 主题 `.js` 与配套 CSS | 指针反馈、动画、交互装饰 |

主题应适配全部角色页签和角色详情新布局，不再依赖旧 `.profile-portrait` 或 `.detail-line` 作为角色档案布局入口。详细选择器与可复制示例见开发指南第 5 节。

## 修改示例

```css
/* 提高磨砂透明度，并放大圆角按钮。 */
:root { --glass: rgba(24, 38, 51, .52); --glass-blur: 24px; }
button, .button { border-radius: 16px; }
/* 换背景，路径相对于当前 CSS 文件。 */
body::before { background-image: linear-gradient(#0004, #0008), url('./images/background.jpg'); }
```

## 失败处理

基础样式始终加载。主题资源请求失败、JS 抛错不会阻止其他样式和应用脚本加载。无效 CSS 声明由浏览器忽略。有效但不合适的 CSS、修改应用 DOM 或长时间阻塞的 JS 仍可能干扰界面，建议先在副本预览。出现问题时，将 `theme` 改为 `default` 并重启即可恢复。主题脚本具有页面访问能力，仅使用可信的本地脚本。
