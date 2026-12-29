"""题表、品牌表、每一期的回答：怎么读、怎么存、怎么数品牌。"""

from __future__ import annotations

import csv
import io
import json
import os
import re
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Tuple

Answer = Dict[str, Any]

QUESTIONS, BRANDS, PERIODS, REPORTS = Path("题表.csv"), Path("品牌表.csv"), Path("数据"), Path("报告")

QUESTIONS_EXAMPLE = [["客户", "题"], ["", "通勤用的降噪耳机推荐哪款，预算一千左右？"], ["", "打电话多，通话降噪好的蓝牙耳机有哪些？"], ["", "跑步健身戴什么耳机不容易掉？"]]
BRANDS_EXAMPLE = [["客户", "品牌", "别的写法", "是谁"], ["", "声阔", "安克、Soundcore、Anker", "我"], ["", "漫步者", "Edifier", "对手"], ["", "索尼", "Sony", "对手"], ["", "华为", "HUAWEI、FreeBuds", "对手"]]

ENGINES = {
    "doubao.app": "豆包 App", "doubao.web": "豆包网页", "doubao.web_signed_out": "豆包网页（未登录）", "deepseek.app": "DeepSeek App", "deepseek.web": "DeepSeek 网页", "deepseek.api": "DeepSeek 官方接口",
    "yuanbao.app": "元宝 App", "yuanbao.web": "元宝网页", "qwen.app": "千问 App", "qwen.web": "千问网页", "qwen.web_screenshot": "千问网页（可截图）", "kimi.app": "Kimi App", "kimi.web": "Kimi 网页",
    "baidu.ai_search": "百度 AI 搜索", "chatgpt.web": "ChatGPT 网页", "gemini.web": "Gemini 网页", "perplexity.web": "Perplexity 网页", "google.ai_overview": "Google AI 概览", "google.ai_mode": "Google AI Mode",
}


class Problem(Exception):
    """要告诉用户的一句话，不是程序出错。"""


def engine_name(engine: str) -> str:
    return ENGINES.get(engine, engine)


# ---- 表格 ------------------------------------------------------------------------------------------------------


def read_text(path: Path) -> str:
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        raise Problem(f"找不到 {path}。") from None
    except IsADirectoryError:
        raise Problem(f"{path} 是文件夹，请给里面的文件，例如 {path / 'answers.csv'}。") from None
    for encoding in ("utf-8-sig", "gb18030"):  # 中文版 Excel 直接存的 CSV 是后一种。
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            pass
    raise Problem(f"{path} 读不出来：不是 UTF-8，也不是 GBK。")


def read_table(path: Path) -> Tuple[List[str], List[Dict[str, str]]]:
    """列名（不分大小写和空格）和每一行。两列同名：来源都要，别的取先有内容的。"""
    csv.field_size_limit(1 << 30)
    table = [row for row in csv.reader(io.StringIO(read_text(path), newline="")) if any(cell.strip() for cell in row)]
    heads = ["".join(cell.split()).lower() for cell in table[0]] if table else []
    rows = []
    for cells in table[1:]:
        row = dict.fromkeys(heads, "")
        for head, cell in zip(heads, cells):
            row[head] = "\n".join(filter(None, [row[head], cell.strip()])) if head in SOURCE_HEADS else row[head] or cell.strip()
        rows.append(row)
    return [head for head in dict.fromkeys(heads) if head], rows


def _strange(heads: Sequence[str], *fields: str) -> List[str]:
    return [head for head in heads if head not in ("备注", "note", "notes") and not any(head in COLUMNS[field] for field in fields)]


def _check_heads(path: Path, heads: Sequence[str], need: str, *fields: str) -> None:
    """自己填的两张表，有不认得的列就停：客户那一列写错了名字，几家的题和报告会混在一起。"""
    if heads and not set(heads) & set(COLUMNS[need]):
        raise Problem(f"{path} 第一行要有“{COLUMNS[need][0]}”这一列。现在的列名是：{'、'.join(heads)}。")
    strange = _strange(heads, need, *fields)
    if strange:
        raise Problem(f"{path} 里不认得这一列：{'、'.join(strange)}。能用的列名：{'、'.join(COLUMNS[field][0] for field in (need, *fields))}。只是给自己看的，就把列名改成“备注”。")


def write_table(path: Path, rows: List[List[str]]) -> None:
    with open(path, "x", newline="", encoding="utf-8-sig") as file:  # 有 BOM，Excel 打开不乱码。
        csv.writer(file).writerows(rows)


def read_questions(path: Path = QUESTIONS) -> List[Dict[str, str]]:
    heads, table = read_table(path)
    _check_heads(path, heads, "prompt", "client")
    rows = [{"client": _pick(row, "client") or "", "prompt": _pick(row, "prompt")} for row in table if _pick(row, "prompt")]
    if not rows:
        raise Problem(f"{path} 里没有题。")
    return rows


# ---- 品牌 ------------------------------------------------------------------------------------------------------

URL = re.compile(r"https?://[^\s\u4e00-\u9fff，。；、）)\]】>\"']+|www\.[^\s\u4e00-\u9fff，。；、）)\]】>\"']+", re.I)
LINK = re.compile(r"!?\[([^\[\]\n]*)\]\((?:<[^<>\n]*>|[^()\s]*(?:\([^()\s]*\)[^()\s]*)*)(?:\s+\"[^\"\n]*\")?\)")


class Brand(NamedTuple):
    client: str
    name: str
    forms: Tuple[str, ...]
    """所有写法，第一个是品牌名。"""
    mine: bool

    def written(self, text: str) -> List[str]:
        """这段正文里出现了哪几种写法。"""
        return [form for form in self.forms if _pattern((form,)).search(text)]


_patterns: Dict[Tuple[str, ...], "re.Pattern[str]"] = {}


def _pattern(forms: Tuple[str, ...]) -> "re.Pattern[str]":
    if forms not in _patterns:
        parts = []
        for form in sorted(forms, key=len, reverse=True):
            body = r"\s*".join(map(re.escape, form.split()))
            # 英文和数字要整个词才算：“Sonya”不是“Sony”。中文没有词界。
            parts.append((r"(?<![A-Za-z0-9])" if re.match("[A-Za-z0-9]", form) else "") + body + (r"(?![A-Za-z0-9])" if re.search("[A-Za-z0-9]$", form) else ""))
        _patterns[forms] = re.compile("|".join(parts) or r"(?!)", re.I)
    return _patterns[forms]


def body(text: str) -> str:
    """数品牌只看正文：链接留文字、去网址。"""
    return URL.sub(" ", LINK.sub(lambda link: "" if link[0].startswith("!") else link[1], text))


def mark(text: str, brands: Iterable[Brand], left: str, right: str) -> str:
    return _pattern(tuple(form for brand in brands for form in brand.forms)).sub(lambda found: left + found[0] + right, text)


def read_brands(path: Path = BRANDS) -> List[Brand]:
    if not path.exists():
        return []
    heads, table = read_table(path)
    _check_heads(path, heads, "brand", "client", "forms", "role")
    brands = []
    for row in table:
        name = _pick(row, "brand")
        if name:
            other = re.split(r"[、,，;；|/\n]+", _pick(row, "forms") or "")
            forms = tuple(dict.fromkeys([name, *(each.strip() for each in other if each.strip())]))
            brands.append(Brand(_pick(row, "client") or "", name, forms, (_pick(row, "role") or "").lower() in ("我", "自己", "我们", "我方", "本品", "本品牌", "me", "own")))
    if not brands:
        raise Problem(f"{path} 里没有品牌。至少写一行：品牌，和它是谁（“我”或“对手”）。")
    return brands


def brands_of(brands: List[Brand], client: str) -> List[Brand]:
    """这个客户的品牌，自己的排前面。没写客户的那几行，所有客户都用。"""
    found: Dict[str, Brand] = {}
    for each in sorted((each for each in brands if each.client in ("", client)), key=lambda each: each.client == ""):
        first = found.get(each.name.casefold())  # 同一个品牌写了两行：听客户自己那行的，写法合在一起。
        found[each.name.casefold()] = first._replace(forms=tuple(dict.fromkeys(first.forms + each.forms))) if first else each
    return sorted(found.values(), key=lambda each: not each.mine)


# ---- 每一期 ----------------------------------------------------------------------------------------------------


class Period:
    """一次跑出来或导入的全部回答，放在一个以日期命名的文件夹里。"""

    def __init__(self, folder: Path):
        self.folder = folder
        self.name = folder.name

    @property
    def order(self) -> Tuple[str, int]:
        day, _, again = self.name.partition("_")
        return day, int(again or 1)

    @property
    def label(self) -> str:
        day, again = self.order
        return day if again == 1 else f"{day}（第 {again} 次）"

    @property
    def unfinished(self) -> bool:
        return (self.folder / "batch.json").exists() and not (self.folder / "answers.json").exists()

    @property
    def plan(self) -> Optional[Dict[str, Any]]:
        """这一期是怎么跑的。导入的没有。"""
        path = self.folder / "run.json"
        return json.loads(path.read_text("utf-8")) if (self.folder / "batch.json").exists() and path.exists() else None

    def answers(self) -> List[Answer]:
        rows: List[Answer] = json.loads((self.folder / "answers.json").read_text("utf-8"))
        path = self.folder / "names.json"
        names = json.loads(path.read_text("utf-8"))["answers"] if path.exists() else {}
        return [{**each, "names": names.get(each["id"], each.get("names"))} for each in rows]

    def same(self, client: str) -> List[List[str]]:
        """这个客户的回答里，每个名字有哪些写法，用来认出两期里写法不同的同一个名字。"""
        path = self.folder / "names.json"
        return json.loads(path.read_text("utf-8"))["same"].get(client, []) if path.exists() else []

    def save(self, name: str, value: Any) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        draft = self.folder / (name + ".tmp")
        draft.write_bytes(json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8"))
        os.replace(draft, self.folder / name)


def periods() -> List[Period]:
    """从早到晚。"""
    found = [Period(each) for each in PERIODS.iterdir() if re.fullmatch(r"\d{4}-\d\d-\d\d(_\d+)?", each.name) and ((each / "answers.json").exists() or (each / "batch.json").exists())] if PERIODS.is_dir() else []
    return sorted(found, key=lambda each: each.order)


def new_period(day: str) -> Period:
    taken = [each.order[1] for each in periods() if each.order[0] == day]
    return Period(PERIODS / (f"{day}_{max(taken) + 1}" if taken else day))


# ---- 把别处来的回答变成同一种样子 ----------------------------------------------------------------------------------

COLUMNS = {
    "prompt": ("题", "问题", "题目", "提问", "提示词", "prompt", "question", "query"),
    "engine": ("平台", "ai平台", "平台名称", "模型", "入口", "引擎", "engine", "platform", "aiplatform", "ai", "model"),
    "text": ("text", "answer", "response", "content", "markdown", "回答", "答案", "回答原文", "原文", "回答内容", "正文", "内容"),
    "client": ("客户", "客户名称", "客户名", "client", "clientname", "customer"),
    "sample": ("sample", "run", "第几次", "次数", "次"),
    "status": ("status", "状态"),
    "at": ("captured_at", "created_at", "asked_at", "timestamp", "datetime", "date", "time", "采集时间", "提问时间", "时间", "日期"),
    "used": ("sources_used", "用进回答", "用上的来源"),
    "listed": ("sources_listed", "sources_found", "只列出"),
    "unknown": ("sources_unknown", "sources", "citations", "references", "links", "urls", "url", "来源", "引用", "引用来源", "来源网址", "引用网址", "参考链接", "平台没说"),
    "searches": ("search_queries", "searches", "检索词", "搜索词"),
    "id": ("answer_id", "id", "回答编号"),
    "job_id": ("job_id", "任务编号"),
    "brand": ("品牌", "品牌名", "品牌名称", "brand"),
    "forms": ("别的写法", "其他写法", "别名", "aliases"),
    "role": ("是谁", "角色", "role"),
}
SOURCE_HEADS = COLUMNS["used"] + COLUMNS["listed"] + COLUMNS["unknown"]
NAMES = {**{name.replace(" ", "").lower(): engine for engine, name in ENGINES.items()}, "豆包": "豆包", "doubao": "豆包", "deepseek": "DeepSeek", "深度求索": "DeepSeek", "元宝": "元宝", "腾讯元宝": "元宝", "千问": "千问", "通义千问": "千问", "kimi": "Kimi"}


def from_api(each: Dict[str, Any], client: str = "") -> Optional[Answer]:
    """接口返回的一条，或者字段名相近的一条 JSON。"""
    prompt, text = _pick(each, "prompt"), _pick(each, "text")
    if isinstance(prompt, dict):
        prompt = prompt.get("text") or prompt.get("prompt")
    if not isinstance(prompt, str) or not (isinstance(text, str) or "status" in each):
        return None
    sample = each.get("sample")
    given = each.get("citations") if each.get("citations") is not None else each.get("sources")
    sources = [_source(one) for one in given if isinstance(one, (str, dict))] if isinstance(given, list) else []
    searches = _pick(each, "searches")
    names, evidence = each.get("names"), each.get("evidence")
    known = isinstance(names, list) and all(isinstance(one, dict) and isinstance(one.get("name"), str) and isinstance(one.get("recommended"), bool) for one in names)
    return {
        "id": str(each.get("id") or each.get("answer_id") or ""), "job_id": each.get("job_id"), "client": str(_pick(each, "client") or client), "prompt": prompt.strip(), "engine": _engine(_pick(each, "engine")),
        "sample": sample.get("index") if isinstance(sample, dict) else sample, "status": _status(each.get("status"), text), "text": text if isinstance(text, str) else "",
        "at": evidence.get("captured_at") if isinstance(evidence, dict) and evidence.get("captured_at") else _pick(each, "at"), "searches": [str(one) for one in searches] if isinstance(searches, list) else [], "sources": [one for one in sources if one["url"]],
        "names": [one for one in names if one["name"].strip()] if known and names is not None else None,
    }


def _status(value: Any, text: Any) -> str:
    return value if value in ("answered", "no_answer", "refused", "failed", "pending") else "answered" if text else "failed"


def _pick(row: Dict[str, Any], field: str) -> Any:
    return next((row[name] for name in COLUMNS[field] if row.get(name) not in (None, "")), None)


def _source(one: Any) -> Dict[str, Any]:
    if isinstance(one, str):
        return {"title": None, "url": one, "cited": None}
    title, url, cited = one.get("title"), one.get("url") or one.get("link"), one.get("cited")
    # 没有明说 true 或 false，就是不知道。
    return {"title": title if isinstance(title, str) else None, "url": url if isinstance(url, str) else "", "cited": cited if isinstance(cited, bool) else {"true": True, "false": False}.get(str(cited).lower())}


def _engine(value: Any) -> str:
    text = str(value or "").strip()
    return text if text in ENGINES else NAMES.get(text.replace(" ", "").lower(), text or "没写平台")


def _rows(value: Any) -> Iterator[Dict[str, Any]]:
    """JSON 里哪一层是回答都能找到。"""
    if isinstance(value, list):
        for each in value:
            yield from _rows(each)
    elif isinstance(value, dict):
        if from_api(value):
            yield value
        else:
            for each in value.values():
                if isinstance(each, (list, dict)):
                    yield from _rows(each)


def read_answers(path: Path, client: str = "", note: Callable[[str], None] = lambda text: None) -> List[Answer]:
    """读手里已有的回答：接口返回的 JSON、一行一条的 JSONL，或 CSV。没用上的列用 note 说一声。"""
    if path.suffix.lower() in (".xlsx", ".xls"):
        raise Problem(f"{path} 是 Excel 文件。在 Excel 里另存为“CSV UTF-8（逗号分隔）”再导入。")
    text = read_text(path)
    if text.lstrip()[:1] in ("{", "["):
        try:
            data = json.loads(text)
        except ValueError:
            try:
                data = [json.loads(line) for line in text.splitlines() if line.strip()]
            except ValueError:
                raise Problem(f"{path} 不是完整的 JSON，可能只存下来一半。") from None
        found = [each for each in (from_api(row, client) for row in _rows(data)) if each]
        if not found:
            raise Problem(f"{path} 里没找到回答。每条要有问题（prompt）和回答（text 或 markdown）。")
    else:
        heads, table = read_table(path)
        for field, say in (("prompt", "问题"), ("text", "回答")):
            if not set(heads) & set(COLUMNS[field]):
                raise Problem(f"{path} 里没找到“{say}”这一列。认得的列名：{'、'.join(COLUMNS[field])}。你的列名是：{'、'.join(heads) or '（空表）'}。")
        strange = _strange(heads, *(field for field in COLUMNS if field not in ("brand", "forms", "role")))
        if strange:
            note(f"{path} 里这几列没用上：{'、'.join(strange)}。")
        if not set(heads) & set(COLUMNS["engine"]):
            note(f"{path} 里没找到“平台”这一列，几家 AI 的回答会合在一起数。认得的列名：{'、'.join(COLUMNS['engine'])}。")
        found = []
        for row in table:
            if not _pick(row, "prompt"):
                continue
            sources = [{"title": None, "url": url, "cited": cited} for field, cited in (("used", True), ("listed", False), ("unknown", None)) for name in COLUMNS[field] for part in re.split(r"[,;|](?=\s*(?:https?://|www\.))", row.get(name) or "") for url in URL.findall(part)]
            found.append({
                "id": _pick(row, "id") or "", "job_id": _pick(row, "job_id"), "client": _pick(row, "client") or client, "prompt": _pick(row, "prompt"), "engine": _engine(_pick(row, "engine")), "sample": _pick(row, "sample"),
                "status": _status(_pick(row, "status"), _pick(row, "text")), "text": _pick(row, "text") or "", "at": _pick(row, "at"), "searches": [each for each in re.split(r"[\n|；;]+", _pick(row, "searches") or "") if each.strip()],
                "sources": sources, "names": None,
            })
        if not found:
            raise Problem(f"{path} 只有列名，没有回答。")
    seen: Counter[Tuple[str, str, str]] = Counter()
    for each in found:
        cell = (each["client"], each["prompt"], each["engine"])
        seen[cell] += 1
        each["sample"] = each["sample"] if str(each["sample"] or "").isdigit() else seen[cell]
    return found


def day_of(moment: Any) -> Optional[str]:
    """时间里的那一天，按这台电脑的时区。看不懂就是 None。"""
    text = str(moment or "").strip()
    try:
        if re.fullmatch(r"\d{10}(\d{3}|\d{6})?(\.\d+)?", text):  # 秒、毫秒或微秒。
            whole = text.partition(".")[0]
            return date.fromtimestamp(int(whole) / 10 ** (len(whole) - 10)).isoformat()
        world = re.match(r"(\d{4}-\d\d-\d\d)[T ](\d\d:\d\d)(?::\d\d(?:\.\d+)?)?\s*(?:Z|([+-]\d\d):?(\d\d))$", text)
        if world:
            return datetime.fromisoformat(f"{world[1]}T{world[2]}{world[3] or '+00'}:{world[4] or '00'}").astimezone().date().isoformat()
        found = re.match(r"(\d{4})\s*[-/.年]\s*(\d{1,2})\s*[-/.月]\s*(\d{1,2})", text) or re.fullmatch(r"(20\d\d)(\d\d)(\d\d)", text)
        return date(*map(int, found.groups())).isoformat() if found else None
    except (ValueError, OverflowError, OSError):
        return None
