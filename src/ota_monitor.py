"""Collect sourced OTA feature mentions for the searchable GitHub Pages table."""
import argparse
import json
import logging
import subprocess
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from .poster import extract, image_url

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
        self.images = []

    def handle_starttag(self, tag, attrs):
        if tag == "img":
            self.images.append(dict(attrs))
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
    return [{"feature": f, "action": a, "domains": domains(f), "detail": ""} for f, a in result.items()]


def collect(item, headers):
    day, title, url = item
    parser = Paragraphs()
    html = fetch(url, headers)
    # Hydrated articles store full body markup (including lazy-loaded images)
    # separately from their rendered preview and recommendation feed.
    payload = re.search(r'<script[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    body = ""
    if payload:
        props = json.loads(payload[1]).get("props", {}).get("pageProps", {})
        body = (props.get("articleContent") or {}).get("content") or ""
    parser.feed(body or html)
    candidates = features(parser.paragraphs)
    # Restrict images to the news body, excluding headers and recommendations.
    anchors = list(re.finditer(r'<p\b[^>]*\beditor-paragraph\b[^>]*>', html, re.I))
    pictures = Paragraphs()
    if body:
        pictures = parser
    elif anchors:
        stop = re.search(r'</article>|class=["\'][^"\']*(?:article-footer|article-bottom|recommend)', html[anchors[-1].end():], re.I)
        end = anchors[-1].end() + stop.start() if stop else html.find("<script", anchors[-1].end())
        pictures.feed(html[anchors[0].start():end if end > 0 else len(html)])
    urls = [image_url(attrs, url) for attrs in pictures.images]
    matches = extract([u for u in urls if u], candidates, headers)
    by_name = {f["feature"]: f for f in candidates}
    for name, (detail, source, action) in matches.items():
        if name not in by_name:
            by_name[name] = dict(feature=name, action=action, domains=domains(name))
            candidates.append(by_name[name])
        by_name[name].update(detail=detail, detail_source=source, detail_method="ocr")
    brand = next((b for b in BRANDS if b in title), "")
    brand = brand or next((b for alias, b in ALIASES.items() if alias in title), "待识别")
    version = re.search(r"\bOTA\s*[vV]?\s*(\d+(?:\.\d+)+)", title, re.I)
    return dict(date=day, title=title, url=url, brand=brand, version=version[1] if version else "",
                features=candidates, poster_checked=bool(body or any(urls)))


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
               if not a.get("poster_checked")}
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
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                logging.warning("抓取失败 %s: %s", item[2], exc)
                failed += 1
    if pending and failed == len(pending):
        raise SystemExit("全部详情页抓取失败")
    articles = sorted(history.values(), key=lambda a: (a["date"], a["url"]), reverse=True)
    verified = json.loads((ROOT / "config/detail_sources.json").read_text())
    for article in articles:
        overrides = verified.get(article["url"], {}).get("poster_details", {})
        for f in article["features"]:
            if f["feature"] in overrides:
                f.update(detail=overrides[f["feature"]], detail_method="verified")
                f.pop("detail_source", None)
    tmp = OUTPUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(articles, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT)
    print(f"{len(articles)} 篇报道，{sum(len(a['features']) for a in articles)} 条功能线索，{failed} 篇抓取失败")


if __name__ == "__main__":
    main()
