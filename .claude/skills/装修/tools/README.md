# 装修 skill 工具集（已迁移到子 agent）

## 历史说明

本目录原本含 `parse-dwg.mjs` + `run-parse-dwg.sh`（DWG 户型图解析）。

**2026-05-08 起**：DWG 解析能力已拆解为**独立子 skill `dwg-parser`**，位于 `<装修项目>/.claude/skills/dwg-parser/`（跟主 skill 同级，作为装修产品的组件之一）。

## 为什么拆出去

DWG 解析满足"独立子 agent 拆解条件"：
- 单点闭环（输入 dwg → 输出报告）
- 不依赖装修档案也能用（买房 / 租房 / 建筑专业都能用）
- 跨场景复用价值大

详见项目根目录 `docs/PRD.md` 第 7 章"产品架构方向"。

## 现在怎么用

### 装修主 skill 内部调用（在户型图采集步骤）
```bash
bash <装修项目>/.claude/skills/dwg-parser/scripts/run-parse-dwg.sh \
  <用户上传的 DWG 路径> \
  项目档案/<项目名>/户型图/
```

### 用户独立调用
用户消息中出现 `.dwg` 文件路径或提到 "DWG / CAD / 复尺图" 等关键词，**dwg-parser skill 会被 Claude 自动触发**，不需要装修主 skill 介入。

## 未来可能再加的工具

如果有"装修场景特有、复用价值低"的工具能力，会回到这个目录。例如：
- 户型方案 SVG 渲染器（基于 DWG 数据 + 业主家具偏好）
- 报价单 OCR 解析器（如果不拆出去做独立子 agent）
- 装修日志生成器（按时间线整理项目档案）

如果某个工具发展成"跨场景复用 + 单点闭环"，会**升级为独立子 agent**。
