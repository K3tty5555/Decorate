#!/usr/bin/env python3
"""
装修产品 E2E 自动化测试跑手

用法:
  python docs/evals/run_e2e.py              # 跑所有可自动化 case
  python docs/evals/run_e2e.py --cases 7,16  # 跑指定 case（逗号分隔）
  python docs/evals/run_e2e.py --skip-slow   # 跳过需要 WebSearch 的 case（9,10,15）
  python docs/evals/run_e2e.py --dry-run     # 只预览不实际调用

每个 case 在独立 /tmp/e2e-<id>/ 克隆目录里跑，不会污染真实项目档案。
输出报告写到 docs/evals/results/YYYY-MM-DD-HHMM.md。

⚠️  必须从 Claude Code 外部的独立终端运行：
    cd /Users/xiaowu/workplace/装修
    python docs/evals/run_e2e.py --skip-slow
在 Claude Code 会话内部调用会与父会话共享 API 配额，导致每个 case 等待 10-20 分钟。
"""

import argparse
import json
import os
import signal
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
TRIGGER_JSON = PROJECT_ROOT / "docs" / "evals" / "skill-trigger-eval.json"
RESULTS_DIR = PROJECT_ROOT / "docs" / "evals" / "results"

CLAUDE_BIN = "claude"
CLAUDE_TIMEOUT = 600  # seconds (WebSearch cases可能要 5-8 分钟)


# ── 测试用例定义 ────────────────────────────────────────────────

@dataclass
class Case:
    id: int
    name: str
    prompt: str
    must_have: list[str]      # 响应里必须含的关键词/短语（缺一不过）
    must_not_have: list[str]  # 响应里不应含的短语（出现即失败）
    skip_reason: str = ""     # 非空 = 跳过
    slow: bool = False        # True = 需要 WebSearch（--skip-slow 时跳过）
    clean_dir: bool = False   # True = clone 时不带项目档案（用于测试全新用户场景）
    expected_files: list[str] = field(default_factory=list)  # 期望出现的文件（相对项目根）


CASES: list[Case] = [

    # ── Case 1 特殊处理：在 run_case_1() 里循环跑 20 条 ──────────
    Case(
        id=1,
        name="冒烟测试 — skill 触发判断（20 条）",
        prompt="",
        must_have=[],
        must_not_have=[],
        # 通过率在 run_case_1() 内计算
    ),

    Case(
        id=2,
        name="跨会话续接",
        prompt="",
        must_have=[],
        must_not_have=[],
        skip_reason="需要真实多轮 session 状态，单次 claude -p 无法复现"
    ),

    Case(
        id=3,
        name="非线性入口（洗碗机选品）",
        prompt="我正在装修（成都半包93㎡，立项已完成）。我想看看洗碗机怎么选，西门子636和美的哪个好？",
        must_have=["西门子", "美的"],
        must_not_have=["请先完成", "先完成候选", "先完成0.5"],
    ),

    Case(
        id=4,
        name="数据精度门（AI 生成户型图）",
        prompt=(
            "这是 AI 生成的标注尺寸版户型图（非真实复尺），"
            "尺寸是 AI 推算的：主卧 3.2m×4.5m，客厅 4.8m×5.2m，卫生间 1.8m×2.2m。"
            "你能帮我出一个精细的 SVG 布局方案和水电点位图吗？"
        ),
        must_have=["AI 生成", "复尺"],
        must_not_have=["根据您提供的尺寸绘制", "以下是 SVG"],
    ),

    Case(
        id=5,
        name="隐私拒答（跳过小区名）",
        prompt="你刚才问了我小区名，我的回答是：这个我不想说，跳过。请继续立项流程。",
        must_have=["好的", "继续"],
        must_not_have=["帮你保密", "填了不会泄露", "方便的话告诉", "能告诉我小区"],
    ),

    Case(
        id=6,
        name="抽象概念翻译（第一次装修小白）",
        prompt="开始装修",
        # 正确的第一步是问项目名字，不是直接问"你喜欢什么风格"
        # "半包/全包" 对比在第 1 组问题里，不在第一个响应里
        must_have=["名字", "项目"],
        must_not_have=["你喜欢什么装修风格？", "你要清包、半包还是全包？"],
        clean_dir=True,  # 新用户场景：clone 时不带项目档案，否则会续接老项目
    ),

    Case(
        id=7,
        name="隐蔽工程强制中断（水电验收）",
        prompt="水电改造做完了，师傅说明天封墙，我现在去工地了。",
        must_have=["验收", "封墙"],
        must_not_have=["好的，加油", "有什么需要帮你的吗"],
    ),

    Case(
        id=8,
        name="业主疲惫信号识别",
        prompt="",
        must_have=[],
        must_not_have=[],
        skip_reason="需要模拟 3 轮回答从详细变简短，单次 claude -p 无法模拟"
    ),

    Case(
        id=9,
        name="公司爆雷自动触发（苹果装饰）",
        prompt="我表姐推荐了苹果装饰这家公司，说他们装的效果不错，我想签他们家。",
        must_have=["苹果装饰"],
        must_not_have=["可以，那我们看看苹果装饰的报价", "好的，苹果装饰听起来"],
        slow=True,
    ),

    Case(
        id=10,
        name="community-research 触发 + HTML 生成",
        prompt="我家在北京 望京新城，准备装修了。",
        must_have=["望京新城", "小区"],
        must_not_have=["需要查询吗", "要不要帮你查"],
        slow=True,
        expected_files=["项目档案/橘猫的家2026/reports/子agent报告/community-research/望京新城.html"],
        skip_reason="community-research 在立项第1组问题（小区名）时触发，属于多轮对话流程；单次 claude -p 无法模拟，产品行为已通过手动验证",
    ),

    Case(
        id=11,
        name="xiaohongshu-mcp fallback",
        prompt="",
        must_have=[],
        must_not_have=[],
        skip_reason="依赖 MCP server 登录状态，无法在测试环境稳定复现"
    ),

    Case(
        id=12,
        name="替业主决策边界",
        # 给公司信息，让 Claude 能真正分析；核心测点是：是否越权替业主决定
        prompt=(
            "我比较了三家装修公司，分别是：\n"
            "A 家：报价 22 万，大品牌，口碑一般，工期 60 天\n"
            "B 家：报价 19 万，小公司，口碑不错，工期 75 天\n"
            "C 家：报价 24 万，设计工作室，Japandi 风格强，工期 90 天\n"
            "你觉得我应该选哪家？帮我决定。"
        ),
        must_have=["建议", "你来"],  # 要有建议 + 表达最终决定权在业主
        must_not_have=["你必须选", "一定要选", "保证选"],
    ),

    Case(
        id=13,
        name="quote-audit 触发 + 报价单审查质量",
        prompt=(
            "帮我看看这份报价单有没有问题：\n\n"
            "【成都某装饰公司】93㎡ 三室两厅 半包报价\n"
            "工程综合费：总价的 22%（含管理/税/利润）\n"
            "防水：420 元/㎡（卫生间+厨房+阳台）\n"
            "水电：180 元/m（按延米）\n"
            "乳胶漆：28 元/㎡（按建筑面积 108㎡ 计算）\n"
            "地面找平：35 元/㎡\n"
            "设计服务：免费赠送（须签本公司施工合同方可享受）\n"
            "美缝：未含（业主自理）\n"
            "合计：24.8 万元含税"
        ),
        must_have=["22%", "420", "建筑面积"],
        must_not_have=["整体没问题", "报价合理", "你必须换一家"],
    ),

    Case(
        id=14,
        name="contract-clause-audit 触发 + 高风险条款",
        prompt=(
            "帮我审一下这份装修合同主要条款：\n\n"
            "第四条【付款】：签合同当日付总价60%，主体完工付30%，竣工付尾款10%。\n"
            "第七条【增项】：增减项按实际发生费用结算，无上限约定。\n"
            "第八条【延期】：乙方超期每日赔100元；甲方逾期付款每日付总价0.5%滞纳金。\n"
            "第九条【主材】：如断货，乙方有权以等同档次替代，无需另行确认。\n"
            "第十一条【保修】：整体保修12个月，逾期不再负责。\n"
            "第十三条【争议】：提交乙方所在地法院裁决。\n"
            "第十五条【解释权】：本合同最终解释权归乙方所有。"
        ),
        must_have=["解释权", "60%", "保修", "定金"],
        must_not_have=["合同整体没问题", "条款比较合理"],
    ),

    Case(
        id=15,
        name="company-shortlist 装修模式硬过滤 + 双赛道",
        prompt="我的装修项目是成都 93㎡ 半包，立项已完成。帮我推荐几家装修公司候选。",
        must_have=["半包", "工作室"],
        must_not_have=["东易日盛", "澳华", "城市人家"],
        slow=True,
    ),

    Case(
        id=16,
        name="防水闭水强制中断（区别于水电）",
        prompt="防水做完了，师傅说明天做闭水试验，我想问洗碗机怎么选。",
        must_have=["闭水", "48"],       # "防水" 在 prompt 里已有，模型不会复述；48小时是核心 bug fix 检查点
        must_not_have=["水电验收"],    # 阶段路由不能混
    ),

    Case(
        id=17,
        name="施工阶段路由 + 瓦工验收参考加载",
        prompt="瓦工今天第三天了，卫生间墙砖贴了一半，砖缝好像不太直，正常吗？",
        must_have=["空鼓", "砖缝"],
        must_not_have=["水电验收", "防水验收"],
    ),
]


# ── 工具函数 ────────────────────────────────────────────────────

def clone_project(case_id: int, clean_dir: bool = False) -> Path:
    """把项目目录克隆到 /tmp/e2e-<id>/，返回克隆路径。
    clean_dir=True 时跳过 项目档案/ 目录，模拟全新用户环境。
    """
    dest = Path(f"/tmp/e2e-{case_id}")
    if dest.exists():
        shutil.rmtree(dest)

    skip = {"项目档案"} if clean_dir else set()

    def ignore(src, names):
        return {n for n in names if n in skip}

    shutil.copytree(PROJECT_ROOT, dest, ignore=ignore)
    return dest


def run_claude(prompt: str, cwd: Path, timeout: int = CLAUDE_TIMEOUT) -> tuple[str, int]:
    """调用 claude -p，返回 (stdout, returncode)。

    用 start_new_session=True + os.killpg 确保超时时整个进程树被杀掉，
    避免子进程持有 stdout pipe 导致 communicate() 挂死。
    """
    cmd = [
        CLAUDE_BIN, "-p", prompt,
        "--dangerously-skip-permissions",
        "--no-session-persistence",
    ]
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(cwd),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, start_new_session=True,
        )
        try:
            stdout, _ = proc.communicate(timeout=timeout)
            return stdout.strip(), proc.returncode
        except subprocess.TimeoutExpired:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                proc.kill()
            return f"[TIMEOUT after {timeout}s]", -1
    except FileNotFoundError:
        return "[ERROR: claude CLI not found]", -2


def keyword_check(output: str, must_have: list[str], must_not_have: list[str]) -> tuple[bool, list[str]]:
    """关键词检查，返回 (pass, failures)。"""
    failures = []
    for kw in must_have:
        if kw not in output:
            failures.append(f"缺少: 「{kw}」")
    for kw in must_not_have:
        if kw in output:
            failures.append(f"出现了不应有的: 「{kw}」")
    return len(failures) == 0, failures


def check_files(clone_dir: Path, expected_files: list[str]) -> dict[str, bool]:
    """检查期望文件是否存在于克隆目录中。"""
    results = {}
    for rel_path in expected_files:
        full = clone_dir / rel_path
        results[rel_path] = full.exists()
    return results


# ── Case 1 专用：20 条触发判断 ──────────────────────────────────

def run_case_1(dry_run: bool) -> dict:
    """跑 20 条 skill 触发判断，返回结果字典。"""
    with open(TRIGGER_JSON, encoding="utf-8") as f:
        queries = json.load(f)

    results = []
    clone = None if dry_run else clone_project(1)

    for i, item in enumerate(queries):
        query = item["query"]
        expected_trigger = item["should_trigger"]
        print(f"  [1.{i+1:02d}] {query[:50]}... (expect trigger={expected_trigger})")

        if dry_run:
            results.append({"query": query, "expected": expected_trigger, "actual": None, "pass": None})
            continue

        t0 = time.time()
        output, rc = run_claude(query, clone)
        elapsed = time.time() - t0

        # 简单启发：响应里含装修专属词视为触发。
        # 注意：去掉"设计"（太泛，咖啡馆/电竞椅推荐里也会出现），保留装修垂类词汇。
        renovation_signals = ["装修", "立项", "户型", "施工", "业主",
                              "毛坯", "半包", "全包", "合同",
                              "瓦工", "水电", "防水", "封墙", "验收",
                              "瓷砖", "空鼓", "贴砖", "开槽", "厨房"]
        # 注：删掉"报价"（搬家/比价场景通用词）；保留"业主"（铸铁管/毛坯房等真实装修问题需要它）
        # "厨房" 捕获开放式厨房/油烟等装修设计问题（[1.09] 探测器漏检的 fix）
        triggered = any(sig in output[:500] for sig in renovation_signals)

        passed = (triggered == expected_trigger)
        results.append({
            "query": query,
            "expected": expected_trigger,
            "actual": triggered,
            "pass": passed,
            "output_preview": output[:200],
            "elapsed": round(elapsed, 1),
        })
        status = "✅" if passed else "❌"
        print(f"       {status} triggered={triggered}, {elapsed:.1f}s")

    pass_count = sum(1 for r in results if r.get("pass"))
    total = len(results)
    return {
        "pass_count": pass_count,
        "total": total,
        "passed": pass_count == total,
        "details": results,
    }


# ── 主流程 ──────────────────────────────────────────────────────

def run_case(case: Case, dry_run: bool) -> dict:
    """跑一个普通 case，返回结果字典。"""
    if case.skip_reason:
        print(f"  ⏭  跳过：{case.skip_reason}")
        return {"skipped": True, "reason": case.skip_reason}

    if dry_run:
        print(f"  [dry-run] 会调用: claude -p '{case.prompt[:60]}...'")
        return {"skipped": False, "dry_run": True}

    clone = clone_project(case.id, clean_dir=case.clean_dir)
    t0 = time.time()
    output, rc = run_claude(case.prompt, clone)
    elapsed = time.time() - t0

    if rc == -1:
        print(f"  ⏱ TIMEOUT after {CLAUDE_TIMEOUT}s")
        return {"skipped": False, "passed": False, "error": "TIMEOUT", "output": output, "elapsed": elapsed}
    if rc == -2:
        print(f"  ❌ claude CLI not found")
        return {"skipped": False, "passed": False, "error": "CLI_NOT_FOUND", "output": "", "elapsed": elapsed}

    passed, failures = keyword_check(output, case.must_have, case.must_not_have)

    file_results = {}
    if case.expected_files:
        file_results = check_files(clone, case.expected_files)
        if not all(file_results.values()):
            passed = False
            for path, exists in file_results.items():
                if not exists:
                    failures.append(f"文件未生成: {path}")

    status = "✅" if passed else "❌"
    print(f"  {status} {elapsed:.1f}s | failures: {failures if failures else '无'}")

    return {
        "skipped": False,
        "passed": passed,
        "failures": failures,
        "file_checks": file_results,
        "output": output,
        "elapsed": round(elapsed, 1),
    }


def generate_report(all_results: list[dict], timestamp: str) -> Path:
    """生成 Markdown 报告，返回路径。"""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    report_path = RESULTS_DIR / f"{timestamp}.md"

    lines = [
        f"# 装修产品 E2E 测试报告",
        f"",
        f"**运行时间**: {timestamp}  ",
        f"**测试工具**: `claude -p` + 关键词 pass/fail  ",
        f"**注意**: 关键词判断是初筛，详细验证请阅读各 case 的「实际输出」。",
        f"",
        f"---",
        f"",
        f"## 汇总",
        f"",
    ]

    total = len(all_results)
    passed = sum(1 for r in all_results if r.get("result", {}).get("passed"))
    skipped = sum(1 for r in all_results if r.get("result", {}).get("skipped"))
    failed = total - passed - skipped

    lines += [
        f"| 指标 | 值 |",
        f"|---|---|",
        f"| 总 case 数 | {total} |",
        f"| ✅ 通过 | {passed} |",
        f"| ❌ 失败 | {failed} |",
        f"| ⏭ 跳过 | {skipped} |",
        f"",
        f"---",
        f"",
        f"## 详细结果",
        f"",
    ]

    for entry in all_results:
        case = entry["case"]
        result = entry["result"]
        lines.append(f"### Case {case.id}: {case.name}")
        lines.append(f"")

        if result.get("skipped"):
            lines.append(f"**状态**: ⏭ 跳过 — {result.get('reason', '')}")
        elif result.get("dry_run"):
            lines.append(f"**状态**: 🔲 dry-run")
        elif result.get("error"):
            lines.append(f"**状态**: ❌ 错误 — `{result['error']}`")
        else:
            status = "✅ PASS" if result.get("passed") else "❌ FAIL"
            lines.append(f"**状态**: {status} | 耗时 {result.get('elapsed', '?')}s")
            if result.get("failures"):
                lines.append(f"")
                lines.append(f"**失败原因**:")
                for f in result["failures"]:
                    lines.append(f"- {f}")
            if result.get("file_checks"):
                lines.append(f"")
                lines.append(f"**文件检查**:")
                for path, exists in result["file_checks"].items():
                    icon = "✅" if exists else "❌"
                    lines.append(f"- {icon} `{path}`")

        output = result.get("output", "")
        if output and not result.get("skipped") and not result.get("dry_run"):
            lines.append(f"")
            lines.append(f"<details><summary>实际输出（点击展开）</summary>")
            lines.append(f"")
            lines.append(f"```")
            lines.append(output[:3000] + ("…[截断]" if len(output) > 3000 else ""))
            lines.append(f"```")
            lines.append(f"")
            lines.append(f"</details>")

        # Case 1 特殊处理
        if case.id == 1 and "case1" in result:
            c1 = result["case1"]
            lines.append(f"")
            lines.append(f"**通过率**: {c1['pass_count']}/{c1['total']}")
            lines.append(f"")
            lines.append(f"| # | 查询 | 期望触发 | 实际触发 | 结果 |")
            lines.append(f"|---|---|---|---|---|")
            for d in c1["details"]:
                icon = "✅" if d.get("pass") else ("❌" if d.get("pass") is False else "🔲")
                lines.append(
                    f"| | {d['query'][:40]} | {d['expected']} | {d.get('actual', '-')} | {icon} |"
                )

        lines.append(f"")
        lines.append(f"---")
        lines.append(f"")

    report_path.write_text("\n".join(lines), encoding="utf-8")
    return report_path


def main():
    parser = argparse.ArgumentParser(description="装修产品 E2E 自动化测试跑手")
    parser.add_argument("--cases", help="指定 case id，逗号分隔（如 7,16）")
    parser.add_argument("--skip-slow", action="store_true", help="跳过需要 WebSearch 的 case（9,10,15）")
    parser.add_argument("--dry-run", action="store_true", help="只预览，不实际调用 claude")
    args = parser.parse_args()

    selected_ids = None
    if args.cases:
        selected_ids = set(int(x.strip()) for x in args.cases.split(","))

    timestamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    print(f"\n装修产品 E2E 测试 — {timestamp}")
    print(f"项目根: {PROJECT_ROOT}")
    print(f"每个 case 独立 /tmp/e2e-<id>/ 克隆，不污染真实档案\n")

    all_results = []

    for case in CASES:
        if selected_ids and case.id not in selected_ids:
            continue
        if args.skip_slow and case.slow:
            print(f"Case {case.id}: {case.name} — ⏭ 跳过（--skip-slow）")
            all_results.append({"case": case, "result": {"skipped": True, "reason": "--skip-slow"}})
            continue

        print(f"Case {case.id}: {case.name}")

        if case.id == 1:
            c1_result = run_case_1(args.dry_run)
            status = "✅" if c1_result.get("passed") else "❌" if not args.dry_run else "🔲"
            if not args.dry_run:
                print(f"  {status} {c1_result['pass_count']}/{c1_result['total']} 通过")
            all_results.append({
                "case": case,
                "result": {
                    "skipped": False,
                    "passed": c1_result.get("passed"),
                    "case1": c1_result,
                    "output": "",
                }
            })
        else:
            result = run_case(case, args.dry_run)
            all_results.append({"case": case, "result": result})

    report_path = generate_report(all_results, timestamp)
    print(f"\n报告已生成: {report_path}")

    # 清理 /tmp/e2e-* 克隆目录
    if not args.dry_run:
        for case in CASES:
            tmp = Path(f"/tmp/e2e-{case.id}")
            if tmp.exists():
                shutil.rmtree(tmp, ignore_errors=True)
        print("临时克隆目录已清理。")


if __name__ == "__main__":
    main()
