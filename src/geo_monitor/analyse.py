"""把一期或两期回答算成报告里的数。只数数，不排版。"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from typing import Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

from .data import Answer, Brand, body, engine_name
from .verdict import Verdict, judge, side

Cell = Tuple[str, str]  # 题、平台


class Change(NamedTuple):
    prompt: str
    engine: str
    came: List[Tuple[str, int, int]]
    """顶上来的：名字、上期几条、这期几条。"""
    left: List[Tuple[str, int, int]]
    """被顶下去的，同上。"""
    of: Tuple[int, int]
    gain: float
    mine: str
    """自己的品牌：up 顶上来，down 被顶下去，空着是没有关系。"""


class Count(NamedTuple):
    brand: str
    mine: bool
    mentioned: Tuple[int, int]
    """两期都问过的题里：上期几条提到、这期几条提到。of 是一共几条，recommended 是几条推荐（有没认出来的，就是 None）。"""
    recommended: Optional[Tuple[int, int]]
    of: Tuple[int, int]
    total: Tuple[int, int, Optional[int]]
    """这期全部回答，不管上期问没问过：几条提到、一共几条、几条推荐。"""
    verdict: Optional[Verdict]


class Page(NamedTuple):
    url: str
    title: str
    site: str
    used: Tuple[int, int]
    unknown: Tuple[int, int]
    listed: Tuple[int, int]


class Report:
    """两期放在一起数。只有一期时，before 是空的，涨跌都没有。"""

    def __init__(self, client: str, now: Tuple[str, List[Answer]], before: Optional[Tuple[str, List[Answer]]], brands: List[Brand], same: Sequence[Sequence[str]] = ()):
        self.client, self.brands = client, brands
        self.day, self.old_day = now[0], before[0] if before else None
        self.mine = next((each for each in brands if each.mine), None)
        all_sides = [[each for each in rows if each["client"] == client] for rows in (before[1] if before else [], now[1])]
        self.sides = [[each for each in rows if each["status"] == "answered" and each["text"]] for rows in all_sides]
        for each in (each for rows in self.sides for each in rows):
            clean = body(each["text"])
            each["written"] = {brand.name: brand.written(clean) for brand in brands}
        self.paired = bool(self.sides[0])

        judged = [sum(each["names"] is not None for each in rows) * 2 > len(rows) for rows in self.sides]
        self.by_name = judged[1] and (judged[0] or not self.paired or not brands)
        """True：按“推荐了谁”数。False：有一期没有推荐判断，两期都按品牌表数“提到了谁”。"""
        self.unread = sum(each["names"] is None for each in self.sides[1]) if self.by_name else 0
        """这期没认出推荐了谁的条数。"""
        self._labels: Dict[str, str] = {}
        self._together(same)
        self.planned, self.cells = [_group(rows) for rows in all_sides], [_group(rows) for rows in self.sides]
        self.failed = sum(each["status"] in ("failed", "pending") for each in all_sides[1])
        self.silent = sum(each["status"] in ("refused", "no_answer") for each in all_sides[1])
        self.prompts = list(dict.fromkeys(prompt for cells in reversed(self.cells) for prompt, _ in cells))
        self.engines = list(dict.fromkeys(engine for _, engine in self.cells[1])) or list(dict.fromkeys(engine for _, engine in self.cells[0]))
        self.common = [cell for cell in self.cells[1] if cell in self.cells[0]]
        self.whole = set(self.cells[0]) == set(self.cells[1])
        """两期问到的题和平台完全一样。不一样时，对比只算两期都问过的。"""
        self.both = [[each for cell in self.common for each in cells[cell]] for cells in self.cells]
        self.compared = [cell for cell in self.common if None not in [self.tally(cells[cell]) for cells in self.cells]] if self.by_name or brands else []
        """两期都知道推荐（提到）了谁，才比得了换没换。"""

        self.changes = self._changes()
        self.counts = {engine: [self._count(brand, engine) for brand in brands] for engine in self.engines}
        self.pages = self._pages(self.both if self.paired else self.sides)
        self.leaders = {cell: self._first(self.cells[1][cell]) for cell in self.cells[1]}
        self.missed = self._missed()
        self.others = self._others()

    # ---- 推荐了谁 ----------------------------------------------------------------------------------------------

    @property
    def verb(self) -> str:
        return "推荐" if self.by_name else "提到"

    def unchanged(self) -> str:
        """没有一组换了的时候怎么说：是真没换，还是比不了。"""
        lost = len(self.common) - len(self.compared)
        if not self.compared:
            why = f"两期都问过的 {lost} 组（题 × 平台）里，每组都有回答没认出推荐了谁" if self.by_name else "这些回答没有“推荐了谁”的判断，品牌表也是空的，填好品牌表就能比"
            return f"推荐对象换没换，这次比不了：{why}。" if self.common else "两期没有问过同样的题，没有对比。"
        return f"能比的 {len(self.compared)} 组（题 × 平台）里，{self.verb}最多的对象都没换；另有 {lost} 组没认出推荐了谁，没有比。" if lost else f"两期都问了的题，{self.verb}最多的对象都没换。"

    def named(self, answer: Answer) -> Optional[Set[str]]:
        """这条回答推荐了哪些名字，品牌表里的写法并成一个。None：没有判断。"""
        if not self.by_name:
            return {name for name, forms in answer["written"].items() if forms}
        return self._read(answer)

    def _read(self, answer: Answer) -> Optional[Set[str]]:
        return None if answer["names"] is None else {self._label(each["name"]) for each in answer["names"] if each["recommended"]}

    def _together(self, same: Sequence[Sequence[str]]) -> None:
        """same 的每一行是一个名字和它在回答里的写法。一个名字出现在另一个的写法里，就是同一个：三星、Samsung 写成“三星/Samsung”。

        只有型号一样的不算：两个牌子都有叫 Air 5 的耳机。"""
        groups: List[Tuple[Set[str], List[str]]] = []
        for name, *forms in same:
            if any(brand.written(name) for brand in self.brands):
                continue
            keys = {part.strip().casefold() for each in (name, *forms) for part in (each, *re.split("[（）()/]", each)) if part.strip()}  # “科沃斯（Ecovacs）”是两种写法。
            names = [name]
            for group in [each for each in groups if name.casefold() in each[0] or any(one.casefold() in keys for one in each[1])]:
                groups.remove(group)
                keys |= group[0]
                names = group[1] + [each for each in names if each.casefold() not in {one.casefold() for one in group[1]}]
            groups.append((keys, names))
        for _, names in groups:
            for name in names:
                self._labels[name.casefold()] = "/".join(names[:3])

    def _label(self, name: str) -> str:
        key = name.casefold()
        if key not in self._labels:
            self._labels[key] = next((brand.name for brand in self.brands if brand.written(name)), name)
        return self._labels[key]

    def tally(self, answers: Sequence[Answer]) -> Optional[Counter[str]]:
        found = [self.named(each) for each in answers]
        return None if not found or None in found else Counter(name for names in found for name in names or ())

    def _first(self, answers: Sequence[Answer]) -> Optional[List[Tuple[str, int]]]:
        counts = self.tally(answers)
        return None if counts is None else sorted(((name, n) for name, n in counts.items() if n == max(counts.values())), key=lambda each: each[0])

    def _changes(self) -> List[Change]:
        """排第一的一个都没重合，才算换了推荐对象。变化大的在前。"""
        found = []
        for cell in self.compared:
            sides = [cells[cell] for cells in self.cells]
            a, b = [self.tally(each) or Counter() for each in sides]
            first = [{name for name, n in each.items() if n == max(each.values())} for each in (a, b)]
            if first[0] == first[1] or first[0] & first[1]:
                continue
            of = (len(sides[0]), len(sides[1]))
            moved = {name: abs(b[name] / of[1] - a[name] / of[0]) for name in first[0] | first[1]}
            came, left = [sorted(((name, a[name], b[name]) for name in names), key=lambda each: (-moved[each[0]], each[0])) for names in (first[1], first[0])]
            mine = self.mine.name if self.mine else ""
            found.append(Change(*cell, came, left, of, max(moved.values(), default=0.0), "up" if mine in first[1] else "down" if mine in first[0] else ""))
        return sorted(found, key=lambda each: (not each.mine, -each.gain, self.prompts.index(each.prompt)))

    # ---- 次数 --------------------------------------------------------------------------------------------------

    def _count(self, brand: Brand, engine: str) -> Count:
        def mentioned(rows: Sequence[Answer]) -> int:
            return sum(bool(each["written"][brand.name]) for each in rows)

        def recommended(rows: Sequence[Answer]) -> Optional[int]:
            found = [self._read(each) for each in rows]
            return None if None in found else sum(brand.name in (each or ()) for each in found)

        now = [each for each in self.sides[1] if each["engine"] == engine]
        rows = [[each for each in side if each["engine"] == engine] for side in (self.both if self.paired else self.sides)]
        verdict = None
        if self.paired:
            # 判断用计划里两期都有的题，整道题都没采到的也算缺。
            asked = [prompt for prompt, at in self.planned[1] if at == engine and (prompt, engine) in self.planned[0]]
            if asked:
                verdict = judge(*[{prompt: side(plan[prompt, engine], [bool(each["written"][brand.name]) for each in found.get((prompt, engine), [])]) for prompt in asked} for plan, found in zip(self.planned, self.cells)])
        a, b = recommended(rows[0]), recommended(rows[1])
        return Count(brand.name, brand.mine, (mentioned(rows[0]), mentioned(rows[1])), None if a is None or b is None else (a, b), (len(rows[0]), len(rows[1])), (mentioned(now), len(now), recommended(now)), verdict)

    def matched(self, engine: str) -> Tuple[int, bool]:
        """这家 AI 有几道题两期都问到了；是不是两期的题就这些。"""
        return sum(cell[1] == engine for cell in self.common), all(cell in self.common for cells in self.cells for cell in cells if cell[1] == engine)

    def _others(self) -> List[Tuple[str, int]]:
        """品牌表里没写、这期却常被推荐的名字。"""
        known = {each.name for each in self.brands}
        counts = Counter(name for each in self.sides[1] for name in self.named(each) or () if name not in known) if self.by_name else Counter()
        return sorted(counts.items(), key=lambda each: (-each[1], each[0]))[:8]

    def forms(self, brand: Brand) -> List[Tuple[str, List[Answer]]]:
        """这期每种写法各出现在哪几条回答里。"""
        return [(form, [each for each in self.sides[1] if form in each["written"][brand.name]]) for form in brand.forms]

    # ---- 来源 --------------------------------------------------------------------------------------------------

    def _pages(self, sides: Sequence[Sequence[Answer]]) -> List[Page]:
        titles: Dict[str, str] = {}
        links: Dict[str, str] = {}
        uses: Dict[str, List[List[int]]] = defaultdict(lambda: [[0, 0], [0, 0], [0, 0]])
        for at, rows in enumerate(sides):
            for answer in rows:
                for page, use in uses_of(answer).items():
                    uses[page][use][at] += 1
                for source in answer["sources"]:
                    page = page_of(source["url"])
                    links.setdefault(page, source["url"])
                    if source["title"]:
                        titles.setdefault(page, " ".join(source["title"].split()))
        found = [Page(links[page], titles.get(page, ""), site_of(links[page]), *[(each[0], each[1]) for each in counts]) for page, counts in uses.items()]
        return sorted(found, key=lambda each: (-sum(each.used), -sum(each.unknown), -sum(each.listed), each.url))

    def pages_of(self, prompt: str) -> Tuple[List[Page], bool]:
        """这道题的来源，和能不能两期对着看：问它的平台换了，就只列这期的。"""
        paired = self.paired and all(cell in self.common for cells in self.cells for cell in cells if cell[0] == prompt)
        return self._pages([[each for each in rows if each["prompt"] == prompt] if at or paired else [] for at, rows in enumerate(self.sides)]), paired

    def _missed(self) -> List[Tuple[str, List[Answer], int, List[Tuple[str, int, int, int]]]]:
        """每道题里没提到自己的回答，和这几条回答用了哪些网站（用进、平台没说、只列出各几条）。"""
        found: List[Tuple[str, List[Answer], int, List[Tuple[str, int, int, int]]]] = []
        for prompt in self.prompts if self.mine else []:
            rows = [each for each in self.sides[1] if each["prompt"] == prompt]
            missing = [each for each in rows if not each["written"][self.mine.name]] if self.mine else []
            if missing:
                sites: Dict[str, List[int]] = defaultdict(lambda: [0, 0, 0])
                for answer in missing:
                    best: Dict[str, int] = {}
                    for page, use in uses_of(answer).items():
                        site = site_of(page)
                        best[site] = min(best.get(site, 2), use)
                    for site, use in best.items():
                        sites[site][use] += 1
                found.append((prompt, missing, len(rows), [(site, each[0], each[1], each[2]) for site, each in sorted(sites.items(), key=lambda each: ([-n for n in each[1]], each[0]))]))
        return sorted(found, key=lambda each: -len(each[1]) / each[2])


def _group(rows: Sequence[Answer]) -> Dict[Cell, List[Answer]]:
    cells: Dict[Cell, List[Answer]] = {}
    for each in rows:
        cells.setdefault((each["prompt"], each["engine"]), []).append(each)
    return cells


USED, UNKNOWN, LISTED = 0, 1, 2


def uses_of(answer: Answer) -> Dict[str, int]:
    """这条回答的每个网页是用进了回答、只列出，还是平台没说。同一页列了几次，按最确定的那次。"""
    found: Dict[str, int] = {}
    for source in answer["sources"]:
        page, use = page_of(source["url"]), USED if source["cited"] else UNKNOWN if source["cited"] is None else LISTED
        found[page] = min(found.get(page, 2), use)
    return found


def page_of(url: str) -> str:
    """同一个网页的不同写法算一页：去掉跟踪参数、末尾的 / 和 #1 这类序号。"""
    head, _, mark = url.partition("#")
    head, _, search = head.partition("?")
    host, slash, path = re.sub(r"^https?://", "", head, flags=re.I).partition("/")
    query = "&".join(each for each in search.split("&") if each and not re.match(r"(utm_|fbclid|gclid|msclkid|srsltid|(ref|spm|from)(=|$))", each, re.I))
    return host.lower() + (slash + path).rstrip("/") + (f"?{query}" if query else "") + (f"#{mark}" if re.match(r"[!/]|.*=", mark) else "")


SITES = {
    "douyin.com": "抖音", "iesdouyin.com": "抖音", "toutiao.com": "今日头条", "zhihu.com": "知乎", "xiaohongshu.com": "小红书", "bilibili.com": "B 站", "mp.weixin.qq.com": "公众号", "baijiahao.baidu.com": "百家号", "zhidao.baidu.com": "百度知道",
    "baike.baidu.com": "百度百科", "smzdm.com": "什么值得买", "sohu.com": "搜狐", "163.com": "网易", "sina.com.cn": "新浪", "sina.cn": "新浪", "weibo.com": "微博", "ifeng.com": "凤凰网", "jd.com": "京东", "taobao.com": "淘宝", "tmall.com": "天猫",
    "zol.com.cn": "中关村在线", "pconline.com.cn": "太平洋科技", "ithome.com": "IT之家", "it168.com": "IT168", "csdn.net": "CSDN", "qq.com": "腾讯网", "kuaishou.com": "快手",
}


def site_of(url: str) -> str:
    host = re.sub(r"^https?://", "", url, flags=re.I).partition("/")[0].partition("?")[0].lower().partition(":")[0]
    parts = host.split(".")
    known = next((SITES[".".join(parts[at:])] for at in range(len(parts)) if ".".join(parts[at:]) in SITES), None)
    return known or re.sub(r"^(www|m|wap)\.", "", host)


def headline(report: Report) -> List[str]:
    """报告最上面几句话，命令行里也打这几句。"""
    said = []
    if report.mine:
        name = report.mine.name

        def share(rows: Sequence[Answer], word: str = " 条") -> str:
            n = sum(bool(each["written"][name]) for each in rows)
            return f"{len(rows)}{word}里{'提到 ' if '回答' in word else ' '}{n} 条（{percent(n, len(rows))}）"
        text = f"{name}：这期 {share(report.sides[1], ' 条回答')}"
        if not report.paired or not report.common:
            text += "。"
        elif report.whole:
            text += f"，上期 {share(report.sides[0])}。"
        else:
            text += f"。只看两期都问过的 {len(report.common)} 组（题 × 平台）：上期 {share(report.both[0])}，这期 {share(report.both[1])}。"
        verdicts = [(engine_name(engine), each.verdict.kind) for engine, rows in report.counts.items() for each in rows if each.brand == name and each.verdict]
        if verdicts:
            same, few = [sum(kind == each for _, kind in verdicts) for each in ("same", "few")]
            parts = [f"{engine}{'变多了' if kind == 'up' else '变少了'}" for engine, kind in verdicts if kind in ("up", "down")]
            parts += [f"{same} 家 AI 看不出真变化"] if same else []
            text += "，".join(parts + ([f"{few} 家样本不够，不判断"] if few else [])) + "。" if parts else "样本不够，先别当成涨跌。"
        said.append(text)
    if report.paired:
        prompts = list(dict.fromkeys(each.prompt for each in report.changes))
        if prompts:
            top, lost = max(report.changes, key=lambda each: each.gain), len(report.common) - len(report.compared)
            said.append(f"{len({prompt for prompt, _ in report.compared})} 道题里，{len(prompts)} 道至少在一家 AI 上换了{report.verb}最多的对象" + (f"（另有 {lost} 组没认出推荐了谁，没有比）" if lost else "") + f"。最明显的一处：“{top.prompt}”，{engine_name(top.engine)}：{names_of(top.left, report.verb)}换成了 {names_of(top.came, report.verb)}。")
            own = [each for each in report.changes if each.mine]
            if own:
                said.append("和你有关的：" + "；".join(f"“{each.prompt}”，{engine_name(each.engine)}里你{'成了' if each.mine == 'up' else '不再是'}{report.verb}最多的" for each in own[:3]) + "。")
        else:
            said.append(report.unchanged())
        used = [each for each in report.pages if any(each.used)]
        if used:
            said.append(f"用进回答的网页：两期都用了 {sum(all(each.used) for each in used)} 页，这期新用上 {sum(not each.used[0] for each in used)} 页，上期用过、这期没用 {sum(not each.used[1] for each in used)} 页。" + uneven(report))
    else:
        counts = Counter(name for each in report.sides[1] for name in report.named(each) or ())
        if counts:
            said.append(f"这期被{report.verb}最多的是 " + "、".join(f"{name}（{n} 条）" for name, n in sorted(counts.items(), key=lambda each: (-each[1], each[0]))[:3]) + "。")
        said.append("只有一期，还看不出变化。下周原样再跑一次，就有两期对比。")
    return said


def uneven(report: Report) -> str:
    old, now = map(len, report.both)
    return f"两期问的次数不一样（{old} 条、{now} 条回答），问得多，网页自然也多。" if max(old, now) > 1.2 * min(old, now) else ""


def names_of(rows: List[Tuple[str, int, int]], verb: str = "推荐") -> str:
    return "、".join(f"{name}（{a} 条 → {b} 条）" for name, a, b in rows[:3]) + (f"等 {len(rows)} 个" if len(rows) > 3 else "") if rows else f"没{verb}谁"


def percent(part: int, whole: int) -> str:
    return f"{(200 * part + whole) // (2 * whole)}%" if whole else "—"


def clients_of(*sides: List[Answer]) -> List[str]:
    return list(dict.fromkeys(each["client"] for rows in reversed(sides) for each in rows))

