"""Collect sourced OTA feature mentions for the searchable GitHub Pages table."""
import argparse
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/updates.json"
BRANDS = "方程豹 仰望 腾势 比亚迪 小鹏 理想 蔚来 乐道 萤火虫 特斯拉 问界 智界 享界 尊界 尚界 极氪 小米 深蓝 阿维塔 启源 长安 银河 领克 吉利 坦克 魏牌 哈弗 欧拉 传祺 埃安 昊铂 智己 荣威 名爵 奇瑞 零跑 哪吒 岚图 猛士 奕派 极狐 宝马 奥迪 奔驰 保时捷 大众 日产 丰田 本田 smart 星途 路特斯".split()
ALIASES = {"铂智": "广汽丰田", "iCAR": "iCAR"}
ARTICLE = re.compile(r"https://www\.autohome\.com\.cn/news/\d+/\d+\.html$")
ACTION = re.compile(r"新增|增加|上线|支持|优化|修复|引入|带来|升级至|升级为")
TAXONOMY = json.loads((ROOT / "config/taxonomy.json").read_text())["domains"]


def fetch(url, headers):
    with urlopen(Request(url, headers=headers), timeout=25) as response:
        raw = response.read()
        charset = response.headers.get_content_charset()
        if not charset:
            meta = re.search(br'charset=["\']?([\w-]+)', raw[:4096], re.I)
            charset = meta[1].decode() if meta else "utf-8"
        return raw.decode("gb18030" if charset.lower() in {"gbk", "gb2312"} else charset)


def listing(html, url):
    items = []
    for card in re.findall(r'<div class="item">(.*?)</li>', html, re.S):
        link = re.search(r'<p class="title">\s*<a[^>]+href=(["\'])(.*?)\1[^>]*>(.*?)</a>', card, re.S)
        day = re.search(r'class="date">(\d{4}-\d\d-\d\d)<', card)
        if link and day:
            target = urlsplit(urljoin(url, unescape(link[2])))._replace(query="", fragment="").geturl()
            if ARTICLE.fullmatch(target):
                items.append((day[1], unescape(re.sub("<[^>]+>", "", link[3])).strip(), target))
    if not items:
        raise ValueError(f"专题页未能解析文章: {url}")
    return items


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = None
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag == "p" and "editor-paragraph" in dict(attrs).get("class", "").split():
            self.parts = []

    def handle_endtag(self, tag):
        if tag == "p" and self.parts is not None:
            self.paragraphs.append("".join(self.parts).strip())
            self.parts = None

    def handle_data(self, data):
        if self.parts is not None:
            self.parts.append(data)


def domains(feature):
    tags = []
    for domain, words in TAXONOMY.items():
        for word in words:
            pattern = r"(?<![a-z])" + re.escape(word) + r"(?![a-z])" if word.isascii() else re.escape(word)
            if re.search(pattern, feature, re.I):
                tags.append(domain)
                break
    return tags or ["待分类"]


def change_detail(feature, sentences):
    # A broad label in the introduction may have a more specific mention later.
    stem = re.sub(r"(?:使用)?(?:体验|功能|性能|模式)$", "", feature)
    if len(stem) < 2:
        stem = feature
    choices = []
    for sentence in sentences:
        for clause in re.split(r"[，；]", sentence):
            for part in clause.split("、"):
                if stem not in part:
                    continue
                part = re.sub(r"^.*?(?:功能包括|功能包含|优化包括|新增包括)", "", part)
                part = re.sub(r"^(?:此外|此外还|还有|并且|以及|同时|并)", "", part).strip()
                # Skip a repeated label or a list heading with no new information.
                remainder = part.replace(feature, "").replace(stem, "")
                remainder = re.sub(r"新增|优化|升级|改善|支持|实现|提升|体验|功能|等|包括|方面|还有", "", remainder)
                if len(remainder.strip(" ：:")) < 2:
                    continue
                if re.search(r"[和与]", part) and not re.search(r"支持|通过|实现|升级至|自动|可以", part):
                    continue
                if len(part) > 150:
                    continue
                score = 3 if re.search(r"升级至|升级到|升级为|可通过|允许|能够|可在|自动|Ver\.|\d+秒", part, re.I) else 1
                choices.append((score, part))
            # Keep a following explanatory clause only for a single named topic.
        match = re.search(re.escape(feature) + r"(?:功能)?[，：:]((?:用户|车主|车辆|驾驶员|系统|可以|可在|可通过|支持|能够|可自动)[^，；]{4,90})", sentence)
        if match and "、" not in sentence[:match.start()+len(feature)]:
            choices.append((4, feature + "：" + match[1]))
    if choices:
        return max(choices, key=lambda pair: pair[0])[1]
    return ""


def features(paragraphs):
    result = {}
    for paragraph in paragraphs:
        for clause in re.split(r"[，。；！？\n]", paragraph):
            for match in re.finditer(r"(" + ACTION.pattern + r")(.+?)(?=" + ACTION.pattern + r"|$)", clause):
                action, value = match.groups()
                value = re.sub(r"^(?:的)?(?:功能|内容|项目|升级)?(?:包括|涵盖|包含)[：:]?", "", value)
                for feature in re.split(r"[、]|以及|(?<=[一-龥A-Za-z）])(?:和|与)(?=[一-龥A-Za-z])", value):
                    feature = re.sub(r"等(?:多项|相关)?(?:新)?功能.*$", "", feature).strip(" ：:及与并（）()")
                    feature = re.sub(r"(?:等|功能)$", "", feature).strip()
                    if feature in {"体验", "系统", "版本", "优化", "用户", "更多", "功能"}:
                        continue
                    if 2 <= len(feature) <= 40 and not re.fullmatch(r"[共约超\d\s]+[项个种].*", feature):
                        result.setdefault(feature, action)
    sentences = [sentence for p in paragraphs for sentence in re.split(r"[。！？\n]", p)]
    return [{"feature": f, "action": a, "domains": domains(f),
             "detail": change_detail(f, sentences)} for f, a in result.items()]


def collect(item, headers):
    day, title, url = item
    parser = Paragraphs()
    parser.feed(fetch(url, headers))
    brand = next((b for b in BRANDS if b in title), "")
    brand = brand or next((b for alias, b in ALIASES.items() if alias in title), "待识别")
    version = re.search(r"\bOTA\s*[vV]?\s*(\d+(?:\.\d+)+)", title, re.I)
    return dict(date=day, title=title, url=url, brand=brand, version=version[1] if version else "",
                features=features(parser.paragraphs))


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument("--days", type=int, default=90)
    args = cli.parse_args()
    if args.days < 1:
        cli.error("--days must be positive")
    source = next(s for s in json.loads((ROOT / "config/sources.json").read_text())["sources"] if s["type"] == "autohome_ota")
    url = source["url"].split("#")[0]
    headers = {"User-Agent": "Mozilla/5.0 (compatible; OTA-Monitor/1.0)", **source.get("headers", {})}
    history = {a["url"]: a for a in json.loads(OUTPUT.read_text())} if OUTPUT.exists() else {}
    cutoff = (date.today() - timedelta(days=args.days - 1)).isoformat()
    pending = {a["url"]: (a["date"], a["title"], a["url"]) for a in history.values()
               if any("detail" not in f for f in a["features"])}
    seen = set()
    while url and url not in seen:
        seen.add(url)
        html = fetch(url, headers)
        items = listing(html, url)
        for item in items:
            if item[0] >= cutoff and not history.get(item[2], {}).get("features"):
                pending[item[2]] = item
        nxt = re.search(r'href=(["\'])([^"\']+/conjunction\.html)\1>下一页', html)
        url = urljoin(url, nxt[2]) if nxt and min(i[0] for i in items) >= cutoff else ""
    failed = 0
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(collect, i, headers): i for i in pending.values()}
        for job, item in jobs.items():
            try:
                article = job.result()
                if article["features"] or article["url"] not in history:
                    history[article["url"]] = article
            except (OSError, ValueError) as exc:
                logging.warning("抓取失败 %s: %s", item[2], exc)
                failed += 1
    if pending and failed == len(pending):
        raise SystemExit("全部详情页抓取失败")
    articles = sorted(history.values(), key=lambda a: (a["date"], a["url"]), reverse=True)
    supplements = json.loads((ROOT / "config/detail_sources.json").read_text())
    for article in articles:
        extra = supplements.get(article["url"], {})
        for feature in article["features"]:
            text = extra.get("details", {}).get(feature["feature"])
            if text:
                feature.update(detail=text, detail_source=extra["source"])
    tmp = OUTPUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(articles, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT)
    print(f"{len(articles)} 篇报道，{sum(len(a['features']) for a in articles)} 条功能线索，{failed} 篇抓取失败")


if __name__ == "__main__":
    main()
