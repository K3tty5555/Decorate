---
name: dwg-parser
description: DWG / CAD 文件解析器。解析 AutoCAD DWG 格式的户型图 / 建筑图 / 平面图 / 复尺图 / 测绘图,自动提取真实房间面积+周长+估算尺寸+门窗位置,渲染 SVG 户型图,输出结构化 JSON 数据。**当用户消息中出现 .dwg 文件路径、.dwg 后缀文件名、或提到 "DWG"、"CAD 文件"、"AutoCAD"、"复尺图"、"建筑图电子版"、"测绘图" 时立即调用,无需询问用户。** 适用场景:装修业主解析装修公司复尺图(最常见)、买房看户型图、租房合同附图、建筑专业图纸数据提取。在 macOS 无 brew、无 CAD 软件的环境也能跑(基于 LibreDWG WebAssembly,纯 Node.js)。
---

# DWG / CAD 文件解析器

## 你解决什么问题

中国住宅装修 / 房产场景里,**DWG 是真实数据的金标准**——装修公司激光复尺、开发商建筑图、二手房复测都用 DWG 格式。但 DWG 是 AutoCAD 二进制专有格式,普通环境(macOS 无 CAD 软件)打不开,业主拿到 DWG 文件常常不知道怎么用。

你做的事:**一行命令解析 DWG → 输出"任何人都能看懂"的真实房间数据 + 渲染 SVG 户型图**,无需 AutoCAD / brew / 任何 CAD 工具。

## 触发条件(立即调用,不要问用户)

只要满足以下任一,**立即调用 `run-parse-dwg.sh`**:

1. 用户消息中出现 `.dwg` 文件**路径**(/Users/xx/Downloads/复尺.dwg)
2. 用户消息中出现 `.dwg` 文件**名**("把曙光星城复尺.dwg 解析下")
3. 用户提到关键词:**DWG / CAD 文件 / AutoCAD / 复尺图 / 复尺单 / 建筑图电子版 / 测绘图 / 装修公司给的图**
4. 用户上传 `.dwg` 文件(从对话附件)

**反例(不要触发)**:
- 用户问"AutoCAD 怎么入门"(纯学习,不是要解析文件)
- 用户问"DWG 和 DXF 哪个好"(技术讨论,不是要解析)
- 用户在编程中提到 "dwg" 变量(代码语境)

## 调用方式

```bash
bash <skill-path>/scripts/run-parse-dwg.sh <DWG文件绝对路径> [output_dir]
```

参数:
- `<DWG 文件绝对路径>`:必填
- `[output_dir]`:选填,默认 `<DWG 所在目录>/<basename>-parsed/`

**强烈建议**:如果检测到用户在装修场景(消息提到"装修"、"我家"、"户型"、"复尺",或当前工作目录有 `项目档案/<项目名>/`),**output_dir 设为 `项目档案/<项目名>/户型图/`**——这样输出和装修档案融合,不会碎片化。

### 例子

**装修场景**(用户在装修主 skill 内):
```bash
bash <装修项目>/.claude/skills/dwg-parser/scripts/run-parse-dwg.sh \
  /Users/xx/Downloads/复尺.dwg \
  项目档案/我家2026/户型图/
```

**独立场景**(用户买房看图,没装修上下文):
```bash
bash <装修项目>/.claude/skills/dwg-parser/scripts/run-parse-dwg.sh \
  /Users/xx/Desktop/某楼盘户型.dwg
```
默认输出到 `/Users/xx/Desktop/某楼盘户型-parsed/`。

## 输出文件(共 5 份,在 output_dir 下)

| 文件 | 用途 | 优先报告给用户 |
|---|---|---|
| `summary.txt` | 人类可读摘要(房间面积一览表) | ⭐ 最先读这个,把表给用户看 |
| `rooms.json` | 结构化房间数据(name / area / perimeter / coords / estimatedDim) | 喂给后续 agent 用 |
| `floorplan.html` | 自包含 HTML 渲染图 | ⭐ `open` 打开给用户验证渲染对不对 |
| `floorplan.svg` | 单独的 SVG 文件 | 嵌入其他 HTML 时用 |
| `dwg-data.json` | 完整原始数据(线条 / 折线 / 尺寸标注 / 文本) | 深度分析(承重墙厚度 / 门窗位置)用 |

## 调用后必做的 3 件事

1. **读 `summary.txt`,把房间面积报告给用户**——一目了然的面积表
2. **`open <output_dir>/floorplan.html`**——自动打开浏览器让用户验证渲染对不对
3. **跟用户对比"你之前以为的尺寸"**——如果差异大,**优先采信 DWG 数据**。这是 DWG 解析最大的价值

## 输出 HTML 报告（已内置）⭐

子 agent 自带 `floorplan.html` 输出（在 output_dir 下),CSS 内联,自包含。

⚠️ **注意**:当前 floorplan.html 用的是脚本内置的简化样式,**未来计划统一到装修主 skill 的 `assets/styles.css`**(极简日式 + 商务)。如需立即统一,可修改 `scripts/parse-dwg.mjs` 的 `buildSvg()` 函数,把 styles.css 内容内联进去。

## 跟装修主 skill 的协作

如果检测到当前在**装修主 skill 上下文中**(用户使用了装修 skill / 当前目录有 `项目档案/`):

1. **output_dir 自动设为装修项目档案目录**(`项目档案/<项目名>/户型图/`)
2. **解析完成后,引导回主 skill**:输出最后一行
   > 数据已存到 `项目档案/<项目名>/户型图/`。在装修主 skill 里我会基于这份真实数据校准你的需求清单和户型分析,继续装修流程。
3. **同时建议主 skill 更新 02-户型分析.md**(用 DWG 真实数据替换业主示意图数据)

如果是**独立场景**(非装修):
1. output_dir 用默认值
2. 输出最后一行:
   > 数据已存到 `<output_dir>/`。打开 `floorplan.html` 看渲染效果。如果你在装修,可以打开"装修" skill 把这份数据并入项目档案。

## 错误处理

| 错误 | 原因 | 处理 |
|---|---|---|
| `node 没装` | 系统没装 Node.js | 让用户装 Node.js 18+(`brew install node` 或访问 nodejs.org) |
| `Failed to parse DWG` | DWG 文件损坏或版本不支持 | 尝试用 AutoCAD / 浩辰 CAD 转存为 2007/2010 老版本 |
| `no room labels found` | DWG 里没有中文房间名标注(可能是建筑施工图) | 退化为只渲染线条,告诉用户"图里没找到房间标签,需要用户确认每个房间位置" |
| `npm install 失败` | 网络不通或 npm 配置有问题 | 让用户先 `npm config set registry https://registry.npmmirror.com` 再重试 |

## 工作原理(对调用方透明,但记录给维护者)

- 基于 [`@mlightcad/libredwg-web`](https://www.npmjs.com/package/@mlightcad/libredwg-web)(LibreDWG 编译的 WebAssembly 版),纯 Node.js 运行
- **不需要 brew、不需要 AutoCAD、不需要 CAD 软件**
- 第一次运行时 wrapper 自动 npm install 到 `~/.cache/zhuangxiu-dwg-parser/`,**不污染 skill 自身目录**
- 解析逻辑:
  1. 读 DWG → 得到所有图形实体(线、折线、文字、尺寸标注)
  2. 找所有"客厅 / 主卧 / 厨房 ..." 等房间名标签
  3. 用 X 坐标聚类找出**包含最多房间标签的簇** = 真正的平面图(DWG 文件常含立面图、详图等其他图块,要剔除)
  4. 每个房间标签 + 它附近 3m 内的"面积/周长"标签关联
  5. 提取该平面图区域的所有线条 / 折线 / 尺寸标注
  6. 渲染 SVG(房间名红色,墙体黑色细线)
  7. 用面积+周长反推房间长×宽(矩形)或标记"不规则"

## 复用价值

这个 skill 不只装修用——

- **装修业主**:解析装修公司复尺图(最高频使用场景)
- **买房用户**:看楼盘建筑图电子版,自己算每个房间真实尺寸
- **租房用户**:房东给的 DWG 户型图,自己确认面积是否虚标
- **建筑专业**:快速从 DWG 提取结构化数据(线条 + 文字 + 尺寸标注)
- **室内设计师**:复用 DWG 数据做布局推演

调用方场景越多,越证明这个能力**适合作为独立子 agent 存在**。
