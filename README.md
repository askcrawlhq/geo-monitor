# geo-monitor — China AI visibility reports

Track weekly changes in brand recommendations across Chinese apps and websites with AskCrawl. The open-source report runs locally and supports CSV import.

开源 GEO 监测系统，按周对比豆包、DeepSeek 推荐了谁。

AskCrawl 实测 30 题，豆包 App 列出的网址仅 0.5% 也见于方舟联网接口。 [HTTP & evidence](#http-and-evidence)

服务商说豆包推荐你了？把题放进来，一条命令重新问一遍，每条原文都留着，自己数。geo-monitor 通过 AskCrawl 到豆包、DeepSeek、元宝、千问的手机 App 和网页里提问，取回回答原文和来源，出一份中文报告；下周再跑一次，自动告诉你哪道题换了推荐对象、是谁顶上来的。

[点开看一份真实报告](https://www.askcrawl.com/zh/tools/geo-report-demo/?utm_source=pypi-geo-monitor)，不用安装或注册。

在电脑上离线看同一份报告，用 Python 3.9 以上，不用 Key。

```bash
pip install geo-monitor
geo-monitor demo --open
```

![geo-monitor 的中文报告：声阔这期 197 条回答里提到 52 条，6 道题换了推荐对象，每一处写明从谁换成谁、各几条](https://raw.githubusercontent.com/askcrawlhq/geo-monitor/main/docs/report.png)

这份演示用的是 AskCrawl 在 2026 年 12 月 22 日和 23 日真实采集的 397 条回答：10 道买耳机的题，豆包 App、DeepSeek App、元宝网页、千问网页、百度 AI 搜索各问 4 次。品牌和回答都没有改，每条都能点开看原文；来源里京东、淘宝的广告跳转链接，截短了后面的跟踪码。

## 换成你自己的题

```bash
geo-monitor init     # 生成 题表.csv 和 品牌表.csv，里面有填好的例子，用 Excel 改
geo-monitor run      # 先报价，你输入 y 才开始；断了再运行一次就接着跑
```

`run` 要一把 [AskCrawl 的 Key](https://www.askcrawl.com/zh/console/keys/?utm_source=pypi-geo-monitor)，放在环境变量里：`export ASKCRAWL_API_KEY=你的Key`（Windows 用 `set`）。下周在同一个文件夹里再运行一次 `geo-monitor run`，题、平台、次数照旧，报告里自动多出两期对比。

手里已经有回答，不用重新问：

```bash
geo-monitor import 回答.csv      # 有“问题、平台、回答”三列就行，“来源、时间、客户”有就更好
geo-monitor import answers.json  # AskCrawl 接口返回的 JSON 直接读
```

## 报告里有什么

一打开先是结论，往下才是明细：

- **哪道题换了推荐对象，是谁顶上来的。** 写到每家 AI、上期几条、这期几条。
- **两期各用了哪几页来源。** “用进回答”“只列出”“平台没说”分开写，不混成一个“引用数”。
- **哪些变化先别当真。** 同一道题再问一遍，答案本来就会变；样本不够的，直接写“不判断”。
- **每家 AI 各提到你和对手几次**，其中几次是推荐。
- **一个品牌几种写法，合并前后各多少条。** 演示里只数“声阔”是 30 条，把“安克”“Soundcore”“Anker”也算上是 52 条。两家数出来不一样，常常差在这里。
- **没提到你的题，AI 用了哪些网站。** 想补内容，先看这几个网站。
- **逐条原文和来源。** 品牌写法标了黄，可以自己数。原文由 AI 生成，原样保存，没有核实其中的说法，报告里也写着这一句。

报告是一个网页文件，手机上能看，发给客户前在浏览器里打印成 PDF 就行。

## 有没有开源的 GEO 监测系统，能看豆包、DeepSeek 有没有推荐我？

有，geo-monitor 就是：MIT 协议，程序、题表、回答和报告都在你自己的电脑上。它做四件事：把一批题问遍几家 AI，存下每条原文和来源，数出谁被推荐了几次，下一期自动对比。软件免费，花钱的只有采集，按条付，没采到不收费。

## 豆包 App 和网页的回答一样吗？

不一样。2026 年 12 月 29 日，我们用 geo-monitor 把 4 道买扫地机器人的题在豆包 App 和豆包网页各问 2 次：App 一共列出 73 个网页，网页版列出 128 个，两边都有的只有 23 个。App 会标明哪几页用进了回答，网页版只给一份名单，用没用不知道。一共才 16 条回答，具体数字别当成规律，但足够说明两边不能当成一回事。

官方接口差得更远。AskCrawl 在 2026 年 12 月 23 日把 30 道题同时问豆包 App 和火山方舟联网接口：App 列出的网址，接口也列出的只有 0.5%，[数据和算法都公开](https://github.com/askcrawlhq/doubao-app-vs-api)。所以报告里每个入口单独数，不合在一起。客户多用手机，就问 App；多用电脑，就问网页。

## HTTP and evidence

[AskCrawl compared 30 prompts on December 23, 2026](https://www.askcrawl.com/research/doubao-app-vs-ark-api/?ref=gh-geo-monitor). Across the 29 prompts with app URLs, Ark web search also listed 0.5% of them on average. Keep apps, websites and official APIs separate in reports.

This Python 3 example reads a free saved Yuanbao answer. The demo job may already be complete. For live collection, read `key` from `ASKCRAWL_API_KEY` and change the request ID for each new job. Reuse it after a timeout. The SDK’s `max_price` becomes the HTTP `X-Max-Price` header. One live question here costs at most `$0.0191`.

```py
import json, time, urllib.request as http

base = "https://api.askcrawl.com/v1"
key = "ac_DEMO-public-samples-no-charge"
max_price = "0.0191"
payload = {"prompts": ["500元以内的降噪耳机哪款值得买？"], "engines": ["yuanbao.app"], "samples": 1}

def call(path, body=None):
    headers = {"Authorization": "Bearer " + key}
    if body is not None:
        headers["Content-Type"] = "application/json"
        headers["Idempotency-Key"] = "geo-monitor-yuanbao-run-1"
        headers["X-Max-Price"] = max_price
    req = http.Request(base + path, body, headers)
    with http.urlopen(req, timeout=30) as response:
        return json.load(response)["data"]

job = call("/answers", json.dumps(payload).encode())["item"]
print(job["id"])
while job["counts"]["pending"]:
    time.sleep(job.get("retry_after_seconds") or 15)
    job = call("/jobs/" + job["id"])["item"]
for answer in call("/answers?limit=100&job_id=" + job["id"])["items"]:
    if answer["engine"] == "yuanbao.app":
        print(answer["status"], answer["text"], answer["citations"])
```

For a live answer, call `GET /v1/answers/{id}/evidence`. Check the **SHA-256** of the file from `raw_url` against `sha256`. Request `screenshot: true` only on supported surfaces and re-quote first. A captured Yuanbao share image adds `$0.0191`. Keep `screenshot_url` and the platform’s `share_url` separate. For larger result sets, follow `page.next_cursor` until empty.

## 怎么每周自动跑？

写上最多花多少，它就不再停下来问你，超过这个数一条都不提交。Mac 和 Linux 先运行 `which geo-monitor`，记下它的完整位置（定时任务里只写名字，多半找不到），再用 `crontab -e` 加一行，每周一早上 9 点：

```
0 9 * * 1  cd /你的文件夹 && ASKCRAWL_API_KEY=你的Key /完整位置/geo-monitor run --max-spend 5
```

Windows 在“任务计划程序”里建一个每周任务，运行同一条命令。上一期的回答存在 `数据` 文件夹里，对比要用，别删。

## 多个客户怎么分开？

题表和品牌表都有“客户”这一列，写上客户名就行，两张表里的写法要一样。一次跑完，每个客户一份报告，里面看不到别家的题和品牌；花费也按客户分开列。

## 数据从哪来？

回答由 [AskCrawl 的 GEO 监测接口](https://www.askcrawl.com/zh/geo-monitoring-api/?utm_source=pypi-geo-monitor) 采集：在真实的网页和手机 App 里提问，拿到用户看到的那份回答，连同它列出的来源。推荐了谁，由程序读每条回答来判断，也可能看错，要紧的几条请点开原文。

默认问这四个，用 `--engines` 换：

| 平台 | 编号 | 每条 | 来源分不分得清用没用 |
|---|---|--:|---|
| 豆包 App | `doubao.app` | `$0.0191` | 分得清 |
| DeepSeek App | `deepseek.app` | `$0.0221` | 分得清 |
| 元宝 App | `yuanbao.app` | `$0.0191` | 分得清 |
| 千问 App | `qwen.app` | `$0.0191` | 分得清；买东西的题多半直接给商品卡，不列来源 |

豆包、DeepSeek、元宝、千问、Kimi 的网页版，百度 AI 搜索，还有 ChatGPT、Gemini、Perplexity 也能问，编号见[平台和价格](https://www.askcrawl.com/zh/engines/?utm_source=pypi-geo-monitor)。

## 问多少题、多少次才看得出涨跌？

一家 AI 至少 10 道题、每题 3 次。少于这个数，报告照样列出每条回答和来源，只是不说涨跌。判断的办法是按题重抽样 5,000 次，两期差值的 95% 区间不过零，才写“变多了”或“变少了”。

10 道题、默认四个平台、各问 3 次，是 120 条回答，最多 `$2.382`。想先小试，留 2 道题，运行 `geo-monitor run --samples 1`，一共 8 条，最多 `$0.1588`，新账户送的 `$0.20` 够用。

## 花钱的规矩

- 先报价，你同意了才提交；写了 `--max-spend`，超过它一条都不提交。
- 中途断网、关电脑，再运行 `geo-monitor run` 就接着跑，不重复收费。
- 没采到的不收费，12 小时内再运行一次，只补这几条。
- AI 拒绝回答、或者没出现回答的，照常收费，不会自动再问。
- 刚跑完 12 小时内再运行，不会当成新的一期。真要再跑一期，加 `--new`。
- 一期没跑完就改了题表或平台，再运行会先问你：接着跑旧的，还是放下旧的、按新的重新报价。
- 一期没跑完时，别删 `数据` 文件夹：换一天再从头跑，就是新的一期，会重新收费。

## 常用写法

| 想做的 | 命令 |
|---|---|
| 换平台、换次数 | `geo-monitor run --engines doubao.web,kimi.app --samples 5` |
| 改了品牌表，重新出报告，不花钱 | `geo-monitor report` |
| 加题、换平台 | 直接改，对比只算两期都问过的题 |
| 导入的文件里没写日期 | `geo-monitor import 回答.csv --date 2026-12-22` |
| 出完报告直接打开 | 后面加 `--open` |

问题和建议：support@askcrawl.com。更新记录见 [CHANGELOG](https://github.com/askcrawlhq/geo-monitor/blob/main/CHANGELOG.md)。
