"""Read feature titles and the lines beneath them from OTA poster images."""
import csv
import io
import logging
import re
import subprocess
from collections import defaultdict
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import Request, urlopen

from PIL import Image, ImageOps, UnidentifiedImageError

BADGES = {"新增", "优化", "修复", "升级"}
STOP = ("还有这些功能", "更新前请注意", "升级注意事项", "注意事项", "温馨提示", "以上功能")
LIMIT = 18 * 1024 * 1024


def image_url(attrs, article):
    for key in ("data-original", "data-src", "src"):
        url = urlsplit(urljoin(article, attrs.get(key) or ""))
        if url.path.endswith("/_next/image"):
            url = urlsplit(urljoin(article, parse_qs(url.query).get("url", [""])[0]))
        if url.scheme in {"http", "https"} and (url.hostname or "").endswith(".autoimg.cn") and re.search(
                r"\.(?:jpe?g|png|webp)(?:$|[!/])", url.path, re.I):
            return url._replace(scheme="https").geturl()
    return None


def compact(text):
    return re.sub(r"\W", "", text).casefold()


def poster_lines(raw):
    with Image.open(io.BytesIO(raw)) as original:
        w, h = original.size
        if w < 300 or h < 150 or w * h > 55_000_000:
            return []
        image = ImageOps.grayscale(original)
        if w < 1000:
            width = min(1100, w * 2)
            image = image.resize((width, round(h * width / w)), Image.Resampling.LANCZOS)
        out = io.BytesIO()
        image.save(out, format="PNG")
    process = subprocess.run(["tesseract", "stdin", "stdout", "-l", "chi_sim+eng",
                              "--psm", "6", "tsv"], input=out.getvalue(),
                             capture_output=True, check=True, timeout=100)
    groups = defaultdict(list)
    for word in csv.DictReader(io.StringIO(process.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
        if word["level"] == "5" and word["text"].strip():
            ident = tuple(word[k] for k in ("block_num", "par_num", "line_num"))
            groups[ident].append(word)
    lines = []
    for words in groups.values():
        top = min(int(w["top"]) for w in words)
        bottom = max(int(w["top"]) + int(w["height"]) for w in words)
        text = " ".join(w["text"].strip() for w in words)
        text = re.sub(r"(?<=[\u3400-\u9fff])\s+|\s+(?=[\u3400-\u9fff])", "", text)
        lines.append((top, bottom, text))
    return sorted(lines)


def blocks(lines, features):
    titles = {compact(f["feature"]): f["feature"] for f in features}
    result = {}
    for i, (top, bottom, title) in enumerate(lines):
        name = titles.get(compact(title))
        badge = compact(lines[i-1][2]) if i else ""
        if not name and badge in BADGES and 2 <= len(compact(title)) <= 24:
            name = title
        if not name:
            continue
        body = []
        height = bottom - top
        previous = bottom
        for y, end, text in lines[i + 1:]:
            key = compact(text)
            if (len(key) < 2 or key in titles or key.strip("◆♦") in BADGES or
                    any(marker in key for marker in STOP) or y - previous > 1.6 * height or
                    end - y > 0.94 * height or len(body) == 12):
                break
            body.append(text)
            previous = end
        if body:
            result[name] = ("\n".join(body), badge if badge in BADGES else "")
    return result


def extract(urls, features, headers):
    results = {}
    for url in dict.fromkeys(urls):
        with urlopen(Request(url, headers=headers), timeout=25) as response:
            raw = response.read(LIMIT + 1)
        if len(raw) > LIMIT:
            logging.warning("配图过大，跳过 %s", url)
            continue
        try:
            matches = blocks(poster_lines(raw), features)
        except UnidentifiedImageError:
            continue
        for title, (detail, action) in matches.items():
            results.setdefault(title, (detail, url, action))
    return results
