"""不联网的测试：askcrawl 客户端是真的，只把发请求那一层换成内存里的假接口，它记着任务、防重复编号和收了多少钱。"""

import io
import json
import os
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from askcrawl import AskCrawl, AskCrawlError

from geo_monitor import cli
from geo_monitor.analyse import Report, headline, page_of, site_of, uses_of
from geo_monitor.data import Brand, Problem, body, brands_of, day_of, periods, read_answers
from geo_monitor.page import render
from geo_monitor.verdict import Side, judge

PRICE = 0.02


class FakeApi(AskCrawl):
    """题里有“失败”的第一次采不到。cuts 里写哪一步，哪一步就办完了却收不到回执。"""

    def __init__(self):
        super().__init__("ac_test", source="geo-monitor", max_retries=0)
        self.jobs, self.keys, self.quotes, self.log, self.cuts, self.answer, self.names, self.balance = {}, {}, {}, [], [], lambda row: f"推荐声阔。第 {row['id']} 条", ["声阔"], 100.0

    @property
    def charged(self):
        return round(sum(PRICE for job in self.jobs.values() for row in job["rows"] if row["status"] != "failed"), 6)

    def make(self, cells, first=None):
        job_id = f"j{len(self.jobs) + 1}"
        rows = []
        for cell in cells:
            row = {**cell, "id": f"{job_id}-{cell['position']}", "job_id": job_id, "status": "failed" if "失败" in cell["prompt"] and not first else "answered", "failure_reason": None, "evidence": {"captured_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")},
                   "citations": [{"title": "一篇测评", "url": f"https://www.zol.com.cn/{cell['prompt_index']}?utm_source=a#1", "cited": True}, {"title": None, "url": "https://m.sohu.com/a", "cited": False}, {"title": None, "url": "https://b.example/x", "cited": None}]}
            rows.append({**row, "text": self.answer(row) if row["status"] == "answered" else None})
        self.jobs[job_id] = {"rows": rows, "retries": [], "seen": False}
        if first:
            self.jobs[first]["retries"].append(job_id)
        return job_id

    def show(self, job_id):
        job = self.jobs[job_id]
        counts = {status: sum(row["status"] == status for row in job["rows"]) if job["seen"] else 0 for status in ("answered", "no_answer", "refused", "failed")}
        most = PRICE * len(job["rows"])
        return {"id": job_id, "total": len(job["rows"]), "counts": {**counts, "pending": 0 if job["seen"] else len(job["rows"])}, "max_charge": f"{most:.4f}", "charged": f"{PRICE * counts['answered']:.4f}", "retry_after_seconds": 0.001, "retry_job_ids": job["retries"], "created_at": None}

    def request(self, method, path, *, query=None, body=None, headers=None, safe=False, timeout=None):
        step = re.sub(r"j\d+", "ID", f"{method} {path[4:]}")
        self.log.append(step)
        reply = self.work(step, path, query or {}, body, headers or {})
        if step in self.cuts:  # 只断一次。
            self.cuts.remove(step)
            raise ConnectionError("断线")
        return reply

    def work(self, step, path, query, body, headers):
        found = re.search(r"j\d+", path)
        if step == "GET account":
            return {"data": {"balance": f"{self.balance - self.charged:.4f}", "key": {"id": "k", "budget": {}}, "jobs": {"open_answers": 0, "max_open_answers": 100}}}
        if step == "POST answers/quote":
            total = len(body["prompts"]) * len(body["engines"]) * body["samples"]
            return {"data": {"item": {"answers": total, "max_charge": f"{total * PRICE:.4f}", "currency": "USD", "unavailable_engines": []}}}
        if step == "POST answers":
            key = headers["Idempotency-Key"]
            if key not in self.keys:
                cells = [{"prompt": prompt, "prompt_index": at, "engine": engine, "sample": {"index": n, "of": body["samples"]}} for at, prompt in enumerate(body["prompts"], 1) for engine in body["engines"] for n in range(1, body["samples"] + 1)]
                self.keys[key] = self.make([{**cell, "position": at} for at, cell in enumerate(cells)])
            return {"data": {"item": self.show(self.keys[key])}}
        if step == "GET answers":
            rows = {row["position"]: row for job in [query["job_id"], *(self.jobs[query["job_id"]]["retries"] if query.get("include_retries") else [])] for row in self.jobs[job]["rows"]}
            return {"data": {"items": [rows[at] for at in sorted(rows)]}, "page": {}}
        if step == "GET jobs/ID":
            shown = self.show(found[0])
            self.jobs[found[0]]["seen"] = True
            return {"data": {"item": shown}}
        if step == "POST jobs/ID/retry/quote":
            done = {row["position"] for job in self.jobs[found[0]]["retries"] for row in self.jobs[job]["rows"]}
            cells = [row for row in self.jobs[found[0]]["rows"] if row["status"] == "failed" and row["position"] not in done]
            self.quotes["q"] = cells
            return {"data": {"item": {"quote_id": "q" if cells else None, "max_charge": f"{PRICE * len(cells):.4f}"}}}
        if step == "POST jobs/ID/retry":
            return {"data": {"item": self.show(self.make(self.quotes["q"], found[0]))}}
        if step == "POST reports/recommendations":
            rows = [row for row in self.jobs[body["job_id"]]["rows"] if row["status"] == "answered"]
            named = self.names if callable(self.names) else lambda row: self.names
            return {"data": {"item": {"answers": [{"answer_id": row["id"], "names": [{"name": name, "variants": [name], "recommended": True} for name in named(row)]} for row in rows], "summary": [{"name": name, "variants": [name]} for name in dict.fromkeys(name for row in rows for name in named(row))]}}}
        if step == "POST reports/compare":
            return {"data": {"item": {"rows": []}}}
        raise AssertionError(step)


class Case(unittest.TestCase):
    def setUp(self):
        home, folder = os.getcwd(), tempfile.TemporaryDirectory()
        os.chdir(folder.name)
        self.addCleanup(folder.cleanup)
        self.addCleanup(os.chdir, home)
        self.api = FakeApi()
        for each in (patch.object(cli, "_client", lambda: self.api), patch("time.sleep")):
            each.start()
            self.addCleanup(each.stop)

    def go(self, *args, typed=None):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), patch("sys.stdin", io.StringIO(typed or "")) as stdin:
            stdin.isatty = lambda: typed is not None
            code = cli.main(list(args))
        return code, out.getvalue()

    def table(self, text="题\n降噪耳机推荐哪款？\n跑步戴什么耳机？\n", brands="品牌,别的写法,是谁\n声阔,安克、Soundcore,我\n索尼,Sony,对手\n"):
        Path("题表.csv").write_text(text, "utf-8")
        Path("品牌表.csv").write_text(brands, "utf-8")

    def page(self, name=None):
        found = sorted(Path("报告").iterdir())
        return (Path("报告") / name if name else found[-1]).read_text("utf-8")


class Run(Case):
    ASK = ("run", "--engines", "豆包 App,deepseek.app", "--samples", "2")

    def test_nothing_is_sent_before_you_say_yes(self):
        self.table()
        code, said = self.go(*self.ASK)  # 没人在键盘前，又没写上限。
        self.assertEqual((code, self.api.charged), (1, 0))
        self.assertIn("只报了价，没有提交，没有收费。同意就加上 --max-spend 0.16", said)
        code, said = self.go(*self.ASK, typed="\n")
        self.assertIn("取消了，没有提交", said)
        code, said = self.go(*self.ASK, "--max-spend", "0.1")
        self.assertEqual(code, 1)
        self.assertIn("一单都没有提交", said)
        self.assertNotIn("POST answers", self.api.log)
        self.assertEqual(periods(), [])
        self.assertFalse(Path("数据").exists())

    def test_yes_then_a_week_later_compares(self):
        self.table()
        code, said = self.go(*self.ASK, typed="y\n")
        self.assertEqual((code, self.api.charged), (0, 0.16))
        self.assertEqual(said.count("一共 8 条回答"), 1)
        self.assertIn("跑完了：8 条里 8 条有回答，花了 $0.16。", said)
        self.assertIn("geo-monitor run --max-spend 0.16", said)
        self.assertNotIn("askcrawl batch", said)
        # 刚跑完又运行：不收费。
        for again in (("run", "--max-spend", "9"), ("run",)):
            code, said = self.go(*again)
            self.assertEqual((code, self.api.charged), (0, 0.16))
            self.assertIn("刚跑完，没有再提交，没有收费", said)
        # 一周后：平台和次数照上一期，自动对比。
        first, later = periods()[0], datetime.now(timezone.utc) + timedelta(days=7)
        for name, value in (("_hours_since", lambda moment: 168.0), ("date", type("Later", (), {"today": staticmethod(lambda: later.date())}))):
            each = patch.object(cli, name, value)
            each.start()
            self.addCleanup(each.stop)
        self.api.names, self.api.answer = ["索尼"], lambda row: f"推荐 Sony，见 https://soundcore.com/a 。第 {row['id']} 条"
        code, said = self.go("run", "--max-spend", "0.16")
        self.assertEqual((code, self.api.charged), (0, 0.32))
        self.assertIn("2 道题里，2 道至少在一家 AI 上换了推荐最多的对象", said)
        self.assertIn("不再是推荐最多的", said)
        self.assertIn("样本不够，先别当成涨跌", said)
        self.assertIn("一次都没提到", self.page())  # 网址里的 soundcore 不算提到。
        self.assertEqual([each.name for each in periods()], [first.name, later.date().isoformat()])

    def test_a_lost_receipt_or_connection_never_charges_twice(self):
        self.table("客户,题\n甲,降噪耳机推荐哪款？\n乙,跑步戴什么耳机？\n")
        for at, step in enumerate(("POST answers", "GET jobs/ID", "GET answers", "GET account"), 1):
            with self.subTest(step):
                self.api.cuts.append(step)
                code, said = self.go("run", "--new", "--engines", "doubao.app", "--samples", "2", "--max-spend", "1")
                self.assertEqual(code, 1)
                self.assertIn("不会重复收费", said)
                code, said = self.go("run")  # 同意过的上限还算数，不用再写。
                if step == "GET account":  # 断在提交之前：什么都没建，等于没开始。
                    self.assertIn("刚跑完", said)
                    code, said = self.go("run", "--new", "--max-spend", "1")
                self.assertEqual(code, 0, said)
                self.assertEqual(self.api.charged, round(0.08 * at, 6))
                self.assertEqual(len(periods()), at)

    def test_a_deleted_folder_on_the_same_day_gets_the_same_answers_back(self):
        self.table()
        self.go(*self.ASK, "--max-spend", "1")
        Path("数据").rename("丢了")
        code, _ = self.go(*self.ASK, "--max-spend", "1")
        self.assertEqual((code, self.api.charged), (0, 0.16))
        self.go("run", "--new", "--max-spend", "1")  # 明说要新的，才再收一次。
        self.assertEqual(self.api.charged, 0.32)

    def test_only_what_failed_is_asked_again(self):
        self.table("题\n这题会失败吗？\n跑步戴什么耳机？\n")
        self.api.cuts.append("POST jobs/ID/retry")
        self.go("run", "--engines", "doubao.app", "--samples", "2", "--max-spend", "0.08")
        code, said = self.go("run")
        self.assertEqual((code, self.api.charged), (0, 0.08), said)
        self.assertIn("4 条里 4 条有回答", said)

    def test_reports_of_two_clients_do_not_mix(self):
        self.table("客户,题\n甲公司,降噪耳机推荐哪款？\n乙公司,跑步戴什么耳机？\n", "客户,品牌,别的写法,是谁\n甲公司,声阔,,我\n乙公司,韶音,,我\n,索尼,,对手\n")
        _, said = self.go("run", "--engines", "doubao.app", "--samples", "1", "--max-spend", "1")
        self.assertIn("分客户：甲公司 $0.02，乙公司 $0.02", said)
        pages = {each.name.split("-")[-1]: each.read_text("utf-8") for each in Path("报告").iterdir()}
        self.assertEqual(sorted(pages), ["乙公司.html", "甲公司.html"])
        for mine, other in (("甲公司", ("乙公司", "跑步戴", "韶音")), ("乙公司", ("甲公司", "降噪耳机推荐"))):
            for word in other:
                self.assertNotIn(word, pages[mine + ".html"])

    def test_excel_files_in_gbk_work_and_bad_tables_stop_before_paying(self):
        self.table()
        Path("题表.csv").write_bytes("题\n降噪耳机推荐哪款？\n".encode("gb18030"))
        code, said = self.go("run", "--engines", "doubao.app", "--samples", "1", "--max-spend", "1")
        self.assertEqual(code, 0, said)
        for name, text in (("题表.csv", "序号\n1\n"), ("品牌表.csv", "名字\n声阔\n")):
            self.table()
            Path(name).write_text(text, "utf-8")
            code, said = self.go("run", "--new", "--max-spend", "1")
            self.assertEqual(code, 1)
            self.assertIn(name, said)
        self.assertEqual(self.api.charged, 0.02)

    def test_a_misnamed_client_column_stops_before_clients_mix(self):
        for text, brands in (("客户叫啥,题\n甲,降噪耳机推荐哪款？\n", "品牌\n声阔\n"), ("客户,题\n甲,降噪耳机推荐哪款？\n", "客户叫啥,品牌\n甲,声阔\n")):
            self.table(text, brands)
            code, said = self.go("run", "--max-spend", "1")
            self.assertEqual((code, self.api.log), (1, []))
            self.assertIn("不认得这一列：客户叫啥", said)
        self.table("客户 名称,题,备注\n甲公司,降噪耳机推荐哪款？,x\n", "客户名称,品牌,是谁\n甲,声阔,我\n")
        said = self.go("run", "--engines", "doubao.app", "--samples", "1")[1]
        self.assertIn("没有写明甲公司的“我”是哪个品牌", said)
        self.assertIn("里的客户甲，在 题表.csv 里没有题", said)

    def test_clients_with_look_alike_names_get_their_own_file(self):
        names = ["甲/乙", "甲 乙", "Acme", "ACME", "", "没写客户"]
        self.table("客户,题\n" + "".join(f"{name},{name}的题\n" for name in names))
        self.go("run", "--engines", "doubao.app", "--samples", "1", "--max-spend", "1")
        pages = [each.read_text("utf-8") for each in Path("报告").iterdir()]
        self.assertEqual(len(pages), 6)
        for name in names:
            self.assertEqual(sum(f"<h3>{name}的题" in page or f">{name}的题<" in page for page in pages), 1, name)

    def test_names_from_another_client_stay_out(self):
        self.table("客户,题\n甲,降噪耳机推荐哪款？\n乙,跑步戴什么耳机？\n", "品牌,是谁\n声阔,我\n")
        self.api.answer = lambda row: "推荐倍思" if row["prompt"].startswith("降噪") else "推荐乙家子品牌"
        self.api.names = lambda row: ["倍思"] if row["prompt"].startswith("降噪") else ["乙家子品牌"]
        self.go("run", "--engines", "doubao.app", "--samples", "1", "--max-spend", "1")
        self.assertEqual({client: [each[0] for each in same] for client, same in json.loads((periods()[0].folder / "names.json").read_text("utf-8"))["same"].items()}, {"甲": ["倍思"], "乙": ["乙家子品牌"]})

    def test_an_edited_table_asks_before_the_old_run_goes_on(self):
        self.table()
        self.api.cuts.append("GET jobs/ID")
        self.go(*self.ASK, "--max-spend", "1")
        self.table("题\n换了一道题？\n")
        sent = self.api.log.count("POST answers")
        code, said = self.go("run", "--new", "--max-spend", "1")  # 没人在键盘前：停下。
        self.assertEqual(code, 1)
        self.assertIn("这次什么都没提交", said)
        self.assertIn("没有动", self.go("run", "--new", typed="\n")[1])
        self.assertEqual(self.api.log.count("POST answers"), sent)
        code, said = self.go("run", "--max-spend", "1", typed="n\n")  # 放下旧的，按新题表另开一期。
        self.assertEqual((code, self.api.charged), (0, 0.24), said)
        self.assertIn("4 条里 4 条有回答，花了 $0.08", said)
        self.assertIn("刚跑完", self.go("run")[1])

    def test_an_import_on_the_same_day_does_not_change_the_run_number(self):
        self.table()
        Path("a.csv").write_text("问题,平台,回答\n别的题,豆包 App,推荐索尼\n", "utf-8")
        self.go("import", "a.csv")
        self.go(*self.ASK, "--max-spend", "1")
        Path("数据").rename("丢了")
        _, said = self.go(*self.ASK, "--max-spend", "1")
        self.assertEqual(self.api.charged, 0.16)
        self.assertIn("没有再收钱", said)
        self.assertIn("--samples 要写 1", self.go("run", "--new", "--samples", "0", "--max-spend", "1")[1])

    def test_errors_from_the_api_are_said_in_chinese(self):
        self.table()
        with patch.object(self.api, "work", side_effect=AskCrawlError(400, {"code": "invalid_request", "message": "No", "message_zh": "没有这个平台"})):
            code, said = self.go("run", "--engines", "x.app", "--max-spend", "1")
        self.assertEqual(code, 1)
        self.assertIn("没有这个平台（invalid_request）", said)


class NoKey(Case):
    def test_first_steps_need_no_key(self):
        self.api = None
        self.assertIn("还没有数据", self.go("report")[1])
        self.assertIn("geo-monitor init", self.go("run")[1])
        code, said = self.go("demo")
        self.assertEqual(code, 0)
        self.assertIn("397 条回答", said)
        page = Path("geo-monitor-演示报告.html").read_text("utf-8")
        for title in ("哪道题换了推荐对象", "两期各用了哪几页来源", "哪些变化先别当真", "每家 AI 各提到几次", "合并后 52 条", "只数“声阔”：30 条", "一次都没提到", "逐条原文", "回答由 AI 生成，原样保存，没有核实其中的说法"):
            self.assertIn(title, page)
        self.assertNotRegex(page, r"<(script|link|img|iframe)[^>]+(src|href)=")  # 一个文件就够，不去外面取东西。
        self.assertEqual(self.go("init")[0], 0)
        Path("题表.csv").write_text("题\n我的题\n", "utf-8")
        self.go("init")
        self.assertEqual(Path("题表.csv").read_text("utf-8"), "题\n我的题\n")
        self.assertIn("console/keys/?utm_source=pypi-geo-monitor", self.go("run", "--max-spend", "1")[1])


class Import(Case):
    def setUp(self):
        super().setUp()
        self.api = None

    def test_answers_from_the_api_and_from_other_tools(self):
        answer = {"id": "a1", "job_id": "j1", "engine": "doubao.app", "prompt": "买什么耳机？", "sample": {"index": 1, "of": 1}, "status": "answered", "text": "推荐声阔", "citations": [{"title": "T", "url": "https://a.com/1", "cited": False}], "evidence": {"captured_at": "2026-12-20T03:00:00Z"}}
        Path("a.json").write_text(json.dumps({"code": "ok", "data": {"items": [answer, {**answer, "id": "a2", "text": None, "status": "failed"}]}}), "utf-8")
        Path("b.jsonl").write_text(json.dumps({"question": "买什么耳机？", "platform": "豆包App", "answer": "推荐索尼"}, ensure_ascii=False) + "\n" + json.dumps({"question": "x", "answer": "y"}), "utf-8")
        Path("c.csv").write_bytes("问题,平台,回答,引用来源,时间\n买什么耳机？,豆包 App,\"推荐声阔,\n很好\",https://a.com/1；https://b.com/2,2026/12/27 9:00\n买什么耳机？,豆包 App,推荐索尼,,2026/12/27 9:05\n".encode("gb18030"))
        self.assertEqual([(each["status"], each["sample"], each["sources"]) for each in read_answers(Path("a.json"))][0], ("answered", 1, [{"title": "T", "url": "https://a.com/1", "cited": False}]))
        self.assertEqual([each["engine"] for each in read_answers(Path("b.jsonl"))], ["doubao.app", "没写平台"])
        table = read_answers(Path("c.csv"))
        self.assertEqual([(each["sample"], [source["url"] for source in each["sources"]]) for each in table], [(1, ["https://a.com/1", "https://b.com/2"]), (2, [])])
        self.assertEqual({source["cited"] for source in table[0]["sources"]}, {None})  # 没写用没用，就是不知道，不能当成用了。

        self.table()
        code, said = self.go("import", "a.json")
        self.assertEqual(code, 0, said)
        self.assertIn("只有一期", said)
        code, said = self.go("import", "c.csv")
        self.assertIn("声阔：这期 2 条回答里提到 1 条（50%），上期 1 条里 1 条（100%）", said)
        self.assertEqual([each.name for each in periods()], ["2026-12-20", "2026-12-27"])
        self.assertIn("“推荐了谁”的判断，所以按品牌表里的写法数", self.page())
        self.assertIn("回答由 AI 生成，原样保存，没有核实其中的说法", self.page())
        self.assertIn("导入过了", self.go("import", "c.csv")[1])
        self.assertEqual(len(periods()), 2)

    def test_weeks_in_one_file_become_periods_and_the_new_one_is_reported(self):
        self.table()
        Path("weeks.csv").write_text("AI 平台,问题,回答,时间,来源,打分\n" + "".join(f"豆包 App,买什么耳机？,推荐{name},{day},\"https://a.com/1,https://b.com/2;https://c.com/3\",5\n" for name, day in (("声阔", "2026-12-15T23:30"), ("声阔", "2026-12-16"), ("索尼", "20261229"))), "utf-8")
        code, said = self.go("import", "weeks.csv")
        self.assertEqual(code, 0, said)
        self.assertEqual([each.name for each in periods()], ["2026-12-15", "2026-12-29"])
        self.assertIn("没用上：打分", said)
        self.assertIn("声阔：这期 1 条回答里提到 0 条（0%），上期 2 条里 2 条（100%）", said)
        self.assertEqual(len(periods()[0].answers()[0]["sources"]), 3)
        self.assertEqual(periods()[0].answers()[0]["engine"], "doubao.app")
        Path("old.csv").write_text("问题,平台,回答\n买什么耳机？,豆包 App,推荐声阔\n", "utf-8")
        _, said = self.go("import", "old.csv", "--date", "2026-12-01")  # 补一批更早的：出的是它的报告，不是最晚那期的。
        self.assertIn("报告/2026-12-01.html", said)
        self.assertIn("还有更晚的：2026-12-15、2026-12-29", said)
        Path("odd.csv").write_text("问题,平台,回答,时间\n买什么耳机？,豆包 App,推荐声阔,上周三\n", "utf-8")
        self.assertIn("时间看不懂（例如 上周三）", self.go("import", "odd.csv")[1])

    def test_strange_values_do_not_break_later_reports(self):
        rows = [{"prompt": "题", "answer": "推荐声阔", "evidence": "x", "citations": [{"title": 1, "url": 2, "cited": "false"}, {"title": 1, "url": "https://a.com", "cited": "false"}], "names": [{"name": "", "recommended": True}, {"name": "声阔", "recommended": True}]}]
        Path("a.json").write_text(json.dumps(rows), "utf-8")
        found = read_answers(Path("a.json"))[0]
        self.assertEqual((found["sources"], found["names"]), ([{"title": None, "url": "https://a.com", "cited": False}], [{"name": "声阔", "recommended": True}]))
        self.assertEqual(self.go("import", "a.json")[0], 0)
        Path("b.csv").write_text("回答,问题,回答,来源,来源\n推荐声阔,题,,https://a.com,https://b.com\n第二条,题\n", "utf-8")
        self.assertEqual([(each["text"], len(each["sources"])) for each in read_answers(Path("b.csv"))], [("推荐声阔", 2), ("第二条", 0)])

    def test_problems_are_said_in_one_line(self):
        for name, content, word in (("a.csv", "名字,内容2\n1,2\n", "没找到“问题”这一列"), ("b.json", '{"a": 1}', "没找到回答"), ("c.json", '[{"a": 1', "只存下来一半"), ("d.csv", "问题,回答\n", "只有列名"), ("e.xlsx", "x", "另存为")):
            Path(name).write_text(content, "utf-8")
            code, said = self.go("import", name)
            self.assertEqual(code, 1)
            self.assertIn(word, said)
            self.assertNotIn("Traceback", said)
        self.assertIn("找不到 没有.csv", self.go("import", "没有.csv")[1])
        Path("ok.csv").write_text("问题,回答\n题,答\n", "utf-8")
        self.assertIn("看不懂这个日期", self.go("import", "ok.csv", "--date", "昨天")[1])

    def test_text_from_an_answer_cannot_become_part_of_the_page(self):
        rows = [{"id": "1", "client": "", "prompt": "<img src=x onerror=alert(1)>", "engine": "' onclick='x", "sample": 1, "status": "answered", "text": "<script>alert(1)</script> [点我](javascript:alert(1)) **声阔**", "at": None, "searches": ["<b>"], "names": None,
                 "sources": [{"title": "<i>t</i>", "url": "javascript:alert(1)//' onmouseover='x", "cited": True}]}]
        page = render(Report("<u>客户</u>", ("今天", [{**each, "client": "<u>客户</u>"} for each in rows]), None, [Brand("", "声阔", ("声阔",), True)]))
        for bad in ("<img", "<script>alert", "<i>t", "<u>客户", "href='javascript", "' onclick='x'", "' onmouseover='x'"):
            self.assertNotIn(bad, page)
        self.assertIn("<b><mark>声阔</mark></b>", page)


class Rules(unittest.TestCase):
    def test_brands_are_found_in_the_text_only(self):
        brand = Brand("", "索尼", ("索尼", "Sony", "WF 1000"), True)
        for text, found in (("推荐索尼的耳机", ["索尼"]), ("Sonya 说", []), ("用sony吧", ["Sony"]), ("[索尼官网](https://a.com)", ["索尼"]), ("见 https://sony.com/x", []), ("[1](https://sony.com)", []), ("买WF1000吧", ["WF 1000"])):
            self.assertEqual(brand.written(body(text)), found, text)

    def test_pages_sites_and_days(self):
        self.assertEqual(page_of("https://A.com/x/?utm_source=1&id=2#3"), "a.com/x?id=2")
        self.assertEqual([site_of(each) for each in ("https://www.iesdouyin.com/share/1", "https://baijiahao.baidu.com/s", "https://m.example.com/")], ["抖音", "百家号", "example.com"])
        self.assertEqual(uses_of({"sources": [{"url": "https://a.com", "cited": False}, {"url": "https://a.com/#1", "cited": None}, {"url": "https://b.com", "cited": True}]}), {"a.com": 1, "b.com": 0})
        self.assertEqual([day_of(each) for each in ("2026/1/2 9:00", "2026年1月2日", "昨天", None, "2026-13-40", 20260102, "20260102", "12/22/2026", 1767312000000000)], ["2026-01-02", "2026-01-02", None, None, None, "2026-01-02", "2026-01-02", None, day_of("2026-01-02T00:00Z")])

    def test_a_change_is_real_only_with_enough_questions_and_answers(self):
        def plan(hits, prompts=12, samples=3, **other):
            return {f"q{at:02}": Side(hits[at % len(hits)], samples, other.get("different", samples), samples, 0, 0) for at in range(prompts)}
        self.assertEqual(judge(plan([0, 0, 1]), plan([3, 2, 3])).kind, "up")
        self.assertEqual(judge(plan([3, 2, 3]), plan([0, 0, 1])).kind, "down")
        self.assertEqual(judge(plan([1, 2]), plan([2, 1])).kind, "same")
        self.assertEqual(judge(plan([0], 4), plan([3], 4)).kind, "few")  # 4 道题。
        self.assertEqual(judge(plan([0], different=1), plan([3], different=1)).kind, "few")  # 同一份回答来了三次，只算一份。

    def test_spellings_of_one_name_are_counted_together(self):
        def rows(name):
            return [{"client": "", "prompt": "题", "engine": "e", "sample": 1, "status": "answered", "text": name, "at": None, "searches": [], "sources": [], "names": [{"name": name, "recommended": True}]}]
        same = [["三星", "三星", "三星（Samsung）"], ["Samsung", "samsung"]]
        self.assertEqual(Report("", ("b", rows("Samsung")), ("a", rows("三星")), [], same).changes, [])
        self.assertEqual(len(Report("", ("b", rows("Samsung")), ("a", rows("三星")), []).changes), 1)
        # 只有型号一样，不是同一个牌子。
        self.assertEqual(len(Report("", ("b", rows("倍思")), ("a", rows("漫步者")), [], [["漫步者", "Air 5"], ["倍思", "Air 5"]]).changes), 1)
        # 同一个品牌写了两行：听客户自己那行的，写法合在一起。
        self.assertEqual(brands_of([Brand("", "声阔", ("声阔", "Anker"), False), Brand("甲", "声阔", ("声阔", "安克"), True), Brand("乙", "韶音", ("韶音",), True)], "甲"), [Brand("甲", "声阔", ("声阔", "安克", "Anker"), True)])


def rows(cells, text, name=None, client=""):
    """每个（题、平台、几条）造几条回答。name 空着就是没有推荐判断。"""
    return [{"id": f"{prompt}{engine}{n}{text}", "job_id": None, "client": client, "prompt": prompt, "engine": engine, "sample": n, "status": "answered", "text": f"{text} {n}", "at": None, "searches": [],
             "sources": [{"title": None, "url": f"https://{text}.example/{prompt}", "cited": True}], "names": [{"name": name, "recommended": True}] if name else None} for prompt, engine, many in cells for n in range(1, many + 1)]


class Compare(unittest.TestCase):
    """两期对不齐的时候，报告不能说错话。"""

    BRANDS = [Brand("", "声阔", ("声阔",), True), Brand("", "索尼", ("索尼",), False)]

    def made(self, before, after, brands=BRANDS):
        report = Report("", ("b", after), ("a", before), brands)
        return report, "\n".join(headline(report)), render(report)

    def test_what_cannot_be_compared_is_not_called_unchanged(self):
        cells = [("题一", "doubao.app", 3)]
        report, said, page = self.made(rows(cells, "索尼"), rows(cells, "声阔", "声阔"))  # 上期是导入的，没有推荐判断：两期都按提到数。
        self.assertIn("换了提到最多的对象", said)
        self.assertNotRegex(page, r"其中推荐 \d+ → ")
        after = rows(cells, "索尼", "索尼")
        after[0]["names"] = None
        report, said, page = self.made(rows(cells, "声阔", "声阔"), after)
        self.assertIn("推荐对象换没换，这次比不了", said)
        self.assertIn("这期有 1 条没认出推荐了谁", page)
        self.assertNotRegex(page, r"其中推荐 \d+ → ")
        more = [("题二", "doubao.app", 3)]
        _, said, _ = self.made(rows(cells + more, "声阔", "声阔"), after + rows(more, "声阔", "声阔"))
        self.assertIn("能比的 1 组（题 × 平台）里，推荐最多的对象都没换；另有 1 组没认出", said)
        _, said, page = self.made(rows(cells, "声阔"), rows(cells, "索尼"), [])
        self.assertIn("品牌表也是空的", said)
        self.assertNotIn("都没换", said + page)

    def test_new_questions_and_platforms_do_not_look_like_a_change(self):
        old, new = [("题一", "doubao.app", 2)], [("题一", "kimi.app", 2), ("题二", "doubao.app", 2)]
        for before, after, this in ((rows(old, "声阔", "声阔"), rows(old, "声阔", "声阔") + rows(new, "索尼", "索尼"), "这期 6 条回答里提到 2 条（33%）"), (rows(old, "声阔", "声阔") + rows(new, "索尼", "索尼"), rows(old, "声阔", "声阔"), "这期 2 条回答里提到 2 条（100%）")):
            _, said, page = self.made(before, after)
            self.assertIn(this + "。只看两期都问过的 1 组（题 × 平台）：上期 2 条里 2 条（100%），这期 2 条里 2 条（100%）", said)
            self.assertIn("两期都用了 1 页，这期新用上 0 页，上期用过、这期没用 0 页", said)
        report, _, page = self.made(rows(old, "声阔", "声阔"), rows(old, "声阔", "声阔") + rows(new, "索尼", "索尼"))
        self.assertEqual([each.total[:2] for each in report.counts["doubao.app"]], [(2, 4), (2, 4)])  # 这期的次数算全部回答。
        self.assertIn("对比只算这几道", page)
        self.assertIn("上期没有在这家问过这些题", page)
        self.assertNotIn("0/0", page)

    def test_too_few_answers_are_not_called_no_change(self):
        many, few = [(f"题{n}", "doubao.app", 3) for n in range(12)], [("题1", "kimi.app", 2)]
        _, said, _ = self.made(rows(many + few, "索尼", "索尼"), rows(many + few, "声阔", "声阔"))
        self.assertIn("豆包 App变多了，1 家样本不够，不判断。", said)


if __name__ == "__main__":
    unittest.main()
