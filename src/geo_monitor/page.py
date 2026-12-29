"""把算好的数排成一个网页文件：不联网、不带外部脚本，手机上能看，能打印成 PDF。"""

from __future__ import annotations

import re
from html import escape
from typing import Dict, List, Optional, Sequence, Tuple

from .analyse import LISTED, UNKNOWN, USED, Change, Count, Page, Report, headline, page_of, percent, site_of, uneven, uses_of
from .data import LINK, URL, Answer, engine_name, mark

STYLE = """
:root{--ink:#1c2230;--soft:#5b6475;--line:#e3e7ee;--back:#f5f7fa;--blue:#2457d6;--up:#0a7a4b;--down:#b3372b;--mark:#fff0a8}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;background:var(--back);color:var(--ink);font:16px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei","Noto Sans SC",sans-serif;overflow-wrap:anywhere}
main{max-width:980px;margin:0 auto;padding:28px 18px 60px}
h1{font-size:26px;line-height:1.35;margin:0 0 4px}h2{font-size:20px;margin:44px 0 6px}h3{font-size:16px;margin:0 0 8px}
p{margin:6px 0}.soft,small{color:var(--soft);font-size:14px}a{color:var(--blue);text-decoration:none}a:hover{text-decoration:underline}
.lead{background:#fff;border:1px solid var(--line);border-left:4px solid var(--blue);border-radius:8px;padding:14px 18px;margin:18px 0}.lead p{margin:8px 0}
.card{background:#fff;border:1px solid var(--line);border-radius:8px;padding:14px 16px;margin:10px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,420px),1fr));gap:12px}.grid .card{margin:0}
.swap{display:flex;gap:10px;align-items:baseline;flex-wrap:wrap;margin-top:4px}.swap b{font-weight:600}.arrow{color:var(--soft)}
.tag{display:inline-block;border-radius:4px;padding:0 7px;font-size:13px;line-height:22px;background:#edf0f5;color:var(--soft);white-space:nowrap}
.tag.up{background:#e2f4eb;color:var(--up)}.tag.down{background:#fbe9e6;color:var(--down)}.tag.mine{background:#e5ecfd;color:var(--blue)}
.bar{position:relative;height:8px;border-radius:4px;background:#edf0f5;margin:5px 0 3px}.bar i{position:absolute;left:0;top:0;height:8px;border-radius:4px;background:#9aa8c2}.mine .bar i{background:var(--blue)}.bar u{position:absolute;top:-3px;width:2px;height:14px;background:var(--ink)}
.count{padding:9px 0;border-top:1px solid var(--line)}.count:first-of-type{border-top:0}.count .top{display:flex;justify-content:space-between;gap:10px;align-items:baseline;flex-wrap:wrap}
table{border-collapse:collapse;width:100%;font-size:14px;background:#fff}th,td{text-align:left;vertical-align:top;padding:7px 9px;border-bottom:1px solid var(--line)}th{color:var(--soft);font-weight:500;white-space:nowrap}td.n,th.n{text-align:right;white-space:nowrap}
.wide{overflow-x:auto;border:1px solid var(--line);border-radius:8px;margin:10px 0;background:#fff}.wide table{min-width:560px}.wide td:first-child{min-width:240px}.pages .n{width:104px}
details{background:#fff;border:1px solid var(--line);border-radius:8px;margin:8px 0;padding:0 14px}summary{cursor:pointer;padding:10px 0;font-weight:500}details details{border-color:#eef1f5}details[open]>summary{border-bottom:1px solid var(--line);margin-bottom:8px}
.text{font-size:15px;padding:2px 0 6px}.text p{margin:3px 0}mark{background:var(--mark);padding:0 1px}ul.sources{margin:4px 0 10px;padding-left:20px;font-size:14px}
nav{font-size:14px;margin-top:10px}nav a{margin-right:14px;white-space:nowrap}footer{margin-top:50px;color:var(--soft);font-size:14px}
@media(max-width:560px){main{padding:18px 12px 40px}h1{font-size:22px}h2{font-size:18px;margin-top:34px}.wide table{min-width:0}.wide td:first-child{min-width:0}
.pages tr:first-child{display:none!important}.pages tr{display:block;padding:8px 10px;border-bottom:1px solid var(--line)}.pages td{display:block;border:0;padding:0}.pages td.n{display:inline-block;width:auto;margin-right:12px;color:var(--soft)}.pages td.n::before{content:attr(data-of) ' '}}
@media print{@page{margin:14mm 12mm}body{background:#fff;font-size:12px}main{max-width:none;padding:0}nav,.screen{display:none}.card,.lead,tr,.count{break-inside:avoid}h2{break-after:avoid;margin-top:22px;font-size:16px}h1{font-size:20px}a{color:inherit}.wide{overflow:visible}.wide table{min-width:0}*{-webkit-print-color-adjust:exact;print-color-adjust:exact}}
"""
# 从别处点到收起来的原文时，把它打开。
SCRIPT = "addEventListener('hashchange',show);show();function show(){let e=location.hash&&document.getElementById(decodeURIComponent(location.hash.slice(1)));if(!e)return;for(let d=e;d;d=d.parentElement)if(d.tagName==='DETAILS')d.open=true;e.scrollIntoView()}"
NO_BRANDS = "品牌表里还没有能用在这份报告上的品牌。把自己和对手写进品牌表（写了客户的，客户名要和题表一样），再运行 geo-monitor report，不用重新采。"
KIND = {"up": ("up", "变多了"), "down": ("down", "变少了"), "same": ("", "看不出真变化"), "few": ("", "样本不够")}


def render(report: Report, title: str = "", demo: bool = False) -> str:
    title = title or f"{report.client + '：' if report.client else ''}{report.mine.name + ' ' if report.mine else ''}AI 回答监测报告"
    now = report.sides[1]
    when = f"{report.old_day} → {report.day}" if report.paired else report.day
    intro = f"{when}　·　{len(report.prompts)} 道题　·　{'、'.join(map(engine_name, report.engines))}　·　这期 {len(now)} 条回答" + (f"，上期 {len(report.sides[0])} 条" if report.paired else "")
    parts = [f"<h1>{escape(title)}</h1><p class=soft>{escape(intro)}</p>", f"<div class=lead>{''.join(f'<p>{escape(each)}</p>' for each in headline(report))}</div>"]
    links = ["changes 换了推荐" if report.paired else "changes 推荐了谁", "pages 来源", *(["caution 先别当真"] if report.paired else []), "counts 每家 AI 的次数", *(["merge 写法合并"] if _merged(report) else []), *(["missed 没提到你的题"] if report.missed else []), "answers 逐条原文", "how 怎么数的"]
    parts.append("<nav>" + "".join(f"<a href='#{each.split()[0]}'>{each.split(' ', 1)[1]}</a>" for each in links) + "</nav>")
    parts += [_changes(report), _pages(report), _caution(report), _counts(report), _merge(report), _missed(report), _by_question(report), _answers(report), _how(report)]
    made = "由 <a href='https://pypi.org/project/geo-monitor/'>geo-monitor</a> 生成。"
    if demo:
        made = ("这是演示报告：回答由 AskCrawl 在 2026 年 12 月 22 日和 23 日真实采集，品牌和回答都没有改；来源里京东、淘宝的广告跳转链接，截短了后面的跟踪码。换成你自己的题，见 "
                "<a href='https://www.askcrawl.com/zh/geo-monitoring-api/?utm_source=pypi-geo-monitor'>AskCrawl 的 GEO 监测接口</a>。" + made)
    return (f"<!doctype html><html lang=zh-CN><head><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><meta name=robots content=noindex><title>{escape(title)} {escape(report.day)}</title>"
            f"<style>{STYLE}</style></head><body><main>{''.join(parts)}<footer>{made}</footer></main><script>{SCRIPT}</script></body></html>")


# ---- 最上面三样 -------------------------------------------------------------------------------------------------


def _changes(report: Report) -> str:
    verb = report.verb
    if not report.paired:
        rows = "".join(f"<tr><td>{escape(prompt)}</td><td>{escape(engine_name(engine))}</td><td>{_first(first, len(report.cells[1][prompt, engine]), verb)}</td></tr>" for (prompt, engine), first in report.leaders.items())
        return f"<h2 id=changes>每道题{verb}最多的是谁</h2><div class=wide><table><tr><th>题<th>平台<th>{verb}最多的</tr>{rows}</table></div>"
    head = f"<h2 id=changes>哪道题换了{verb if report.by_name else '提到最多的'}对象</h2>"
    if not report.changes:
        return head + f"<p>{escape(report.unchanged())}</p>"
    lost = len(report.common) - len(report.compared)
    note = f"“题 × 平台”一共比了 {len(report.compared)} 组，{len(report.changes)} 组换了。数字是{verb}它的回答条数，上期 → 这期。" + (f"另有 {lost} 组没认出推荐了谁，没有比。" if lost else "")
    cards = [_change(each, verb) for each in report.changes]
    rest = f"<details><summary>另外 {len(cards) - 8} 组</summary>{''.join(cards[8:])}</details>" if len(cards) > 8 else ""
    return f"{head}<p class=soft>{note}同一道题再问一遍，答案本来就会变：单看一道题，都先当线索，别当结论。</p>{''.join(cards[:8])}{rest}"


def _change(each: Change, verb: str) -> str:
    who = {"up": " <span class='tag up'>你成了最多的</span>", "down": " <span class='tag down'>你不再是最多的</span>"}.get(each.mine, "")
    names = [("、".join(f"<b>{escape(name)}</b> {a}/{each.of[0]} → {b}/{each.of[1]}" for name, a, b in side[:4]) + (f" 等 {len(side)} 个" if len(side) > 4 else "")) or f"没{verb}谁" for side in (each.left, each.came)]
    return f"<div class=card><h3>{escape(each.prompt)}</h3><span class=tag>{escape(engine_name(each.engine))}</span>{who}<div class=swap><span>原来：{names[0]}</span><span class=arrow>换成</span><span>{names[1]}</span></div></div>"


def _first(first: Optional[List[Tuple[str, int]]], of: int, verb: str) -> str:
    if first is None:
        return "没认出来"
    return ("、".join(f"{escape(name)}（{n}/{of}）" for name, n in first[:4]) + (f" 等 {len(first)} 个" if len(first) > 4 else "")) or f"没{verb}谁"


def _pages(report: Report) -> str:
    head = "<h2 id=pages>两期各用了哪几页来源</h2>" if report.paired else "<h2 id=pages>回答用了哪几页来源</h2>"
    if not report.pages:
        return head + "<p>这批回答没有带来源。</p>"
    note = "<p class=soft>三种分开写：<b>用进回答</b>是平台标明引用了的；<b>只列出</b>是搜到了、没用；<b>平台没说</b>是只给了名单，用没用不知道。数字是回答条数。" + (("" if report.whole else f"只比两期都问过的 {len(report.common)} 组（题 × 平台），新加的题看“每道题的来源”。") + uneven(report) if report.paired else "") + "</p>"
    used = [each for each in report.pages if any(each.used)]
    if not used:
        return f"{head}{note}{_page_table(report.pages[:10], report.paired)}"
    if not report.paired:
        return f"{head}{note}{_page_table(used[:10], False)}"
    groups = (("两期都用了", [each for each in used if all(each.used)]), ("这期新用上的", sorted((each for each in used if not each.used[0]), key=lambda each: -each.used[1])), ("上期用过，这期没用", sorted((each for each in used if not each.used[1]), key=lambda each: -each.used[0])))
    return head + note + "".join(f"<h3 style='margin-top:18px'>{name}：{len(pages)} 页{'，最多的 6 页' if len(pages) > 6 else ''}</h3>{_page_table(pages[:6], True)}" for name, pages in groups if pages)


def _page_table(pages: Sequence[Page], paired: bool) -> str:
    def cell(name: str, pair: Tuple[int, int]) -> str:
        return f"<td class=n data-of={name}>{f'{pair[0]} → {pair[1]}' if paired else pair[1]}</td>"
    rows = "".join(f"<tr><td>{_link(each.url, each.title)}<br><small>{escape(each.site)}</small></td>{cell('用进回答', each.used)}{cell('只列出', each.listed)}{cell('平台没说', each.unknown)}</tr>" for each in pages)
    return f"<div class='wide pages'><table><tr><th>网页<th class=n>用进回答<th class=n>只列出<th class=n>平台没说</tr>{rows}</table></div>"


def _link(url: str, title: str = "") -> str:
    href = url if re.match("https?://", url, re.I) else "https://" + url
    text = title if len(title) <= 60 else title[:60] + "…"
    return f"<a href='{escape(href)}' target=_blank rel='noopener nofollow'>{escape(text or page_of(url)[:80])}</a>"


def _caution(report: Report) -> str:
    if not report.paired:
        return ""
    rows = [(engine, each) for engine, counts in report.counts.items() for each in counts if each.verdict]
    if not rows:
        return f"<h2 id=caution>哪些变化先别当真</h2><p>{'两期没有问过同样的题，没有对比。' if report.brands else NO_BRANDS}</p>"
    groups: Dict[Tuple[str, str], List[str]] = {}
    for engine, each in rows:
        if each.verdict:
            why = {"up": "", "down": "", "same": "这点差别，同样的题再问一遍也常出现"}.get(each.verdict.kind, each.verdict.why)
            groups.setdefault((each.verdict.kind, why if each.verdict.kind != "few" else f"{engine_name(engine)}：{why}"), []).append(f"{engine_name(engine)}·{each.brand} {each.mentioned[0]}/{each.of[0]} → {each.mentioned[1]}/{each.of[1]}")
    names = {"up": "可以当真：变多了", "down": "可以当真：变少了", "same": "看不出真变化", "few": "样本不够，不判断"}
    cards = []
    for kind, why in sorted(groups, key=lambda each: ("up", "down", "same", "few").index(each[0])):
        items = groups[kind, why]
        body = "；".join(map(escape, items)) if len(items) <= 6 else f"{'；'.join(map(escape, items[:4]))}<br><small>还有 {len(items) - 4} 项，见下面每家 AI 的次数。</small>"
        cards.append(f"<div class=card><h3><span class='tag {KIND[kind][0]}'>{names[kind]}</span> {len(items)} 项</h3>{f'<p class=soft>{escape(why)}。</p>' if why else ''}<p>{body}</p></div>")
    none = "" if any(each.verdict and each.verdict.kind in ("up", "down") for _, each in rows) else "<p>这两期之间，没有哪个品牌的涨跌大到能当真。</p>"
    return f"<h2 id=caution>哪些变化先别当真</h2>{none}<p class=soft>数字是提到它的回答条数，上期 → 这期。一家 AI 至少要 10 道题、每期 24 份不同的回答才判断。</p>{''.join(cards)}"


# ---- 明细 ------------------------------------------------------------------------------------------------------


def _counts(report: Report) -> str:
    if not report.brands:
        return f"<h2 id=counts>每家 AI 各提到几次</h2><p>{NO_BRANDS}</p>"
    legend = "竖线是上期，色条是这期。" if report.paired and report.common else ""
    cards = "".join(f"<div class=card><h3>{escape(engine_name(engine))}</h3>{_scope(report, engine)}{''.join(_count(report, engine, each) for each in sorted(counts, key=lambda each: (not each.mine, -each.total[0])))}</div>" for engine, counts in report.counts.items())
    others = f"<p>品牌表里没写、这期常被推荐的：{'、'.join(f'{escape(name)}（{n} 条）' for name, n in report.others)}。想一直盯着，就加进品牌表。</p>" if report.others else ""
    return f"<h2 id=counts>每家 AI 各提到几次</h2><p class=soft>{legend}“推荐”是把它当成选择推给你；“提到”只要正文里出现就算，包括说它不好的。</p><div class=grid>{cards}</div>{others}"


def _scope(report: Report, engine: str) -> str:
    prompts, whole = report.matched(engine)
    if not report.paired or whole:
        return ""
    return f"<small>{f'色条和条数是这期全部回答。上期只问过其中 {prompts} 道题，对比只算这几道。' if prompts else '上期没有在这家问过这些题，没有对比。'}</small>"


def _count(report: Report, engine: str, each: Count) -> str:
    prompts, whole = report.matched(engine)
    hits, total, liked = each.total
    now, old = percent(hits, total), percent(each.mentioned[0], each.of[0])
    paired = f"{each.mentioned[0]}/{each.of[0]} → {each.mentioned[1]}/{each.of[1]} 条，{old} → {percent(each.mentioned[1], each.of[1])}"
    numbers = paired if report.paired and whole else f"{hits}/{total} 条，{now}"
    said = [f"其中推荐 {each.recommended[0]} → {each.recommended[1]} 条" if report.paired and whole and each.recommended else f"其中推荐 {liked} 条" if liked is not None else ""]
    if report.paired and not whole and prompts:
        said.append(f"两期都问过的 {prompts} 道题：{paired}")
    if each.verdict:
        said.append("<span class='tag {}'>{}</span>".format(*KIND[each.verdict.kind]))
    mine = " <span class='tag mine'>我</span>" if each.mine else ""
    line = f"<u style='left:{old}'></u>" if report.paired and whole and each.of[0] else ""
    return (f"<div class='count{' mine' if each.mine else ''}'><div class=top><span><b>{escape(each.brand)}</b>{mine}</span><span>{numbers}</span></div>"
            f"<div class=bar><i style='width:{now if total else 0}'></i>{line}</div><small>{'　'.join(filter(None, said))}</small></div>")


def _merged(report: Report) -> List[Tuple[str, List[Tuple[str, List[Answer]]]]]:
    """真的合并了的：这期至少有两种写法出现过。"""
    found = [(brand.name, [each for each in report.forms(brand) if each[1]]) for brand in report.brands]
    return [each for each in found if len(each[1]) > 1]


def _merge(report: Report) -> str:
    merged = _merged(report)
    if not merged:
        return ""
    cards = []
    for name, forms in merged:
        ids = {id(each): each for _, rows in forms for each in rows}
        lines = "".join(f"<details><summary>只数“{escape(form)}”：{len(rows)} 条</summary><p>{_jump(report, rows)}</p></details>" for form, rows in forms)
        cards.append(f"<div class=card><h3>{escape(name)}：合并后 {len(ids)} 条</h3>{lines}</div>")
    return f"<h2 id=merge>一个品牌几种写法，合并前后各多少条</h2><p class=soft>同一批回答，别人数出来的数和这里不一样，常常差在这一步。点开每一条都能看到原文，写法已经标出来，可以自己数。一条回答里几种写法都有，只算一条，所以合并后比加起来少。</p>{''.join(cards)}"


def _jump(report: Report, rows: Sequence[Answer]) -> str:
    return "　".join(f"<a href='#{_id(report, each)}'>{escape(engine_name(each['engine']))} · {escape(_short(each['prompt']))} · 第 {each['sample']} 次</a>" for each in rows)


def _short(text: str, size: int = 14) -> str:
    return text if len(text) <= size else text[:size] + "…"


def _missed(report: Report) -> str:
    if not report.mine:
        return ""
    if not report.missed:
        return f"<h2 id=missed>没提到{escape(report.mine.name)}的题</h2><p>这期每条回答都提到了{escape(report.mine.name)}。</p>"
    rows = []
    for prompt, missing, of, sites in report.missed:
        def names(use: int) -> str:
            found = sorted(((site, counts[use]) for site, *counts in sites if counts[use]), key=lambda each: (-each[1], each[0]))
            return "、".join(f"{escape(site)} {n}" for site, n in found[:8]) + (f" 等 {len(found)} 个网站" if len(found) > 8 else "")
        lines = "".join(f"<p><b>{label}</b>：{names(use)}</p>" for label, use in (("用进回答", USED), ("平台没说用没用", UNKNOWN), ("只列出", LISTED)) if names(use)) or "<p>这几条回答没有列来源。</p>"
        zero = " <span class='tag down'>一次都没提到</span>" if len(missing) == of else ""
        rows.append(f"<div class=card><h3>{escape(prompt)}{zero}</h3><p>{of} 条里 {len(missing)} 条没提到。这 {len(missing)} 条用了这些网站（数字是回答条数）：</p>{lines}</div>")
    return f"<h2 id=missed>没提到{escape(report.mine.name)}的题，AI 用了哪些网站</h2><p class=soft>AI 没提到你，先看它读了谁。用进回答最多的几个网站，是最该先去看的地方。</p>{''.join(rows)}"


def _by_question(report: Report) -> str:
    parts = []
    for prompt in report.prompts:
        pages, paired = report.pages_of(prompt)
        if pages:
            more = f"<p class=soft>一共 {len(pages)} 页，这里是前 20 页，其余在每条原文下面。</p>" if len(pages) > 20 else ""
            parts.append(f"<details><summary>{escape(prompt)}　<small>{len(pages)} 页</small></summary>{_page_table(pages[:20], paired)}{more}</details>")
    return f"<div class=screen><h2 id=by-question>每道题的来源</h2>{''.join(parts)}</div>" if parts else ""


def _id(report: Report, answer: Answer) -> str:
    return f"a{report.prompts.index(answer['prompt']) + 1}-{report.engines.index(answer['engine']) + 1}-{answer['sample']}"


def _answers(report: Report) -> str:
    parts = []
    for prompt in report.prompts:
        blocks = []
        for at, day in ((1, report.day), (0, report.old_day)):
            for engine in report.engines if at else list(dict.fromkeys(cell[1] for cell in report.cells[0])):
                for each in report.cells[at].get((prompt, engine), []):
                    names = report.named(each) if report.by_name else None
                    forms = [form for written in each["written"].values() for form in written]
                    said = "　".join(filter(None, [f"推荐了 {'、'.join(sorted(names))}" if names else "没推荐谁" if names is not None else "", f"写到 {'、'.join(forms)}" if forms else ""]))
                    title = f"{'这期' if at else '上期'} {day} · {engine_name(engine)} · 第 {each['sample']} 次" if report.paired else f"{engine_name(engine)} · 第 {each['sample']} 次"
                    blocks.append(f"<details{f' id={_id(report, each)}' if at else ''}><summary>{escape(title)}<br><small>{escape(said)}</small></summary><div class=text>{_prose(each['text'], report)}</div>{_sources(each)}</details>")
        parts.append(f"<details><summary>{escape(prompt)}　<small>{len(blocks)} 条</small></summary>{''.join(blocks)}</details>")
    return f"<h2 id=answers>逐条原文</h2><p class=screen>回答由 AI 生成，原样保存，没有核实其中的说法。</p><p class=screen>点开一道题，看每条回答的全文和来源。品牌表里的写法标了黄色。</p><p class=soft>打印时不带原文，要核对请看网页版。</p><div class=screen>{''.join(parts)}</div>"


def _sources(answer: Answer) -> str:
    uses = uses_of(answer)
    first = {page_of(each["url"]): each for each in reversed(answer["sources"])}
    out = [f"<p class=soft>AI 搜了：{escape('、'.join(answer['searches']))}</p>"] if answer["searches"] else []
    for label, use in (("用进回答", USED), ("只列出", LISTED), ("平台没说用没用", UNKNOWN)):
        rows = [first[page] for page, each in uses.items() if each == use]
        if rows:
            items = "".join("<li>" + _link(each["url"], each["title"] or "") + f" <small>{escape(site_of(each['url']))}</small></li>" for each in rows)
            out.append(f"<small>{label}（{len(rows)}）</small><ul class=sources>{items}</ul>")
    return "".join(out)


def _prose(text: str, report: Report) -> str:
    """原文照样显示，只把标题、加粗和链接排出来，标出品牌写法。"""
    lines = []
    for line in LINK.sub(lambda link: "" if link[0].startswith("!") else link[1], text).splitlines():
        # 网址里的品牌名不算提到，所以也不标。
        at, marked = 0, ""
        for url in URL.finditer(line):
            marked += mark(line[at:url.start()], report.brands, "\x01", "\x02") + url[0]
            at = url.end()
        marked = escape(marked + mark(line[at:], report.brands, "\x01", "\x02")).replace("\x01", "<mark>").replace("\x02", "</mark>")
        heading = re.match(r"\s*#{1,6}\s+(.*)", marked)
        marked = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", heading[1] if heading else marked)
        if marked.strip():
            lines.append(f"<p>{'<b>' + marked + '</b>' if heading else marked}</p>")
    return "".join(lines)


def _how(report: Report) -> str:
    rows = [
        "“换了推荐对象”：一道题在一家 AI 上，推荐次数排第一的名字，两期一个都没重合。" if report.by_name else "回答里没有（或者有一期没有）“推荐了谁”的判断，所以按品牌表里的写法数“提到了谁”，说它不好也算提到。",
        "“提到”：回答正文里出现了品牌表里的任何一种写法。网址和来源标题里的不算。英文要整个词对上。",
        "“真变化”：按题重抽样 5,000 次，两期差值的 95% 区间不过零，才说变多或变少。",
        "同一家 AI 的 App 和网页是两个入口，分开数，不合在一起。",
    ]
    if report.by_name:
        rows.insert(1, "“推荐”：由程序读每条回答判断，可能看错。要紧的几条，请点开原文自己看。")
    if report.unread:
        rows.append(f"这期有 {report.unread} 条没认出推荐了谁，推荐次数和换没换都没算它们；正文里的品牌照样数了。")
    if report.failed or report.silent:
        rows.append(f"这期还有 {report.failed} 条没采到、{report.silent} 条拒答或没有出现 AI 回答，都没算进上面的数。")
    return f"<h2 id=how>怎么数的</h2><ul>{''.join(f'<li>{each}</li>' for each in rows)}</ul>"
