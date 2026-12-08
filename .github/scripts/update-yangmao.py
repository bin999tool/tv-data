#!/usr/bin/env python3
"""羊毛动态抓取脚本：NodeSeek / V2EX / LowEndBox / LowEndTalk / free-for-dev / HN
输出 yangmao.json（保留近 7 天）。仅用标准库，GitHub Actions 与本地均可跑。
"""
import datetime
import difflib
import email.utils
import hashlib
import html
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}
NOW = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
WEEK = 7 * 86400
TZ8 = datetime.timezone(datetime.timedelta(hours=8))

SIGNAL = re.compile(
    r"(free|免费|0\s*元|\$\s*0\b|giveaway|credit|额度|试用|trial|赠送|白嫖|免费层|free tier|"
    r"免费领|限时免费|0\s*刀|零元|送\s*\d|赠\s*\d|新用户|注册送|首月|首年|一分钱|1\s*元|一元)",
    re.I,
)
ENDED = re.compile(r"(已结束|已出|售罄|已过期|结束啦|ended|sold out|expired|已抢完|没了)", re.I)
RESALE = re.compile(r"^(出|售|转让|转手|求购|收|求|拼车|合租|车位|出售|低价出|打包出)|拼车|合租|车队|席位出售|包\s*push|求购|收购|telegram\s*频道|电报频道|频道，只推|加群|入群", re.I)
QUESTION = re.compile(r"^(what|how|why|which|请问|求助|有没有|怎么|如何|哪个好|求推荐)", re.I)
CHEAP = re.compile(r"(\$\s*(\d+(?:\.\d+)?)\s*(?:/|per\s+)?(?:yr|year|年))|(\b(\d+(?:\.\d+)?)\s*(?:刀|美元)\s*/\s*年)|(\$\s*(\d+(?:\.\d+)?)\s*/\s*mo)|((\d+(?:\.\d+)?)\s*元\s*/\s*年)|((\d+(?:\.\d+)?)\s*元\s*/\s*月)", re.I)
PRICE = re.compile(r"(\$\s*\d+(?:\.\d+)?(?:\s*/\s*(?:yr|year|mo|month|年|月))?|¥\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:元|刀|美元)(?:\s*/\s*(?:年|月))?)")
DATE_ISO = re.compile(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})")
DATE_MD = re.compile(r"(?:截止|至|到|until|ends?)?\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")

CAT_RULES = [
    ("GPU", re.compile(r"(gpu|显卡|算力|h100|a100|4090|3090|cuda|训练卡|tpu)", re.I)),
    ("域名", re.compile(r"(域名|domain|\.com\b|\.xyz\b|\.net\b|\.org\b|ssl|证书|whois)", re.I)),
    ("AI额度", re.compile(r"(gpt|claude|gemini|llm|大模型|模型|token|api\s*(key|额度|免费)|ai\b|人工智能|chatgpt|deepseek|openai|anthropic|额度|credits)", re.I)),
    ("云主机", re.compile(r"(vps|云服务器|云主机|cloud|ec2|主机|轻量|实例|ecs)", re.I)),
    ("服务器", re.compile(r"(server|服务器|独立服务器|dedicated|托管|物理机)", re.I)),
]


def fetch(url, timeout=30):
    req = urllib.request.Request(url, headers=H)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean(text, limit=140):
    if not text:
        return ""
    t = re.sub(r"<[^>]+>", " ", text)
    t = html.unescape(t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit]


def parse_ts(s):
    if not s:
        return NOW
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt:
            return int(dt.timestamp())
    except Exception:
        pass
    try:
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return int(dt.timestamp())
    except Exception:
        return NOW


def classify(title, summary):
    blob = title + " " + summary
    for name, pat in CAT_RULES:
        if pat.search(blob):
            return name
    return "其他"


def extract_price(title, summary):
    blob = title + " " + summary
    if re.search(r"(免费|free|\$\s*0\b|0\s*元|零元)", blob, re.I):
        return "免费"
    m = PRICE.search(blob)
    return m.group(1).replace(" ", "") if m else ""


def extract_expiry(title, summary):
    blob = title + " " + summary
    m = DATE_ISO.search(blob)
    if m:
        try:
            d = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.isoformat()
        except Exception:
            pass
    m = DATE_MD.search(blob)
    if m:
        today = datetime.datetime.now(TZ8).date()
        try:
            d = datetime.date(today.year, int(m.group(1)), int(m.group(2)))
            if d < today - datetime.timedelta(days=30):
                d = datetime.date(today.year + 1, int(m.group(1)), int(m.group(2)))
            return d.isoformat()
        except Exception:
            pass
    return ""


def norm_url(u):
    try:
        p = urllib.parse.urlparse(u.strip())
        qs = [(k, v) for k, v in urllib.parse.parse_qsl(p.query)
              if not k.lower().startswith(("utm_", "ref", "aff", "from"))]
        return urllib.parse.urlunparse((p.scheme, p.netloc.lower(), p.path.rstrip("/"),
                                        "", urllib.parse.urlencode(qs), ""))
    except Exception:
        return u.strip()


def title_fp(t):
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", t.lower())[:48]


def merchant_key(title, url):
    m = re.search(r"[【\[](.+?)[】\]]", title)
    if m:
        return m.group(1).strip().lower()[:20]
    host = urllib.parse.urlparse(url).netloc.lower()
    return host


def make_item(title, url, source, ts, summary=""):
    title = clean(title, 120)
    summary = clean(summary)
    if not title or not url:
        return None
    return {
        "id": hashlib.sha1(norm_url(url).encode()).hexdigest()[:12],
        "title": title,
        "url": url.strip(),
        "source": source,
        "category": classify(title, summary),
        "price": extract_price(title, summary),
        "expiry": extract_expiry(title, summary),
        "ts": int(ts),
        "summary": summary,
    }


def rss_items(url, source, keyword_filter=False):
    out = []
    try:
        root = ET.fromstring(fetch(url))
    except Exception as e:
        print(f"[{source}] fetch fail: {e}")
        return out
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        desc = it.findtext("description") or ""
        ts = parse_ts(it.findtext("pubDate") or "")
        if keyword_filter and not SIGNAL.search(title + " " + desc):
            continue
        item = make_item(title, link, source, ts, desc)
        if item:
            out.append(item)
    print(f"[{source}] {len(out)} raw")
    return out


def v2ex_items():
    out = []
    for node in ("deals", "free", "vps", "cloud"):
        try:
            data = json.loads(fetch(f"https://www.v2ex.com/api/topics/show.json?node_name={node}"))
        except Exception as e:
            print(f"[V2EX:{node}] fail: {e}")
            continue
        for t in data if isinstance(data, list) else []:
            item = make_item(t.get("title", ""), t.get("url", ""), "V2EX",
                             t.get("created", NOW), t.get("content", ""))
            if item:
                out.append(item)
    print(f"[V2EX] {len(out)} raw")
    return out


def freefordev_items():
    out = []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(fetch("https://github.com/ripienaar/free-for-dev/commits/master.atom"))
    except Exception as e:
        print(f"[free-for-dev] fail: {e}")
        return out
    for e in root.findall("a:entry", ns):
        title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
        link_el = e.find("a:link", ns)
        link = link_el.get("href", "") if link_el is not None else ""
        ts = parse_ts(e.findtext("a:updated", default="", namespaces=ns))
        content = e.findtext("a:content", default="", namespaces=ns) or ""
        if title.lower().startswith("merge") or re.search(r"readme", title, re.I):
            continue
        item = make_item("免费服务清单更新：" + title, link, "free-for-dev", ts, content)
        if item:
            item["price"] = "免费"
            out.append(item)
    print(f"[free-for-dev] {len(out)} raw")
    return out


def hn_items():
    out = []
    since = NOW - WEEK
    for q in ("free tier", "GPU credits", "free API", "free credits", "free VPS"):
        url = ("https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=20"
               f"&numericFilters=created_at_i>{since}&query={urllib.parse.quote(q)}")
        data = None
        for _ in range(2):
            try:
                data = json.loads(fetch(url))
                break
            except Exception as e:
                last = e
        if data is None:
            print(f"[HN:{q}] fail: {last}")
            continue
        for hit in data.get("hits", []):
            link = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
            item = make_item(hit.get("title", ""), link, "Hacker News",
                             hit.get("created_at_i", NOW), hit.get("story_text", "") or "")
            if item:
                out.append(item)
    print(f"[HN] {len(out)} raw")
    return out


def acceptable(item):
    blob = item["title"] + " " + item["summary"]
    if ENDED.search(blob):
        return False
    if RESALE.search(item["title"]):
        return False
    if QUESTION.search(item["title"].strip()):
        return False
    if item["source"] == "LowEndBox" and not (PRICE.search(item["title"]) or re.search(r"(giveaway|deal|discount|%\s*off|free\s+(vps|server|hosting|credit))", item["title"], re.I)):
        return False
    if item["ts"] < NOW - WEEK:
        return False
    if item["expiry"]:
        try:
            if datetime.date.fromisoformat(item["expiry"]) < datetime.datetime.now(TZ8).date():
                return False
        except Exception:
            pass
    if SIGNAL.search(blob):
        return True
    m = CHEAP.search(blob)
    if m:
        nums = [g for g in m.groups() if g and re.fullmatch(r"\d+(?:\.\d+)?", g)]
        if not nums:
            return False
        v = float(nums[0])
        g0 = m.group(0)
        if "元" in g0:
            return v <= 100 if "/年" in g0.replace(" ", "") or "年" in g0 else v <= 10
        if "/mo" in g0.lower():
            return v <= 1
        return v <= 12
    return False


def score(item):
    s = 0
    if item["price"] == "免费":
        s += 50
    s += max(0, 30 - (NOW - item["ts"]) // 86400 * 4)
    s += {"NodeSeek": 8, "V2EX": 6, "LowEndBox": 6, "free-for-dev": 5, "Hacker News": 4, "LowEndTalk": 3}.get(item["source"], 0)
    if item["expiry"]:
        s += 5
    return s


def is_english(text):
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 8:
        return False
    latin = sum(1 for c in letters if ord(c) < 128)
    cjk = sum(1 for c in letters if 0x4E00 <= ord(c) <= 0x9FFF)
    return latin / len(letters) > 0.6 and cjk / len(letters) < 0.1


def translate_zh(text):
    """免费翻译：MyMemory（带 de 邮箱额度更高）→ LibreTranslate 公共实例兜底；
    全失败返回 None，页面回退显示原文。在 Actions 环境跑，IP 额度与本地不同。"""
    q = urllib.parse.quote(text[:450])
    url = f"https://api.mymemory.translated.net/get?q={q}&langpair=en|zh-CN&de=yangmao@bin999tool.github.io"
    try:
        data = json.loads(fetch(url, timeout=20))
        if str(data.get("responseStatus")) == "200":
            out = (data.get("responseData") or {}).get("translatedText", "").strip()
            if out and "MYMEMORY WARNING" not in out.upper() and "QUERY LENGTH LIMIT" not in out.upper():
                return out
    except Exception:
        pass
    for host in ("https://translate.astian.org/translate", "https://lt.vern.cc/translate"):
        try:
            body = json.dumps({"q": text[:450], "source": "en", "target": "zh", "format": "text"}).encode()
            req = urllib.request.Request(host, data=body, headers={**H, "Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                data = json.loads(r.read())
            out = (data.get("translatedText") or "").strip()
            if out:
                return out
        except Exception:
            continue
    return None


def add_translations(items, limit=12):
    """给英文条目补 title_zh/summary_zh（已有译文不重复翻，省免费额度）。"""
    done = 0
    for it in items:
        if done >= limit:
            break
        if it.get("title_zh"):
            continue
        if not is_english(it["title"] + " " + it.get("summary", "")):
            continue
        zh = translate_zh(it["title"])
        if zh:
            it["title_zh"] = clean(zh, 120)
            done += 1
        if it.get("summary") and is_english(it["summary"]):
            zhs = translate_zh(it["summary"])
            if zhs:
                it["summary_zh"] = clean(zhs, 200)
        time.sleep(0.4)
    return done


def main():
    raw = []
    raw += rss_items("https://rss.nodeseek.com/", "NodeSeek")
    raw += v2ex_items()
    raw += rss_items("https://lowendbox.com/feed/", "LowEndBox")
    raw += rss_items("https://lowendtalk.com/discussions/feed.rss", "LowEndTalk", keyword_filter=True)
    raw += freefordev_items()
    raw += hn_items()

    if not raw:
        print("all sources failed; keeping old yangmao.json")
        return 1

    try:
        old = json.load(open("yangmao.json", encoding="utf-8"))
        old_items = old.get("items", [])
        old_fp = old.get("fingerprint", "")
        ver = int(old.get("version", 0)) + 1
    except Exception:
        old_items, old_fp, ver = [], "", 1

    pool = {}
    for it in old_items + raw:
        prev = pool.get(it["id"])
        if prev:
            # 新抓的条目没译文时，沿用旧译文，别白翻
            for k in ("title_zh", "summary_zh"):
                if not it.get(k) and prev.get(k):
                    it[k] = prev[k]
        pool[it["id"]] = it

    items = [it for it in pool.values() if acceptable(it)]

    items.sort(key=score, reverse=True)
    kept, fps = [], []
    for it in items:
        fp = title_fp(it["title"])
        dup = False
        for kfp in fps:
            if fp == kfp or (len(fp) > 8 and difflib.SequenceMatcher(None, fp, kfp).ratio() > 0.85):
                dup = True
                break
        if not dup:
            kept.append(it)
            fps.append(fp)

    counts, final = {}, []
    for it in kept:
        mk = merchant_key(it["title"], it["url"])
        if counts.get(mk, 0) >= 2:
            continue
        counts[mk] = counts.get(mk, 0) + 1
        final.append(it)

    final.sort(key=lambda x: x["ts"], reverse=True)
    final = final[:120]

    if len(final) < 3:
        print(f"too few items ({len(final)}); keeping old yangmao.json")
        return 1

    n_zh = add_translations(final)
    if n_zh:
        print(f"translated {n_zh} English items to Chinese")

    fp_src = "|".join(f"{it['id']}:{it['title']}:{it.get('title_zh','')}:{it['price']}:{it['expiry']}" for it in sorted(final, key=lambda x: x["id"]))
    fp = hashlib.sha256(fp_src.encode()).hexdigest()
    if fp == old_fp:
        print("unchanged; no version bump, no commit")
        return 0

    now_iso = datetime.datetime.now(TZ8).isoformat(timespec="seconds")
    doc = {"version": ver, "updatedAt": now_iso, "fingerprint": fp, "items": final}
    with open("yangmao.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"yangmao.json v{ver}: {len(final)} items")
    for it in final[:8]:
        print(f"  [{it['category']}] {it['title'][:60]} | {it['source']} | {it['price']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
