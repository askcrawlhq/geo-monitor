"""geo-monitor 的五个命令：demo、init、run、report、import。"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import webbrowser
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import TYPE_CHECKING, Any, Dict, List, Optional, Set, Tuple

from . import __version__
from .analyse import Report, clients_of, headline
from .data import BRANDS, BRANDS_EXAMPLE, ENGINES, PERIODS, QUESTIONS, QUESTIONS_EXAMPLE, REPORTS, Answer, Brand, Period, Problem, brands_of, day_of, engine_name, from_api, new_period, periods, read_answers, read_brands, read_questions, write_table
from .page import render

if TYPE_CHECKING:
    from askcrawl import AskCrawl

DEFAULT_ENGINES = "doubao.app,deepseek.app,yuanbao.app,qwen.app"
KEYS = "https://www.askcrawl.com/zh/console/keys/?utm_source=pypi-geo-monitor"
HOURS = 12  # 刚跑完这么久以内再运行，不当成新的一期。

ABOUT = """问遍豆包、DeepSeek、元宝、千问，看它们推荐谁、用了哪些网页；下周再问一遍，看变了什么。

第一次用，照这个顺序：
  geo-monitor demo            先看一份真实报告，不用 Key，不联网
  geo-monitor init            生成题表和品牌表，换成你自己的
  geo-monitor run             先报价，你同意了才提交；下周再运行一次，自动对比
手里已经有回答：
  geo-monitor import 文件     不用重新采，直接出报告"""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="geo-monitor", description=ABOUT, formatter_class=argparse.RawDescriptionHelpFormatter, add_help=False)
    parser.add_argument("-h", "--help", action="help", help="看这份说明")
    parser.add_argument("--version", action="version", version=f"geo-monitor {__version__}", help="看版本")
    commands = parser.add_subparsers(dest="command", metavar="命令", title="命令")

    def command(name: str, about: str) -> argparse.ArgumentParser:
        made = commands.add_parser(name, help=about, description=about, add_help=False)
        made.add_argument("-h", "--help", action="help", help="看这份说明")
        return made
    demo = command("demo", "出一份真实数据的演示报告：不用 Key，不联网，不花钱")
    command("init", f"在当前文件夹生成 {QUESTIONS} 和 {BRANDS}，里面有填好的例子")
    run = command("run", "把题表问一遍，再出报告：先报价，同意了才提交；断了再运行一次就接着跑")
    run.add_argument("--engines", metavar="平台,平台", help=f"问哪几个平台，默认和上一期一样，第一次是 {DEFAULT_ENGINES}")
    run.add_argument("--samples", type=int, metavar="次数", help="每道题在每个平台问几次，默认和上一期一样，第一次是 3")
    run.add_argument("--max-spend", metavar="美元", help="最多花多少。写了就不再问你，超过它一条都不提交；定时跑要写")
    run.add_argument("--new", action="store_true", help=f"上一期刚跑完不到 {HOURS} 小时，也另开一期（会再收费）")
    report = command("report", "用本机已有的数据重新出报告，不花钱")
    load = command("import", "读手里已有的回答，直接出报告：接口返回的 JSON，或者有“问题、平台、回答”三列的 CSV")
    load.add_argument("files", nargs="+", metavar="文件", help="同一期的一个或几个文件")
    load.add_argument("--date", metavar="日期", help="这批回答是哪天的，例如 2026-12-22；文件里有时间就不用写")
    load.add_argument("--client", default="", metavar="客户", help="这批回答是哪个客户的；文件里有客户这一列就不用写")
    for each in (demo, run, report, load):
        each.add_argument("--open", action="store_true", help="出完报告，用浏览器打开")
    for each in (parser, demo, run, report, load, commands.choices["init"]):
        each._optionals.title = "选项"
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")  # 老的 Windows 终端缺字，也不该因此中断。
    try:
        if args.command == "demo":
            return _demo(args.open)
        if args.command == "init":
            return _init()
        if args.command == "run":
            return _run(args)
        if args.command == "report":
            return _report(args.open)
        if args.command == "import":
            return _import(args)
        parser.print_help()
        return 0
    except Problem as error:
        _say(str(error))
        return 1
    except KeyboardInterrupt:
        _say("\n停下了。已经提交的照常跑，不会丢；再运行 geo-monitor run 就接着跑，不会重复收费。" if args.command == "run" else "\n停下了。")
        return 130


# ---- demo、init ------------------------------------------------------------------------------------------------


def _demo(show: bool) -> int:
    rows = [json.loads(line) for line in (Path(__file__).parent / "demo.jsonl").read_text("utf-8").splitlines()]
    days = sorted({each["at"][:10] for each in rows})
    sides = [(day, [each for each in rows if each["at"][:10] == day]) for day in days]
    brands = [Brand("", name, tuple([name, *forms]), at == 0) for at, (name, *forms) in enumerate([["声阔", "安克", "Soundcore", "Anker"], ["漫步者", "Edifier"], ["华为", "HUAWEI", "FreeBuds"], ["索尼", "Sony"], ["OPPO"], ["Bose"]])]
    made = Report("", sides[1], sides[0], brands, [["三星", "Samsung"], ["小米", "REDMI"]])
    path = Path("geo-monitor-演示报告.html")
    path.write_bytes(render(made, demo=True).encode("utf-8"))
    print(f"这是一份真实数据的演示：{len(made.prompts)} 道买耳机的题，{len(made.engines)} 家国内 AI，问了两期，一共 {len(rows)} 条回答。品牌那一栏拿声阔当“我”。\n")
    print("\n".join(headline(made)))
    print(f"\n完整报告：{path}（用浏览器打开，手机上也能看）\n换成你自己的题：geo-monitor init")
    _open(path, show)
    return 0


def _init() -> int:
    for path, example in ((QUESTIONS, QUESTIONS_EXAMPLE), (BRANDS, BRANDS_EXAMPLE)):
        try:
            write_table(path, example)
            print(f"建好了 {path}")
        except FileExistsError:
            print(f"{path} 已经有了，没有动")
    print(f"""
用 Excel 打开这两张表，把例子换成你的：
  {QUESTIONS}    一行一道题，写成买家会问 AI 的样子。给几个客户做，就把客户名写进“客户”这一列，花费和报告都会分开
  {BRANDS}  自己写“我”，对手写“对手”；别的写法用顿号隔开，出报告时并成一个品牌来数

默认问这四个：豆包 App、DeepSeek App、元宝 App、千问 App，每道题各问 3 次。
手机 App 和网页是两个入口，答案常常不一样：你的客户多用手机就问 App，多用电脑就问网页（--engines doubao.web,deepseek.web,yuanbao.web,qwen.web）。
想看出涨跌是不是真的，一家 AI 至少要 10 道题、每题 3 次。

填好以后：geo-monitor run（先报价，你同意了才提交）
要一把 Key：{KEYS}""")
    return 0


# ---- run -------------------------------------------------------------------------------------------------------


def _run(args: argparse.Namespace) -> int:
    from askcrawl import AskCrawlError, BatchError

    if not QUESTIONS.exists():
        raise Problem(f"这个文件夹里还没有 {QUESTIONS}。先运行 geo-monitor init，把里面的例子换成你的题。")
    questions, brands = read_questions(), read_brands()  # 表写错了，花钱之前就说。
    client = _client()
    if client is None:
        raise Problem(f"还没有 Key。到这里建一把：{KEYS}\n然后在这个终端里运行（Windows 用 set 代替 export）：\n  export ASKCRAWL_API_KEY=你的Key\n想先看看报告长什么样：geo-monitor demo")
    limit = _amount(args.max_spend)
    ran = [each for each in periods() if each.plan]
    last = max(ran, key=lambda each: (str((each.plan or {})["started_at"]), each.order)) if ran else None
    plan: Dict[str, Any] = (last.plan if last else None) or {}
    known: Set[str] = set()

    def note(text: str) -> None:
        if text not in known:  # 报价和提交各算一遍，同一句只说一次。
            known.add(text)
            _say(text)
    try:
        if last and last.unfinished:
            changed = _table_id(questions) != plan["table"] or bool(args.engines) and _engines(args.engines) != plan["engines"] or args.samples not in (None, plan["samples"])
            answer = _old_or_new(last, plan) if changed else "y"
            if not answer:
                return 0
            if answer == "y":  # 上次同意过的上限还算数，接着跑不再问。
                _say(f"{last.label} 那一期还没跑完，接着跑。")
                return _finish(client, last, plan, limit if limit is not None else Decimal(plan["max_spend"]), note, args.open)
        elif last and not args.new and _hours_since(plan["finished_at"] or plan["started_at"]) < HOURS:
            failed = sum(each["status"] == "failed" for each in last.answers())
            if not failed:
                _say(f"{last.label} 这一期刚跑完，没有再提交，没有收费。要现在就另跑一期：geo-monitor run --new")
                return _report(args.open, last)
            _say(f"{last.label} 这一期刚跑完，这次只补没采到的 {failed} 条，别的不再收费。要另跑一期：加 --new")
            return _finish(client, last, plan, limit if limit is not None else Decimal(plan["max_spend"]), note, args.open)

        engines = _engines(args.engines) if args.engines else plan.get("engines") or DEFAULT_ENGINES.split(",")
        samples = args.samples if args.samples is not None else plan.get("samples") or 3
        if samples < 1:
            raise Problem("--samples 要写 1 或更大的整数。")
        today = date.today()
        period = new_period(today.isoformat())
        # 日期写进防重复编号：同一天里就算丢了文件夹再跑，同一期也不会收两次钱；换一天就是新的回答。导入的几期不占编号。
        first = int(today.strftime("%Y%m%d")) * 100 + 1
        run = max([first - 1, *(each.plan["run"] for each in ran if each.plan and each.plan["run"] >= first)]) + 1
        _check_brands(questions, brands)
        quote = client.batch(questions, engines, samples, out=str(period.folder), run=run, on_progress=note)
        most = Decimal(quote.max_charge)
        if limit is None:
            if not sys.stdin.isatty():
                raise Problem(f"只报了价，没有提交，没有收费。同意就加上 --max-spend {quote.max_charge}")
            _say(f"问 {'、'.join(map(engine_name, engines))}，每题各 {samples} 次。没采到的不收费。")
            if _ask(f"最多花 ${quote.max_charge}，开始吗？输入 y 开始，直接回车就取消：") not in ("y", "yes", "是", "好"):
                _say("取消了，没有提交，没有收费。")
                return 0
            limit = most
            if (period.folder / "batch.json").exists():
                raise Problem("等你回答的时候，另一个终端已经开了一期。这次没有提交，没有收费；再运行 geo-monitor run 看它跑到哪了。")
        plan = {"table": _table_id(questions), "engines": engines, "samples": samples, "run": run, "max_spend": str(limit), "started_at": _now(), "finished_at": None}
        if most <= limit:
            period.save("run.json", plan)
        return _finish(client, period, plan, limit, note, args.open, questions)
    except BatchError as error:
        raise Problem(_own_words(str(error))) from None
    except AskCrawlError as error:
        raise Problem(f"接口没有接受：{error.payload.get('message_zh') or error.message}（{error.code}）" + "".join(f"\n  {each}" for each in error.payload.get("problems") or []) + "\n处理好以后再运行 geo-monitor run：已经提交的会接着取，不会重复收费。" + (f"\n这一期一直跑不下去、又不想要了，删掉 {last.folder} 再运行。" if last and last.unfinished else "")) from None
    except OSError as error:  # 断网、超时都在里面。
        raise Problem(f"连不上了：{error}\n已经提交的照常跑，不会丢。再运行 geo-monitor run 就接着跑，不会重复收费。") from None


def _finish(client: "AskCrawl", period: Period, plan: Dict[str, Any], limit: Decimal, note: Any, show: bool, questions: Optional[List[Dict[str, str]]] = None) -> int:
    note("手机 App 一般几分钟回来，个别的要十来分钟。等不及可以关掉，再运行 geo-monitor run 就接着取，不会重复收费。")
    if questions:
        done = client.batch(questions, plan["engines"], plan["samples"], max_spend=str(limit), out=str(period.folder), run=plan["run"], on_progress=note)
    else:
        done = client.batch(str(period.folder), max_spend=str(limit), on_progress=note)
    if "以前就跑过" in done.summary or "had run before" in done.summary:
        _say("有的单子以前就提交过，这次取回的是当时的回答，没有再收钱。下面的花费含当时收的。")
    answers = [each for each in (from_api(dict(row)) for row in done.answers) if each]
    period.save("run.json", {**plan, "max_spend": str(limit), "finished_at": plan["finished_at"] or _now()})
    period.save("answers.json", answers)  # 最后写：有它才算跑完，断在前面就会接着跑。
    counts = {status: sum(each["status"] == status for each in answers) for status in ("answered", "failed", "refused", "no_answer")}
    print(f"\n跑完了：{len(answers)} 条里 {counts['answered']} 条有回答，花了 ${done.charged}。" + (f"{counts['failed']} 条没采到，没收费，{HOURS} 小时内再运行一次 geo-monitor run{f' --max-spend {done.needs_max_spend}' if done.needs_max_spend else ''} 只补这几条。" if counts["failed"] else "")
          + (f"{counts['refused']} 条拒答、{counts['no_answer']} 条没出现 AI 回答，照常收费，不会再问。" if counts["refused"] or counts["no_answer"] else ""))
    if len(done.charged_by_client) > 1:
        print("分客户：" + "，".join(f"{name or '没写客户'} ${amount}" for name, amount in done.charged_by_client.items()))
    _names(period, client)
    code = _report(show, period)
    again = done.next.get("again")
    if again:
        print(f"\n下周原样再跑一期，自动出两期对比（最多 ${again['max_charge']}）：\n  geo-monitor run --max-spend {again['max_charge']}")
        if done.runs_left is not None:
            print(f"这把 Key 剩下的钱还够跑 {done.runs_left} 期。")
    return code


def _names(period: Period, client: "AskCrawl") -> None:
    """读每条回答推荐了谁，免费。读不到的留空，下次出报告再读。"""
    from askcrawl import AskCrawlError

    path = period.folder / "names.json"
    saved: Dict[str, Any] = json.loads(path.read_text("utf-8")) if path.exists() else {"answers": {}, "same": {}}
    jobs: Dict[str, List[str]] = {}
    answers = period.answers()
    for each in answers:
        if each["status"] == "answered" and each["job_id"] and each["names"] is None:
            jobs.setdefault(str(each["job_id"]), []).append(each["id"])
    if not jobs:
        return
    _say("正在认每条回答推荐了谁（免费）……")
    lost = 0
    for job, ids in jobs.items():
        for some in (ids[at:at + 20] for at in range(0, len(ids), 20)):
            try:
                client.recommendations(job, some)
            except AskCrawlError:
                lost += len(some)
            except OSError:  # 断网了，后面的也不用试。
                _say("连不上，先不认了。联网后运行 geo-monitor report 会接着认。")
                return
        try:
            read = client.recommendations(job)  # 整个任务一起读，同一个名字的写法才是并好的。
        except (AskCrawlError, OSError):
            continue
        saved["answers"].update({one["answer_id"]: [{"name": name["name"], "recommended": name["recommended"]} for name in one["names"]] for one in read["answers"] if one["names"] is not None})
        for owner in clients_of([each for each in answers if each["job_id"] == job]):
            # 名字和写法按客户分开存：一家的报告里，不能出现别家回答里的名字。
            said = {one["name"] for each in answers if each["client"] == owner for one in saved["answers"].get(each["id"], [])}
            kept = saved["same"].setdefault(owner, [])
            kept += [each for each in ([item["name"], *item["variants"]] for item in read["summary"]) if each[0] in said and each not in kept]
        period.save("names.json", saved)
    if lost:
        _say(f"有 {lost} 条没认出推荐了谁，报告里会写明。再运行 geo-monitor report 会接着认。")


# ---- report、import ---------------------------------------------------------------------------------------------


def _report(show: bool, now: Optional[Period] = None) -> int:
    """出 now 这一期的报告，没说哪一期就是最近的一期。"""
    ready = [each for each in periods() if not each.unfinished]
    if not ready:
        if periods():
            raise Problem("还没有跑完的一期。先运行 geo-monitor run 接着跑完，不会重复收费。")
        raise Problem("还没有数据，出不了报告。\n先看一份现成的：geo-monitor demo\n问你自己的题：geo-monitor init，填好后 geo-monitor run\n手里已经有回答：geo-monitor import 文件")
    now = now or ready[-1]
    earlier, later = [each for each in ready if each.order < now.order], [each for each in ready if each.order > now.order]
    client = _client()
    if client:
        for each in [*earlier[-1:], now]:
            _names(each, client)
    answers = now.answers()
    brands = read_brands()
    clients = clients_of(answers)
    paths: List[Path] = []
    for name in clients:
        # 上一期：最近一次在同一个平台问过同一道题的。
        asked = _asked(name, answers)
        before = next(((each, rows) for each in reversed(earlier) for rows in [each.answers()] if asked & _asked(name, rows)), None)
        made = Report(name, (now.label, answers), (before[0].label, before[1]) if before else None, brands_of(brands, name), (before[0].same(name) if before else []) + now.same(name))
        stem, again = now.name + (f"-{_file_name(name)}" if len(clients) > 1 else ""), 1
        path = REPORTS / f"{stem}.html"
        while str(path).casefold() in [str(each).casefold() for each in paths]:  # “甲/乙”和“甲 乙”、Acme 和 ACME 各要一个文件。
            again += 1
            path = REPORTS / f"{stem}-{again}.html"
        try:
            REPORTS.mkdir(exist_ok=True)
            path.write_bytes(render(made).encode("utf-8"))
        except OSError as error:
            raise Problem(f"报告写不进 {path}：{error}\n回答都存好了。腾出地方，再运行 geo-monitor report，不花钱。") from None
        paths.append(path)
        print("\n" + (f"【{name or '没写客户'}】\n" if len(clients) > 1 else "") + "\n".join(headline(made)))
        if len(clients) > 1:
            print(f"报告：{path}")
        if earlier and not before:
            print("前面几期没有在同一个平台问过这些题，所以没有对比。")
    if not brands:
        print(f"\n还没有 {BRANDS}，所以没数你的品牌。运行 geo-monitor init，填好后再运行 geo-monitor report，不花钱。")
    if later:
        print(f"\n这是 {now.label} 的报告。还有更晚的：{'、'.join(each.label for each in later[-3:])}。看最近一期运行 geo-monitor report；哪一期日期不对，就删掉它在 {PERIODS} 里的文件夹。")
    print("\n报告：" + "、".join(map(str, paths)) + "（用浏览器打开；要 PDF 就在浏览器里打印，存成 PDF）")
    _open(paths[0], show)
    return 0


def _asked(client: str, answers: List[Answer]) -> Set[Tuple[str, str]]:
    return {(each["prompt"], each["engine"]) for each in answers if each["client"] == client and each["status"] == "answered" and each["text"]}


def _import(args: argparse.Namespace) -> int:
    answers: List[Answer] = []
    for name in args.files:
        answers += read_answers(Path(name), args.client, _say)
    if args.date and not day_of(args.date):
        raise Problem(f"看不懂这个日期：{args.date}。写成 2026-12-22 这样。")
    dated = [(day_of(args.date) or day_of(each["at"]), each) for each in answers]
    unread = [each["at"] for day, each in dated if not day]
    starts = _starts(sorted({day for day, _ in dated if day})) or [date.today().isoformat()]
    if unread:
        why = f"时间看不懂（例如 {next(filter(None, unread))}）" if any(unread) else "没写时间"
        _say(f"{f'{len(unread)} 条' if len(unread) < len(answers) else '这批'}回答{why}，先算在 {starts[-1]}。不对就删掉这一期的文件夹，加 --date 再导入。")
    if len(starts) > 1:
        _say(f"这批回答隔了好几天，分成 {len(starts)} 期存。要合成一期就加 --date。")
    for start in starts:
        period = _save_import([each for day, each in dated if max((one for one in starts if one <= (day or starts[-1])), default=starts[0]) == start], start, args.files)
    return _report(args.open, period)


def _starts(days: List[str]) -> List[str]:
    """分成几期，每期从哪天开始：连着两天算一期（跨了半夜），连着三天以上就一天一期。"""
    runs: List[List[str]] = []
    for day in days:
        if runs and date.fromisoformat(day) - date.fromisoformat(runs[-1][-1]) == timedelta(days=1):
            runs[-1].append(day)
        else:
            runs.append([day])
    return [day for run in runs for day in (run if len(run) > 2 else run[:1])]


def _save_import(answers: List[Answer], day: str, files: List[str]) -> Period:
    seen: Dict[Tuple[str, str, str], Set[int]] = {}
    for at, each in enumerate(answers):
        each["id"] = each["id"] or "import-" + hashlib.sha256(json.dumps([each["client"], each["prompt"], each["engine"], at, each["text"]], ensure_ascii=False).encode()).hexdigest()[:16]
        taken = seen.setdefault((each["client"], each["prompt"], each["engine"]), set())
        each["sample"] = int(each["sample"]) if int(each["sample"]) not in taken else max(taken) + 1  # 几个文件各从第 1 次写起。
        taken.add(each["sample"])
    mark = hashlib.sha256(json.dumps([[each["client"], each["prompt"], each["engine"], each["text"]] for each in answers], ensure_ascii=False).encode()).hexdigest()
    same = next((each for each in periods() if (each.folder / "import.json").exists() and json.loads((each.folder / "import.json").read_text("utf-8"))["mark"] == mark), None)
    if same:
        _say(f"这批回答导入过了，就是 {same.label} 那一期，没有重复存。")
        return same
    period = new_period(day)
    period.save("import.json", {"mark": mark, "files": [Path(each).name for each in files]})
    period.save("answers.json", answers)
    known = {engine_name(each["engine"]) for each in answers}
    print(f"读进来 {len(answers)} 条回答：{len({each['prompt'] for each in answers})} 道题，{'、'.join(sorted(known))}。存成 {period.label} 这一期。")
    if not any(each["sources"] for each in answers):
        print("这批回答没带来源，报告里就没有来源那几节。")
    return period


# ---- 小东西 -----------------------------------------------------------------------------------------------------


def _client() -> Optional["AskCrawl"]:
    from askcrawl import AskCrawl
    from askcrawl.client import DEFAULT_BASE_URL

    key = (os.environ.get("ASKCRAWL_API_KEY") or "").strip()
    try:
        # ASKCRAWL_BASE_URL 只在测试时用。
        return AskCrawl(key, source="geo-monitor", base_url=os.environ.get("ASKCRAWL_BASE_URL") or DEFAULT_BASE_URL) if key else None
    except ValueError:
        raise Problem(f"ASKCRAWL_API_KEY 里有空格、换行或中文，不像一把 Key。重新复制一次：{KEYS}") from None


def _engines(text: str) -> List[str]:
    names = {name.replace(" ", "").lower(): engine for engine, name in ENGINES.items()}
    return list(dict.fromkeys(names.get(each.strip().replace(" ", "").lower(), each.strip()) for each in re.split("[,，、]", text) if each.strip()))


def _amount(text: Optional[str]) -> Optional[Decimal]:
    if text is None:
        return None
    try:
        amount = Decimal(text.strip().lstrip("$"))
        if amount.is_finite() and amount >= 0:
            return amount
    except InvalidOperation:
        pass
    raise Problem(f"--max-spend 要写美元数，例如 5 或 0.5，不是 {text}。")


def _own_words(text: str) -> str:
    """底层提示里的命令换成这里的命令。"""
    text = "\n".join(line for line in text.splitlines() if "--out" not in line)
    return re.sub(r"askcrawl (?:batch|again) \S+(?: --max-spend \S+)?", "geo-monitor run", text).replace("再运行同一条命令", "再运行 geo-monitor run")


def _table_id(questions: List[Dict[str, str]]) -> str:
    return hashlib.sha256(json.dumps([[each["client"], each["prompt"]] for each in questions], ensure_ascii=False).encode()).hexdigest()[:16]


def _check_brands(questions: List[Dict[str, str]], brands: List[Brand]) -> None:
    """客户名对不上，报告里就没有这家的品牌：花钱之前说一声。不拦着，品牌表随时能改。"""
    clients = list(dict.fromkeys(each["client"] for each in questions))
    bare = [name or "没写客户的题" for name in clients if not any(each.mine for each in brands_of(brands, name))]
    if brands and bare:
        _say(f"{BRANDS} 里没有写明{'、'.join(bare)}的“我”是哪个品牌，报告里就不会说你被提到几次。客户名要和 {QUESTIONS} 一样；跑完再改也行，重新出报告不花钱。")
    spare = list(dict.fromkeys(each.client for each in brands if each.client and each.client not in clients))
    if spare:
        _say(f"{BRANDS} 里的客户{'、'.join(spare)}，在 {QUESTIONS} 里没有题。")


def _old_or_new(last: Period, plan: Dict[str, Any]) -> str:
    """没跑完的那期和现在的题表、平台或次数不一样了：y 接着跑旧的，n 放下旧的。空着是先不动。"""
    said = f"{last.label} 那一期还没跑完，用的是改之前的题表、平台和次数。接着跑旧的，那一期一共最多花 ${plan['max_spend']}（上次同意的，含已经收的）。"
    if not sys.stdin.isatty():
        raise Problem(f"{said}\n这次什么都没提交。要接着跑旧的：把题表和参数改回去再运行。不要旧的了：删掉 {last.folder} 再运行；已经提交的那部分照常收费。")
    _say(said)
    answer = _ask("输入 y 接着跑旧的；输入 n 放下旧的（已经提交的照常收费），按现在的重新报价；直接回车就先不动：")
    if answer in ("y", "yes", "是", "好"):
        return "y"
    if answer in ("n", "no", "不"):
        return "n"
    _say("没有动，没有提交。")
    return ""


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _hours_since(moment: Optional[str]) -> float:
    if not moment:
        return 0.0
    return (datetime.now(timezone.utc) - datetime.strptime(moment, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)) / timedelta(hours=1)


def _file_name(client: str) -> str:
    return re.sub(r'[\\/:*?"<>|\s]+', "-", client)[:40] or "没写客户"


def _open(path: Path, show: bool) -> None:
    if show:
        webbrowser.open(path.resolve().as_uri())


def _ask(text: str) -> str:
    try:
        return input(text).strip().lower()
    except EOFError:
        return ""


def _say(text: str) -> None:
    print(text, file=sys.stderr)
