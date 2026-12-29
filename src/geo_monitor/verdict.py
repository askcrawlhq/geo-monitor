"""一个品牌在一家 AI 上被提到的比例，两期之间算不算真变了。

同一道题再问一遍，答案本来就会变。所以抽的是题，不是回答：按题重抽样 5,000 次，看差值的 95% 区间过不过零。
样本不够、题太少、缺得太多，就不判断。规则和 AskCrawl 的对比接口一样，这里在本机算。
"""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

MIN_PROMPTS, MIN_ANSWERS = 10, 24
SEED, RESAMPLES, Z = 20261130, 5000, 1.959963984540054
INFORMATIVE = 6  # 至少 6 道题变了，才排除得了碰巧。
Interval = Tuple[float, float]


class Side(NamedTuple):
    """一道题在一期里：提到几条、一共几条、其中几份不同的回答、计划问几次、没采到几条、有回答没正文的几条。"""

    hits: int
    answers: int
    different: int
    planned: int
    missing: int
    unread: int


class Verdict(NamedTuple):
    kind: str
    """up、down、same（看不出差别）、few（样本不够）。"""
    why: str = ""


def judge(before: Dict[str, Side], after: Dict[str, Side]) -> Verdict:
    """两边都是 {题: Side}，题目相同。"""
    prompts = sorted(before)
    both = [each for each in prompts if before[each].answers and after[each].answers]
    if len(both) < MIN_PROMPTS:
        return Verdict("few", f"只有 {len(both)} 道题两期都有回答，至少要 {MIN_PROMPTS} 道")
    sides = [[side[each] for each in both] for side in (before, after)]
    fewest = min(sum(each.different for each in side) for side in sides)
    if fewest < MIN_ANSWERS:
        return Verdict("few", f"不同的回答只有 {fewest} 份，每期至少要 {MIN_ANSWERS} 份")
    for side in (before, after):
        if round(_mean([side[each].missing / side[each].planned for each in prompts if side[each].planned]), 6) > 0.2:
            return Verdict("few", "没采到的超过两成")
        read = [side[each].unread / (side[each].unread + side[each].answers) for each in prompts if side[each].unread + side[each].answers]
        if round(_mean(read), 6) > 0.05:
            return Verdict("few", "有回答没有正文，数不准")
    # 一边整道题都是拒答或没有回答，就不适用，不算缺。
    due = [each for each in prompts if each in both or not any(_unused(side[each]) for side in (before, after))]
    if len(both) / len(due) < 0.8:
        return Verdict("few", "两期对得上的题不到八成")
    pairs = list(zip(*sides))
    if sum(max(a.different, b.different) for a, b in pairs) > 3 * sum(min(a.different, b.different) for a, b in pairs):
        return Verdict("few", "两期问的次数差得太多")
    low, high = _difference(*[[(each.hits / each.answers, each.different) for each in side] for side in sides])
    low, high = round(low, 6), round(high, 6)
    kind = "up" if low > 0 else "down" if high < 0 else "same"
    # 按题平均和合起来的条数方向相反时，不说涨跌。
    moved = sum(b.hits for b in sides[1]) * sum(a.answers for a in sides[0]) - sum(a.hits for a in sides[0]) * sum(b.answers for b in sides[1])
    return Verdict("same" if kind == "up" and moved <= 0 or kind == "down" and moved >= 0 else kind)


def _unused(side: Side) -> bool:
    return side.planned > side.missing and not side.answers + side.unread


def _difference(before: Sequence[Tuple[float, int]], after: Sequence[Tuple[float, int]]) -> Interval:
    size = len(before)
    rates = [[rate for rate, _ in side] for side in (before, after)]
    changes = [b - a for a, b in zip(*rates)]
    result = _resample(changes)
    if _flat(changes):
        result = _union(result, _newcombe(_mean(rates[0]), size, _mean(rates[1]), size))
    elif _flat(rates[0]) or _flat(rates[1]):
        counts = [size * min(n for _, n in side) for side in (before, after)]
        result = _union(result, _newcombe(_mean(rates[0]), counts[0], _mean(rates[1]), counts[1]))
    if sum(round(each * 1e9) != 0 for each in changes) < INFORMATIVE:
        result = _union(result, (0.0, 0.0))
    return result


def _flat(values: List[float]) -> bool:
    """几乎所有题的结果都一样，看不出题和题之间差多少。"""
    keys = [round(each * 1e9) for each in values]
    return len(values) - max(map(keys.count, keys)) < INFORMATIVE


def _resample(values: List[float]) -> Interval:
    size = len(values)
    means = sorted(sum(values[at] for at in row) / size for row in _draws(size))
    tail = _upper(math.sqrt(size / (size - 1)) * _t975(size - 1))
    at = int(tail * RESAMPLES)
    return means[at], means[RESAMPLES - 1 - at]


@lru_cache(maxsize=4)
def _draws(size: int) -> List[List[int]]:
    """mulberry32，固定种子：同样的回答永远算出同样的结论。"""
    state, rows, mask = SEED, [], 0xFFFFFFFF
    for _ in range(RESAMPLES):
        row = []
        for _ in range(size):
            state = (state + 0x6D2B79F5) & mask
            t = (state ^ state >> 15) * (state | 1) & mask
            t ^= t + ((t ^ t >> 7) * (t | 61) & mask) & mask
            row.append(int((t ^ t >> 14) / 4294967296 * size))
        rows.append(row)
    return rows


def _upper(x: float) -> float:
    t = 1 / (1 + 0.2316419 * x)
    return math.exp(-x * x / 2) / math.sqrt(2 * math.pi) * t * (0.31938153 + t * (-0.356563782 + t * (1.781477937 + t * (-1.821255978 + t * 1.330274429))))


def _t975(df: int) -> float:
    return Z + (Z**3 + Z) / (4 * df) + (5 * Z**5 + 16 * Z**3 + 3 * Z) / (96 * df**2) + (3 * Z**7 + 19 * Z**5 + 17 * Z**3 - 15 * Z) / (384 * df**3)


def _wilson(rate: float, n: int) -> Interval:
    center = (rate + Z * Z / (2 * n)) / (1 + Z * Z / n)
    half = Z / (1 + Z * Z / n) * math.sqrt(rate * (1 - rate) / n + Z * Z / (4 * n * n))
    return 0.0 if rate == 0 else center - half, 1.0 if rate == 1 else center + half


def _newcombe(a: float, na: int, b: float, nb: int) -> Interval:
    left, right = _wilson(a, na), _wilson(b, nb)
    return b - a - math.hypot(b - right[0], left[1] - a), b - a + math.hypot(right[1] - b, a - left[0])


def _union(a: Interval, b: Interval) -> Interval:
    return min(a[0], b[0]), max(a[1], b[1])


def _mean(values: Sequence[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def side(prompt_answers: Sequence[Dict[str, object]], hits: Optional[Sequence[bool]] = None) -> Side:
    """把一道题一期的全部回答数成 Side。hits 和有正文的回答一一对应。"""
    read = [each for each in prompt_answers if each["status"] == "answered" and each["text"]]
    return Side(sum(hits or []), len(read), len({" ".join(str(each["text"]).split()) for each in read}), len(prompt_answers), sum(each["status"] in ("failed", "pending") for each in prompt_answers),
                sum(each["status"] == "answered" and not each["text"] for each in prompt_answers))
