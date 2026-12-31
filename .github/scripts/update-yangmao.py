#!/usr/bin/env python3
"""羊毛动态抓取脚本：NodeSeek / V2EX / LowEndBox / LowEndTalk / free-for-dev / HN / GitHub / Reddit / Dev.to / Lobsters / Product Hunt（2026-12-09 扩大范围）
输出 yangmao.json。只收免费（免费/0元/免费额度/免费试用），要花钱的一律不要（2026-12-09 哥哥定）。
例外：2026-12-09 晚哥哥加的 AI 资讯/前景/高科技类关键词（AI资讯、AI前景、AI趋势、高科技、前沿科技、
AI芯片、智能机器人等）是资讯不按免费筛，但只收当天（上海时间）发布的，过了当天自动下架。
时效规则（2026-12-09 哥哥反馈滞后后改；2026-12-11 哥哥改保留时长）：
- 各源只抓最新：HN 用 search_by_date 且只收近 7 天，V2EX 按创建时间过滤，
  GitHub 按仓库创建时间倒序，Reddit 用 new 排序 RSS；
- 羊毛条目保留 7 天（没写明确有效期的也留满 7 天，明确已过期的提前下架）；
  AI 资讯类仍只收当天的，过了当天自动下架；
- 每条同时存原发布时间 ts 与首次抓取时间 fetched_at，列表按原发布时间倒序。
仅用标准库，GitHub Actions 与本地均可跑。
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
FRESH = 7 * 86400  # 新鲜/保留窗口：羊毛条目保留 7 天（2026-12-11 哥哥改：96h→7天；没写有效期的也留满 7 天，明确过期的提前下架）
TZ8 = datetime.timezone(datetime.timedelta(hours=8))

# 只收免费（2026-12-09 哥哥定：要花钱的一律不要，低价付费也不要）
SIGNAL = re.compile(
    r"(\bfree\b|免费|(?<![0-9.])0\s*元|\$\s*0(?![.,\d])|giveaway|免费额度|送额度|额度赠送|free\s+credits?|免费试用|试用金|试用码|free\s+trial|"
    r"赠送|白嫖|免费层|free tier|免费领|限时免费|(?<![0-9.])0\s*刀|零元|送\s*\d|赠\s*\d|注册送|新用户送|"
    r"首月免费|首年免费|免费体验|免费使用|免费用|白送|0\s*成本|no\s+cost|free\s+forever)",
    re.I,
)
# 这些词里的 free 不是免费的意思，判信号前先抹掉（freed/bug-free/free from 等）
NOTFREE = re.compile(r"(bug-free|free from|freed|freedom|freeing|toll-free|hands-free|carefree|freelanc\w*|freemium)", re.I)
# 明确要花钱的信号：出现且没有免费信号时直接排除（低价付费也不要）
PAID = re.compile(r"(\$\s*[1-9]\d*(\.\d+)?|\d+(\.\d+)?\s*(元|刀|美元|RMB|rmb|块)|\d+(\.\d+)?\s*R\s*/|\d+\s*%\s*off|折扣|促销|特价|优惠价|活动价|年付|月付|包月|包年|续费|充值|购买|下单|付费|收费|代认证|代过|包过)", re.I)
# 真免费校验（2026-12-17）：明确的免费_offer_信号，文章类来源必须命中才算羊毛；
# 只是标题/摘要里带 free 这个词的文章（如付费 GPU 租金测算、token 成本分析）不算。
OFFER = re.compile(
    r"(免费|(?<![0-9.])0\s*元|零元|\$\s*0(?![.,\d])|giveaway|免费额度|送额度|额度赠送|free\s+credits?|"
    r"免费试用|试用金|试用码|free\s+trial|赠送|白嫖|免费层|free\s+tier|免费领|限时免费|"
    r"(?<![0-9.])0\s*刀|送\s*\d|赠\s*\d|注册送|新用户送|首月免费|首年免费|免费体验|"
    r"免费使用|免费用|白送|0\s*成本|no\s+cost|free\s+forever|free\s+for\s+(everyone|all|students|developers)|"
    r"永久免费|免费版|免费计划|free\s+plan|free\s+version|免费开放|免费提供|免费获取|免费申请|"
    r"free\s+[\w/ ]{0,24}?credits?\b|free\s+(?:[\w-]+\s+){0,3}?(tools?|platform|service|app|software|hosting|server|vps|gpu|api|model|domain|subdomain|checker|scanner|timer|game|workspace|datasets?|bids?|autocomplete|chat|vpn|ssl|email)\b|"
    r"free\s+and\s+open|no\s+sign[- ]?up|免注册|无需注册|不用注册)",
    re.I,
)
# 付费价格/成本测算信号：正文出现真实价格（每小时租金、月费、成本分析）且无明确免费 offer 时排除，
# AI 资讯例外也不放行这类，避免付费条目标「免费」进 GPU/AI 分类。
PAID_BLOB = re.compile(
    r"((?:US\$|\$|¥|R\$)\s*[0-9]+[.,][0-9]+|(?:US\$|\$)\s*[1-9]\d*\b|"
    r"\d+(\.\d+)?\s*(元|刀|美元)/\s*(月|年|小时)|per\s+hour|por\s+hora|/\s*hour\b|每小时\s*[0-9]|"
    r"custo\s+mensal|monthly\s+cost|cost\s+per|租金|月租|alugar|rent(al)?\s+(price|cost)|pricing\s+guide)",
    re.I,
)
# 试用要绑卡/验卡的不算真免费羊毛（哥哥规矩：免费服务不绑卡/不实名/不充值）
CARD_REQUIRED = re.compile(
    r"(credit\s+card\s+(required|needed)|requires?\s+(a\s+)?credit\s+card|验卡|绑卡|绑定信用卡|"
    r"需要信用卡|信用卡验证|card\s+verification)",
    re.I,
)
# 文章类来源：帖子多是文章/讨论，必须有明确免费 offer 才收，裸 free 不算
ARTICLE_SOURCES = {"Dev.to", "Lobsters", "Hacker News", "Product Hunt", "YouTube", "GitHub热门", "什么值得买"}
ARTICLE_STYLE = re.compile(
    r"(\bi\s+(learned|built|replicated|signed up|tried|tested)\b|things i learned|how i\b|"
    r"lessons learned|day \d+:|audit\b.*first|vs\.?\s|comparison|review:|costs?\s+\d)",
    re.I,
)
STRONG_OFFER = re.compile(
    r"(免费额度|送额度|额度赠送|free\s+[\w/ ]{0,24}?credits?\b|giveaway|免费领|注册送|新用户送|"
    r"限时免费|免费试用|free\s+trial|试用金|试用码|首月免费|首年免费|赠送|白嫖)",
    re.I,
)
ENDED = re.compile(r"(已结束|已出|售罄|已过期|结束啦|ended|sold out|expired|已抢完|没了|涨价|提价|price (go(es)? up|increase|hike))", re.I)
# 二手/求购：标题常带【收】【出】【预出】等括号前缀，先剥掉括号再判；母号/代付/代充类一律算二手
RESALE = re.compile(r"^[\[【(（\s]*(预)?(出|售|转让|转手|求购|收|求|拼车|合租|车位|出售|低价出|打包出)|拼车|合租|车队|席位出售|包\s*push|求购|收购|母号|代付|代充|出售价格|溢价|剩余价值|telegram\s*频道|电报频道|频道，只推|加群|入群", re.I)
QUESTION = re.compile(r"^(ask\s*hn|what|how|why|which|请问|求助|有没有|怎么|如何|哪个好|求推荐)", re.I)
PRICE = re.compile(r"(\$\s*\d+(?:\.\d+)?(?:\s*/\s*(?:yr|year|mo|month|年|月))?|¥\s*\d+(?:\.\d+)?|\d+(?:\.\d+)?\s*(?:元|刀|美元)(?:\s*/\s*(?:年|月))?)")
DATE_ISO = re.compile(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})")
DATE_MD = re.compile(r"(?:截止|至|到|until|ends?)?\s*(\d{1,2})\s*月\s*(\d{1,2})\s*[日号]")

# 哥哥 2026-12-09 加的 AI 模型类关键词：抓取与分类都认这几个词（仍只收免费的，付费不收）
AI_MODEL_KEYWORDS = ["Ai模型", "克隆模型", "大模型", "换声模型", "换装模型", "换脸模型", "免费模型", "开源模型"]
AI_MODEL = re.compile(
    r"(ai\s*模型|克隆模型|大模型|换声模型|换装模型|换脸模型|免费模型|开源模型|声音克隆|语音克隆|换脸|换装|换声|"
    r"voice\s*clon\w*|voice\s*swap|face\s*swap|faceswap|virtual\s*try[- ]?on|outfit\s*swap|"
    r"open[- ]?source\s+(ai\s+)?model|free\s+(ai\s+)?model)",
    re.I,
)

# 哥哥 2026-12-09 晚加的 AI 资讯/前景/高科技类关键词（私聊 1516）：这类是资讯不是羊毛，不按免费筛，
# 但只收今天（Asia/Shanghai 当天 00:00 起）发布的，过了当天自动下架；其余羊毛仍只收免费。
# 同一条若本身带免费信号（真羊毛），按羊毛走 7 天保留窗口，不受当天限制。
AI_NEWS_KEYWORDS = ["AI资讯", "人工智能资讯", "AI新闻", "大模型发布", "模型发布", "AI发布",
                    "AI前景", "人工智能前景", "AI趋势", "高科技", "前沿科技", "科技前沿",
                    "AI芯片", "芯片", "半导体", "智能机器人", "机器人", "具身智能",
                    "自动驾驶", "量子计算", "航天", "火箭", "卫星", "脑机接口"]
AI_NEWS = re.compile(
    r"(ai\s*资讯|人工智能资讯|ai\s*新闻|人工智能新闻|大模型发布|模型发布|ai\s*发布|新模型发布|"
    r"ai\s*前景|人工智能前景|ai\s*趋势|人工智能趋势|高科技|前沿科技|科技前沿|"
    r"ai\s*芯片|人工智能芯片|芯片|半导体|光刻|智能机器人|人形机器人|机器人|具身智能|"
    r"自动驾驶|无人驾驶|量子计算|量子计算机|航天|火箭发射|卫星发射|脑机接口|"
    r"ai\s+news|artificial\s+intelligence\s+(news|trends?|future)|future\s+of\s+ai|ai\s+trends?|"
    r"llm\s+(release|launch)|model\s+release|ai\s+(model\s+)?(release|launch)|"
    r"ai\s+chips?|semiconductors?|humanoid\s+robots?|robotics|embodied\s+ai|"
    r"quantum\s+comput\w*|autonomous\s+driving|self[- ]driving|space\s+tech|rocket\s+launch|"
    r"frontier\s+technolog\w*|high[- ]?tech|\bagi\b)",
    re.I,
)
# 哥哥 2026-12-31 加的关键词方向：羊毛线报 / AI技巧 / AI变现 等。
# AI技巧/AI变现是「有用内容」不是免费羊毛：近 7 天可收，但没有明确免费 offer 时 price 留空、不打免费标签，
# 分类单列「AI技巧与变现」，和真免费羊毛分开。羊毛线报类仍须有免费信号才收（防线报软件广告）。
AI_SKILL_KEYWORDS = ["AI技巧", "AI变现", "AI赚钱", "AI副业", "AI搞钱", "提示词技巧", "AI工具免费", "薅羊毛", "羊毛线报", "白嫖"]
AI_SKILL = re.compile(
    r"(ai\s*(技巧|变现|赚钱|副业|搞钱|教学|教程|玩法)|提示词\s*(技巧|教程)|prompt\s*(技巧|教程|engineering\s+tips)|"
    r"make\s+money\s+with\s+ai|ai\s+side\s+hustle|ai\s+monetiz\w*)",
    re.I,
)
# 国外源优先（哥哥 2026-12-31 定）：权重国外 > 国内；国内源单源上限更低、筛选更严
SOURCE_WEIGHT = {"YouTube": 9, "X": 8, "Telegram": 8, "NodeSeek": 8, "GitHub热门": 7, "GitHub": 6,
                 "Product Hunt": 6, "V2EX": 6, "free-for-dev": 5, "Hacker News": 5,
                 "Reddit": 5, "LowEndBox": 5, "LowEndTalk": 3, "Dev.to": 3, "Lobsters": 3,
                 "什么值得买": 1}
SOURCE_CAP = {"什么值得买": 4, "YouTube": 12, "X": 12, "Telegram": 10, "GitHub热门": 8}

# 今天 00:00（上海时间）的 epoch：AI 资讯类只收这个时间之后发布的
_TODAY8 = datetime.datetime.now(TZ8).replace(hour=0, minute=0, second=0, microsecond=0)
TODAY_START = int(_TODAY8.timestamp())

# 分类对齐豆包旧羊毛站（aik.yzz.me）：服务器与容器 / AI额度与工具 / 建站与域名 / 其他免费，外加 GPU算力
CAT_RULES = [
    ("AI技巧与变现", AI_SKILL),
    # AI 资讯/高科技类并入「AI额度与工具」，不新增分类，免得页面分类对不上（哥哥 2026-12-09 私聊 1516 要求沿用现有分类）
    ("AI额度与工具", AI_NEWS),
    ("GPU算力", re.compile(r"(gpu|显卡|算力|h100|a100|4090|3090|cuda|训练卡|tpu)", re.I)),
    ("建站与域名", re.compile(r"(域名|domain|\.com\b|\.xyz\b|\.net\b|\.org\b|ssl|证书|whois|建站|wordpress|hosting|虚拟主机|dns)", re.I)),
    ("AI额度与工具", re.compile(r"(gpt|claude|gemini|llm|大模型|模型|token|api\s*(key|额度|免费)|ai\b|人工智能|chatgpt|deepseek|openai|anthropic|额度|credits|开源|工具|软件|self-host|ai\s*模型|克隆模型|换声模型|换装模型|换脸模型|免费模型|开源模型|声音克隆|语音克隆|换脸|换装|换声|voice\s*clon\w*|voice\s*swap|face\s*swap|faceswap|virtual\s*try[- ]?on|open[- ]?source\s+(ai\s+)?model|free\s+(ai\s+)?model)", re.I)),
    ("服务器与容器", re.compile(r"(vps|云服务器|云主机|cloud|ec2|主机|轻量|实例|ecs|server|服务器|独立服务器|dedicated|托管|物理机|容器|docker|kubernetes|k8s)", re.I)),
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
    return "其他免费"


def extract_price(title, summary):
    blob = title + " " + summary
    if OFFER.search(NOTFREE.sub("", blob)) or re.search(r"\bfree\b", NOTFREE.sub("", title), re.I):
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


FORUM_HOSTS = {"nodeseek.com", "www.nodeseek.com", "v2ex.com", "www.v2ex.com",
               "lowendtalk.com", "www.lowendtalk.com", "lobste.rs", "dev.to",
               "producthunt.com", "www.producthunt.com", "old.reddit.com",
               "www.reddit.com", "reddit.com", "news.ycombinator.com", "x.com", "t.me"}


def merchant_key(title, url):
    m = re.search(r"[【\[](.+?)[】\]]", title)
    if m:
        return m.group(1).strip().lower()[:20]
    p = urllib.parse.urlparse(url)
    host = p.netloc.lower()
    if host == "github.com":
        seg = [s for s in p.path.split("/") if s]
        return "github:" + (seg[0].lower() if seg else host)
    if host in FORUM_HOSTS:
        # 论坛帖子的「商家」不是论坛本身：同站无括号标题若都算一个商家，
        # 每商家 3 条上限会把正常帖子挤掉（如 FreeDns 免费永久域名帖，2026-12-11 恢复时修）。
        # 论坛帖按帖子路径区分，仍受单源 15 条上限约束；带【商家】括号的上面已按商家归类。
        return host + ":" + p.path.rstrip("/").lower()
    return host


def make_item(title, url, source, ts, summary=""):
    title = clean(title, 120)
    summary = clean(summary)
    if not title or not url:
        return None
    item = {
        "id": hashlib.sha1(norm_url(url).encode()).hexdigest()[:12],
        "title": title,
        "url": url.strip(),
        "source": source,
        "type": "羊毛",
        "category": classify(title, summary),
        "price": extract_price(title, summary),
        "expiry": extract_expiry(title, summary),
        "ts": int(ts),
        "fetched_at": NOW,
        "summary": summary,
    }
    # AI技巧/变现类没有明确免费 offer 时不打「免费」标签（真免费校验，防漏标加重）
    if item["category"] == "AI技巧与变现" and not OFFER.search(NOTFREE.sub("", title + " " + summary)):
        item["price"] = ""
    return item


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
        if keyword_filter and not (SIGNAL.search(title + " " + desc) or AI_NEWS.search(title + " " + desc)):
            continue
        item = make_item(title, link, source, ts, desc)
        if item:
            out.append(item)
    print(f"[{source}] {len(out)} raw")
    return out


def v2ex_items():
    out = []
    # 2026-12-09 扩大范围：加分享发现/分享创造/AI/域名/服务器/开源等节点（节点名经 API 核对）
    for node in ("deals", "free", "vps", "cloud", "share", "create", "openai", "domain",
                 "server", "opensource", "software", "dn", "ai-tools", "agent", "aigc", "prompts",
                 "ai"):
        try:
            data = json.loads(fetch(f"https://www.v2ex.com/api/topics/show.json?node_name={node}"))
        except Exception as e:
            print(f"[V2EX:{node}] fail: {e}")
            continue
        for t in data if isinstance(data, list) else []:
            # 节点列表会按回复顶起旧帖，只收新鲜窗口内创建的，避免旧帖冒充新帖
            if int(t.get("created", NOW)) < NOW - FRESH:
                continue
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
    # 只收近 7 天：search_by_date 按发布时间倒序（2026-12-11 保留窗口改 7 天）
    since = NOW - FRESH
    for q in ("free tier", "GPU credits", "free API", "free credits", "free VPS",
              "free AI model", "voice cloning", "face swap", "virtual try-on", "open source model",
              "free hosting", "free domain", "free LLM", "free GPU", "free trial",
              "open source TTS", "free subdomain", "AI credits", "free server", "text to speech",
              # 2026-12-09 晚哥哥加（私聊 1516）：AI 资讯/前景/高科技（acceptable 里只收今天的）
              "AI news", "future of AI", "AI trends", "AI chip", "humanoid robot",
              "artificial intelligence future", "frontier technology",
              "LLM release", "AI model release", "robotics", "quantum computing",
              "autonomous driving", "self-driving", "space tech", "rocket launch",
              "semiconductor", "embodied AI", "AGI", "AI launch"):
        url = ("https://hn.algolia.com/api/v1/search_by_date?tags=story&hitsPerPage=30"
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


def github_items():
    """GitHub Search API：按仓库创建时间倒序，只收近 7 天新建的免费工具/服务项目。"""
    out = []
    since = datetime.datetime.fromtimestamp(NOW - FRESH, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for q in ("free tier", "free api", "free credits", "voice cloning", "face swap", "ai model",
              "open source model", "free llm", "open source tts", "free domain", "free vps",
              "free hosting", "free ai", "text to speech", "virtual try on", "free gpu",
              # 2026-12-09 晚哥哥加的 AI 资讯方向：新发布的开源模型/工具仓（仍须带免费信号才收）
              "llm release", "open source llm", "ai agent", "robotics"):
        url = ("https://api.github.com/search/repositories?sort=created&order=desc&per_page=15&q="
               + urllib.parse.quote(f"{q} created:>{since}"))
        try:
            data = json.loads(fetch(url, timeout=20))
        except Exception as e:
            print(f"[GitHub:{q}] fail: {e}")
            continue
        time.sleep(2)  # 未登录搜索限速 10 次/分钟，组间歇一下免得被限流
        for repo in data.get("items", []) if isinstance(data, dict) else []:
            desc = repo.get("description") or ""
            if not SIGNAL.search(desc + " " + (repo.get("name") or "")):
                continue
            # 新建仓库里刷量/SEO 仓库很多：要求已有真实关注（星标或复刻）且不是复刻仓
            if repo.get("fork"):
                continue
            if int(repo.get("stargazers_count") or 0) < 3 and int(repo.get("forks_count") or 0) < 1:
                continue
            if len(desc) < 15:
                continue
            item = make_item(f"{repo.get('full_name', '')}：{desc}" if desc else repo.get("full_name", ""),
                             repo.get("html_url", ""), "GitHub",
                             parse_ts(repo.get("created_at", "")), desc)
            if item:
                out.append(item)
    print(f"[GitHub] {len(out)} raw")
    return out


def reddit_items():
    """Reddit 各版块 new 排序 RSS：只取新帖。数据中心 IP 可能 403，失败时静默跳过。"""
    out = []
    for sub in ("selfhosted", "freebies", "VPS", "opensource", "LocalLLaMA",
                "artificial", "Futurology", "technology"):
        try:
            root = ET.fromstring(fetch(f"https://old.reddit.com/r/{sub}/new/.rss", timeout=15))
        except Exception as e:
            print(f"[Reddit:{sub}] fail: {e}")
            continue
        ns = {"a": "http://www.w3.org/2005/Atom"}
        for e in root.findall("a:entry", ns):
            title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
            link_el = e.find("a:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""
            ts = parse_ts(e.findtext("a:updated", default="", namespaces=ns))
            if ts < NOW - FRESH:
                continue
            content = e.findtext("a:content", default="", namespaces=ns) or ""
            if not (SIGNAL.search(title + " " + content) or AI_NEWS.search(title + " " + content)):
                continue
            item = make_item(title, link, "Reddit", ts, content)
            if item:
                out.append(item)
    print(f"[Reddit] {len(out)} raw")
    return out


def atom_items(url, source, keyword_filter=True):
    """Atom 格式源（Product Hunt 等）。"""
    out = []
    ns = {"a": "http://www.w3.org/2005/Atom"}
    try:
        root = ET.fromstring(fetch(url))
    except Exception as e:
        print(f"[{source}] fetch fail: {e}")
        return out
    for e in root.findall("a:entry", ns):
        title = (e.findtext("a:title", default="", namespaces=ns) or "").strip()
        link_el = e.find("a:link", ns)
        link = link_el.get("href", "") if link_el is not None else ""
        ts = parse_ts(e.findtext("a:updated", default="", namespaces=ns) or
                      e.findtext("a:published", default="", namespaces=ns))
        content = e.findtext("a:content", default="", namespaces=ns) or e.findtext("a:summary", default="", namespaces=ns) or ""
        # Product Hunt 摘要尾巴带 "Discussion | Link" 噪音，抓取时就剥掉，免得翻译和页面都带上
        content = re.sub(r"\s*Discussion\s*\|\s*Link\s*$", "", content.strip())
        if ts < NOW - FRESH:
            continue
        if keyword_filter and not (SIGNAL.search(title + " " + content) or AI_NEWS.search(title + " " + content)):
            continue
        item = make_item(title, link, source, ts, content)
        if item:
            out.append(item)
    print(f"[{source}] {len(out)} raw")
    return out


def devto_items():
    """Dev.to 按标签 RSS（2026-12-09 实测可达），只留带免费信号的。"""
    out = []
    for tag in ("freetier", "opensource", "ai", "selfhosted", "freebies",
                # 2026-12-09 晚哥哥加：AI 资讯/大模型/机器人方向（资讯类只收当天的，acceptable 把关）
                "machinelearning", "llm", "robotics"):
        out += rss_items(f"https://dev.to/feed/tag/{tag}", "Dev.to", keyword_filter=True)
    return out


def _rel_ts(text):
    """YouTube 相对时间（3天前/2周前/5 hours ago）→ epoch；解析不了返回 0（按太旧处理）。"""
    t = (text or "").strip()
    m = re.match(r"(\d+)\s*(分钟|小时|天|周|个月|年)前", t)
    if m:
        unit = {"分钟": 60, "小时": 3600, "天": 86400, "周": 7 * 86400, "个月": 30 * 86400, "年": 365 * 86400}[m.group(2)]
        return NOW - int(m.group(1)) * unit
    m = re.match(r"(\d+)\s*(minute|hour|day|week|month|year)s?\s+ago", t, re.I)
    if m:
        unit = {"minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400, "month": 30 * 86400, "year": 365 * 86400}[m.group(2).lower()]
        return NOW - int(m.group(1)) * unit
    m = re.match(r"(\d+)\s*(m|h|d|w|mo|y)\s+ago", t, re.I)
    if m:
        unit = {"m": 60, "h": 3600, "d": 86400, "w": 7 * 86400, "mo": 30 * 86400, "y": 365 * 86400}[m.group(2).lower()]
        return NOW - int(m.group(1)) * unit
    return 0


def youtube_items():
    """YouTube 关键词搜索页（免登录，2026-12-31 实测可达）：sp=EgQIAxAB 只看本周，
    解析 ytInitialData 的 videoRenderer。羊毛线报类须有免费信号（acceptable 把关）；
    AI技巧/变现类按有用内容收、不打免费标签。"""
    out = []
    for kw in ("羊毛线报", "AI技巧", "AI变现", "免费额度 AI", "AI工具免费", "薅羊毛 免费", "白嫖 AI",
               "free AI credits", "AI side hustle free tools"):
        url = ("https://www.youtube.com/results?sp=EgQIAxAB&search_query="
               + urllib.parse.quote(kw))
        try:
            page = fetch(url, timeout=25).decode("utf-8", "replace")
            m = re.search(r"var ytInitialData = (\{.*?\});</script>", page, re.S)
            data = json.loads(m.group(1)) if m else {}
        except Exception as e:
            print(f"[YouTube:{kw}] fail: {e}")
            continue

        def walk(o):
            if isinstance(o, dict):
                if "videoRenderer" in o:
                    yield o["videoRenderer"]
                for v in o.values():
                    yield from walk(v)
            elif isinstance(o, list):
                for v in o:
                    yield from walk(v)

        kept_kw = 0
        for v in walk(data):
            if kept_kw >= 8:
                break
            vid = v.get("videoId") or ""
            title = "".join(r.get("text", "") for r in (v.get("title") or {}).get("runs", []))
            desc = "".join(r.get("text", "") for r in (v.get("descriptionSnippet") or {}).get("runs", []))
            ts = _rel_ts((v.get("publishedTimeText") or {}).get("simpleText", ""))
            if not vid or not ts or ts < NOW - FRESH:
                continue
            if not (SIGNAL.search(title + " " + desc) or AI_SKILL.search(title + " " + desc)):
                continue
            item = make_item(title, f"https://www.youtube.com/watch?v={vid}", "YouTube", ts, desc)
            if item:
                out.append(item)
                kept_kw += 1
        time.sleep(1)
    print(f"[YouTube] {len(out)} raw")
    return out


def telegram_items():
    """电报公开频道预览页 t.me/s/<频道>（免登录，2026-12-31 实测可达）。
    只接线报/免费类频道，仍须有免费信号才收（acceptable 把关）。"""
    out = []
    for ch in ("vpsxb", "freebies"):
        try:
            s = fetch(f"https://t.me/s/{ch}", timeout=25).decode("utf-8", "replace")
        except Exception as e:
            print(f"[Telegram:{ch}] fail: {e}")
            continue
        blocks = re.findall(
            r'data-post="([^"]+)".*?tgme_widget_message_text[^>]*>(.*?)</div>.*?'
            r'<time datetime="([^"]+)"', s, re.S)
        for post, body, when in blocks:
            ts = parse_ts(when)
            if ts < NOW - FRESH:
                continue
            text = clean(re.sub(r"<br\s*/?>", " ", body), 200)
            if not (SIGNAL.search(text) or AI_SKILL.search(text)):
                continue
            title = text[:80]
            item = make_item(title, f"https://t.me/{post}", "Telegram", ts, text)
            if item:
                out.append(item)
    print(f"[Telegram] {len(out)} raw")
    return out


def github_trending_items():
    """GitHub 热门（trending daily，免登录实测可达）：只收带免费/AI 信号的当日热门仓。"""
    out = []
    try:
        s = fetch("https://github.com/trending?since=daily", timeout=25).decode("utf-8", "replace")
    except Exception as e:
        print(f"[GitHub热门] fail: {e}")
        return out
    for row in s.split("Box-row")[1:]:
        m = re.search(r'href="/([\w.-]+/[\w.-]+)"', row)
        if not m:
            continue
        repo = m.group(1)
        pm = re.search(r'<p[^>]*class="[^"]*col-9[^"]*"[^>]*>(.*?)</p>', row, re.S)
        desc = clean(pm.group(1) if pm else "", 160)
        if not desc or not (SIGNAL.search(repo + " " + desc) or AI_SKILL.search(desc)
                            or AI_MODEL.search(desc)):
            continue
        item = make_item(f"{repo}：{desc}", f"https://github.com/{repo}", "GitHub热门", NOW,
                         desc + "（开源项目，免费使用）")
        if item:
            item["price"] = "免费"
            out.append(item)
    print(f"[GitHub热门] {len(out)} raw")
    return out


# X 账号（2026-12-31 逐个用镜像 RSS 验证存在、近期更新、内容对口）：
# 中文 AI/变现：宝玉、归藏、卡兹克、哥飞、AYi、柿子、沐阳、向阳乔木、苍何；
# 英文 AI 工具：Matt Wolfe；免费线报：VonBeau、Hunt4Freebies、Epic Games、GOG。
X_ACCOUNTS = ("dotey", "op7418", "Khazix0918", "gefei55", "AYi_AInotes", "yaohui12138",
              "yyyole", "vista8", "canghe", "mreflow", "VonBeau", "Hunt4Freebies",
              "EpicGames", "GOGcom")
# X 镜像（2026-12-31 实测账号 RSS 均可达；关键词搜索页返回空，只能订账号）多镜像轮换，哪个通走哪个
X_MIRRORS = ("nitter.cf", "nitter.gq", "xitter.cf", "teapaw.org", "teapawt.net")


def x_items():
    """X（推特）经 Nitter 社区镜像订账号 RSS（国外源，权重靠前）。
    镜像挂了自动换下一个；全挂静默跳过，不覆盖旧数据。仍须免费信号/AI技巧变现/
    当天 AI 资讯才收（acceptable 把关），AI技巧变现类不打免费标签。"""
    out = []
    for acc in X_ACCOUNTS:
        root = None
        for host in X_MIRRORS:
            try:
                root = ET.fromstring(fetch(f"https://{host}/{acc}/rss", timeout=20))
                break
            except Exception as e:
                print(f"[X:{acc}@{host}] fail: {e}")
        if root is None:
            continue
        # 单账号限条：免费线报号一天几十条美国邮寄样品，别冲掉中文 AI 内容
        acc_cap = 3 if acc in ("VonBeau", "Hunt4Freebies", "EpicGames", "GOGcom") else 5
        acc_kept = 0
        for it in root.iter("item"):
            if acc_kept >= acc_cap:
                break
            title = clean(re.sub(r"https?://\S+", " ", it.findtext("title") or ""), 120)
            desc = clean(re.sub(r"https?://\S+", " ", it.findtext("description") or ""), 200)
            ts = parse_ts(it.findtext("pubDate") or "")
            guid = (it.findtext("guid") or "").strip()
            if not title or not guid or ts < NOW - FRESH:
                continue
            if title.startswith(("Pinned:", "R to @", "RT by @")):
                continue
            if not (SIGNAL.search(title + " " + desc) or AI_SKILL.search(title + " " + desc)
                    or AI_NEWS.search(title + " " + desc)):
                continue
            item = make_item(title, f"https://x.com/{acc}/status/{guid}", "X", ts, desc)
            if item:
                out.append(item)
                acc_kept += 1
        time.sleep(0.5)
    print(f"[X] {len(out)} raw")
    return out


def smzdm_items():
    """什么值得买公开 API（国内源，量大广告多，筛最严）：只收标题明确免费/0元且带
    AI/额度/工具信号的，普通消费品打折一律不要。"""
    out = []
    for kw in ("免费额度", "AI免费", "免费会员"):
        url = "https://api.smzdm.com/v1/list?limit=20&keyword=" + urllib.parse.quote(kw)
        try:
            data = json.loads(fetch(url, timeout=20).decode("utf-8", "replace"))
        except Exception as e:
            print(f"[什么值得买:{kw}] fail: {e}")
            continue
        for r in ((data.get("data") or {}).get("rows") or []):
            title = clean(r.get("article_title") or "", 120)
            price = str(r.get("article_price") or "")
            ts = int(r.get("publish_date_lt") or 0)
            if ts < NOW - FRESH or not title:
                continue
            # 严筛：价格必须是免费/0元，或标题明确免费且是 AI/额度/工具类；带真实价格的消费品不要
            if re.search(r"[1-9]\d*(\.\d+)?\s*元", price):
                continue
            if not re.search(r"(免费|0\s*元|零元)", title + price):
                continue
            if not re.search(r"(ai|额度|api|模型|软件|云服务器|域名|免费会员|会员免费)", title, re.I):
                continue
            item = make_item(title, r.get("article_url") or "", "什么值得买", ts, price)
            if item:
                out.append(item)
    print(f"[什么值得买] {len(out)} raw")
    return out


def hot_items():
    """豆瓣热搜（hot.json）合并进朋友圈流：剧集/电影各一条汇总，type=热搜、price 留空，
    不冒充免费羊毛。hot.json 由同一 workflow 先更新（见 yangmao.yml），抓不到就用旧的。"""
    out = []
    try:
        hot = json.load(open("hot.json", encoding="utf-8"))
        ts = parse_ts(hot.get("updatedAt") or "")
    except Exception as e:
        print(f"[热搜] no hot.json: {e}")
        return out
    for key, label, url in (("tv", "热搜剧集", "https://m.douban.com/tv/"),
                            ("movie", "热搜电影", "https://m.douban.com/movie/")):
        titles = [t for t in hot.get(key, []) if t]
        if not titles:
            continue
        item = make_item(f"{label}：" + "、".join(titles[:8]),
                         url, "豆瓣热搜", ts,
                         "豆瓣热门" + ("剧集" if key == "tv" else "电影") + "：" + "、".join(titles))
        if item:
            item["type"] = "热搜"
            item["category"] = "热搜"
            item["price"] = ""
            out.append(item)
    print(f"[热搜] {len(out)} raw")
    return out


def acceptable(item):
    # 热搜条目（豆瓣热门合并进来）：不按羊毛规则筛，2 天内有效，永不打免费标签
    if item.get("type") == "热搜":
        return item["ts"] >= NOW - 2 * 86400
    if item["source"] == "B站":  # 哥哥 2026-12-31 定：去掉 B站源，旧条目一并下架
        return False
    blob = item["title"] + " " + item["summary"]
    blob_sig = NOTFREE.sub("", blob)
    title_sig = NOTFREE.sub("", item["title"])
    if ENDED.search(blob):
        return False
    if RESALE.search(item["title"]) or re.search(r"(出售价格|溢价|剩余价值|母号|代付|代充|代认证|包过)", blob):
        return False
    if QUESTION.search(item["title"].strip()):
        return False
    if item["source"] == "LowEndBox" and not re.search(r"(giveaway|free\s+(vps|server|hosting|credit|trial))", blob_sig, re.I):
        return False
    # AI 资讯/前景/高科技类只抓当天的：命中这类关键词、不是今天发布、且本身不是免费羊毛的，直接不收；
    # 带免费信号的真羊毛按羊毛走 7 天保留窗口，不受当天限制
    has_free = bool(SIGNAL.search(blob_sig))
    has_offer = bool(OFFER.search(blob_sig))
    # 真免费校验：绑卡/验卡试用不收；正文是付费价格/成本测算且无明确免费 offer 的不收（资讯例外也不放行）；
    # 文章类来源必须有明确免费 offer，标题带 free 的文章不算羊毛。
    if CARD_REQUIRED.search(re.sub(r"(不用|无需|免|不需要|没有|没|no)\s*(绑卡|信用卡|credit card)", "", blob, flags=re.I)):
        return False
    if item["source"] in ARTICLE_SOURCES and ARTICLE_STYLE.search(item["title"]) and not STRONG_OFFER.search(blob_sig):
        return False
    # 标题带真实价格（$2.10/mo 这类）且标题没有免费/0元：付费帖，免费月之类话术不放行
    if re.search(r"(?:US\$|\$|¥|€)\s*[1-9]\d*(\.\d+)?|\d+\s*%\s*off", item["title"], re.I) and not re.search(r"(免费|0\s*元|零元)", item["title"]):
        return False
    if PAID_BLOB.search(blob) and not has_offer:
        return False
    ai_news = bool(AI_NEWS.search(blob)) and item["ts"] >= TODAY_START
    if AI_NEWS.search(blob) and item["ts"] < TODAY_START and not has_free:
        return False
    # AI技巧/变现类（哥哥 2026-12-31 加）：近 7 天的有用内容可收，不要求免费信号，
    # 但卖课/付费引流不收（标题带真实价格且无免费信号的在上面已拦；这里再拦卖课话术）
    ai_skill = bool(AI_SKILL.search(blob)) and item["ts"] >= NOW - WEEK
    if ai_skill and re.search(r"(付费课程|买课|报名费|学费|私教|一对一指导|付费社群|会员价)", blob):
        return False
    if item["source"] in ARTICLE_SOURCES and not has_offer and not ai_skill:
        return False
    # 只收免费：标题带价格且标题没有免费信号 = 付费帖（低价也不要）；今天的 AI 资讯是资讯不按付费帖筛
    if PAID.search(item["title"]) and not SIGNAL.search(title_sig) and not ai_news and not ai_skill:
        return False
    if item["ts"] < NOW - WEEK:
        return False
    # 保留窗口 7 天（FRESH 与 WEEK 同为 7 天，上面已按 WEEK 拦过更旧的）；没写有效期的也留满 7 天，
    # 明确写了有效期且已过期的，在下面统一提前下架
    if item["expiry"]:
        try:
            if datetime.date.fromisoformat(item["expiry"]) < datetime.datetime.now(TZ8).date():
                return False
        except Exception:
            pass
    # 只收免费：必须有免费信号；低价付费（$12/yr 等）不再放行。
    # 例外：今天的 AI 资讯/前景/高科技类、近 7 天的 AI技巧/变现类是有用内容，不要求免费信号
    return bool(SIGNAL.search(blob_sig)) or ai_news or ai_skill


def score(item):
    s = 0
    if item["price"] == "免费":
        s += 50
    s += max(0, 48 - (NOW - item["ts"]) // 3600)
    # 国外源优先、国内源靠后（哥哥 2026-12-31 定）
    s += SOURCE_WEIGHT.get(item["source"], 0)
    if item["expiry"]:
        s += 5
    # 命中哥哥加的 AI 模型类关键词，稍微往前排，方便先看到
    if AI_MODEL.search(item["title"] + " " + item.get("summary", "")):
        s += 5
    # 今天的 AI 资讯/高科技类同样稍微往前排（只活一天，别被挤掉）
    if item["ts"] >= TODAY_START and AI_NEWS.search(item["title"] + " " + item.get("summary", "")):
        s += 5
    return s


def is_english(text):
    letters = [c for c in text if c.isalpha()]
    if len(letters) < 8:
        return False
    latin = sum(1 for c in letters if ord(c) < 128)
    cjk = sum(1 for c in letters if 0x4E00 <= ord(c) <= 0x9FFF)
    return latin / len(letters) > 0.6 and cjk / len(letters) < 0.1


def needs_zh(text):
    """需要翻译：字母够多且基本没有中文（含俄文等非英文，dict-chrome-ex sl=auto 能翻）。
    先剥掉链接和 Markdown 图片：V2EX 等摘要常是图片/链接串，字母全来自 URL，
    不剥会误判成英文、白白消耗翻译额度还记失败（2026-12-11 修）。"""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text or "")
    t = re.sub(r"!\[\S+", " ", t)  # 摘要截断时图片语法没闭合，残段也剥掉
    t = re.sub(r"https?://\S+", " ", t)
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 8:
        return False
    cjk = sum(1 for c in letters if 0x4E00 <= ord(c) <= 0x9FFF)
    return cjk / len(letters) < 0.1


def has_cjk(text):
    return any(0x4E00 <= ord(c) <= 0x9FFF for c in text or "")


def translate_zh(text):
    """免费翻译多通道：Google dict-chrome-ex → gtx → MyMemory → LibreTranslate 兜底；
    全失败返回 None，页面回退显示原文。2026-12-09 晚实测：gtx 与 MyMemory 在本地和
    Actions 都 429、Libre 公共实例挂，dict-chrome-ex 通道可用且支持 sl=auto（俄文等
    非英文也能翻），放第一。"""
    q = urllib.parse.quote(text[:450])
    # 通道0：Google dict-chrome-ex（Chrome 词典扩展同款端点，限速比 gtx 宽松得多）
    try:
        data = json.loads(fetch(
            f"https://translate.googleapis.com/translate_a/t?client=dict-chrome-ex&sl=auto&tl=zh-CN&q={q}",
            timeout=20))
        out = ""
        if isinstance(data, list) and data:
            if isinstance(data[0], str):
                out = data[0].strip()
            elif isinstance(data[0], list):
                # 实测格式 [["译文","en"]]：每段 [译文, 源语言]，取每段首元素拼接
                out = "".join(seg[0] for seg in data
                              if isinstance(seg, list) and seg and isinstance(seg[0], str)).strip()
        if out:
            return out
    except Exception:
        pass
    # 通道1：Google 翻译 gtx（无密钥）
    try:
        data = json.loads(fetch(
            f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=en&tl=zh-CN&dt=t&q={q}",
            timeout=20))
        out = "".join(seg[0] for seg in (data[0] or []) if seg and seg[0]).strip()
        if out:
            return out
    except Exception:
        pass
    # 通道2：MyMemory（带 de 邮箱额度更高，但当日额度用完会 429）
    url = f"https://api.mymemory.translated.net/get?q={q}&langpair=en|zh-CN&de=yangmao@bin999tool.github.io"
    try:
        data = json.loads(fetch(url, timeout=20))
        if str(data.get("responseStatus")) == "200":
            out = (data.get("responseData") or {}).get("translatedText", "").strip()
            if out and "MYMEMORY WARNING" not in out.upper() and "QUERY LENGTH LIMIT" not in out.upper():
                return out
    except Exception:
        pass
    # 通道3：LibreTranslate 公共实例（经常不稳定，只作兜底）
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


def strip_noise(text):
    """去掉摘要里的图片标记和链接再判断要不要翻译：V2EX 摘要常是整段图片/链接，
    字母全来自网址，误判成英文会记翻译失败、页面挂英文（2026-12-11 哥哥反馈）。"""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text or "")
    t = re.sub(r"!\[[^\]]*$", " ", t)  # 被截断的图片标记尾巴
    t = re.sub(r"https?://\S+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def title_en_part(title):
    """中英混排标题（如「免费服务清单更新：Add X」）取英文后半段判断是否漏译。"""
    if "：" in title:
        head, _, tail = title.partition("：")
        if has_cjk(head) and tail:
            return tail
    return title


def title_untranslated(it):
    part = title_en_part(it["title"])
    letters = sum(1 for c in part if c.isalpha())
    if not (needs_zh(part) and letters >= 12):
        return False
    tz = it.get("title_zh") or ""
    if not tz or tz == it["title"]:
        return True
    # 译文里英文后半段还原样留着（如「前缀：English：中文摘要」拼接）也算漏译
    tz_part = title_en_part(tz)
    return needs_zh(tz_part) and part.strip() in tz


def add_translations(items, limit=30, _retry=False):
    """给外文条目补 title_zh/summary_zh（已有译文不重复翻，省免费额度）。
    GitHub 条目标题是「owner/repo：英文描述」、摘要就是同一段描述：只翻一次摘要，
    标题译文由仓库名+摘要译文拼出，别翻两遍浪费额度。
    标题和摘要各自独立翻：Product Hunt 标题多是产品名（专有名词，翻译常原样返回或失败），
    不能因为标题没翻成就连摘要也不翻（2026-12-09 哥哥反馈 PH 三条全英文就是这个坑）。
    标题译文不含中文但摘要译好了，就拼「产品名：中文摘要」作标题译文。
    标题与摘要都翻失败才记 zh_fail_at，30 分钟内不重试，避免每 10 分钟一轮把免费额度撞光
    （原 2 小时太长：2026-12-11 08:37 一轮通道全失败，英文条目挂了近 2 小时，哥哥截图反馈）。"""
    done = 0
    fails = 0
    for it in items:
        if done >= limit:
            break
        summary = re.sub(r"\s*Discussion\s*\|\s*Link\s*$", "", it.get("summary", "").strip())
        if summary != it.get("summary", ""):
            it["summary"] = summary
        # 已有摘要译文若本身还是英文（旧版通道原样返回的假译文），清掉重翻
        if it.get("summary_zh") and needs_zh(strip_noise(it["summary_zh"])):
            it["summary_zh"] = ""
        # 摘要就是标题后半段时（free-for-dev），摘要译文取标题译文后半段——
        # 但后半段必须真有中文且与原文不同，否则是通道原样返回的假译文（2026-12-11 漏译根源）
        if it.get("title_zh") and not it.get("summary_zh") and summary and summary in it["title"] and "：" in it["title_zh"]:
            suffix = it["title_zh"].split("：", 1)[1].strip()
            if has_cjk(suffix) and suffix != summary.strip():
                it["summary_zh"] = clean(suffix, 200)
        # 摘要去掉图片/链接后不含英文正文的，不需要机器翻译：有中文正文直接用作摘要译文，
        # 只剩图片的给一句中文说明，免得挂英文摘要或记翻译失败
        s_text = strip_noise(summary)
        if summary and not it.get("summary_zh") and not needs_zh(s_text):
            if s_text and has_cjk(s_text):
                it["summary_zh"] = clean(s_text, 200)
            else:
                it["summary_zh"] = "（图片内容，点原帖查看）"
        if it.get("title_zh") and not title_untranslated(it) and (it.get("summary_zh") or not needs_zh(s_text)):
            continue
        # 标题、摘要任一需要翻译就处理（中英混排标题如「免费服务清单更新：Add X」合并算会漏）
        # 标题字母太少的多是规格串（如「[NQ] netcup eos 16C/64G/100G」），本身可读，
        # 不因标题单独触发翻译，免得翻不出中文还记失败；摘要需要翻时仍会顺带处理标题。
        title_letters = sum(1 for c in it["title"] if c.isalpha())
        if not (needs_zh(s_text) or title_untranslated(it) or (needs_zh(it["title"]) and title_letters >= 20)):
            continue
        if it.get("zh_fail_at") and NOW - int(it["zh_fail_at"]) < 30 * 60:
            continue
        title = it["title"]
        repo = ""
        if "：" in title and it.get("source") == "GitHub":
            repo, _, desc = title.partition("：")
            if "/" in repo and len(repo) < 60:
                zh_desc = translate_zh(summary or desc)
                if zh_desc:
                    it["title_zh"] = clean(f"{repo}：{zh_desc}", 120)
                    it["summary_zh"] = clean(zh_desc, 200)
                    it.pop("zh_fail_at", None)
                    done += 1
                else:
                    it["zh_fail_at"] = NOW
                    fails += 1
                time.sleep(0.4)
                continue
            repo = ""
        got = False
        zhs = ""
        if summary and needs_zh(s_text) and not it.get("summary_zh"):
            # 摘要在标题里时（free-for-dev）也要翻摘要本身，再拼标题译文，
            # 不能整段翻中英混排标题——通道常原样返回，英文就漏过去了
            zhs = translate_zh(s_text) or ""
            if zhs and zhs.strip() != s_text and has_cjk(zhs):
                it["summary_zh"] = clean(zhs, 200)
                got = True
                en_part = title_en_part(title)
                if title_untranslated(it) and en_part != title and en_part in summary:
                    prefix = title.split("：", 1)[0].strip()
                    head = re.split(r"[。！？]", it["summary_zh"])[0][:40]
                    it["title_zh"] = clean(f"{prefix}：{head}" if prefix else head, 120)
            time.sleep(0.4)
        # Product Hunt 标题是产品名，机器翻译会翻成「击剑者英特尔」这种错译：不翻标题，
        # 走下面「产品名：中文摘要」的拼接
        zh = translate_zh(title) if (title_untranslated(it) and it.get("source") != "Product Hunt") else ""
        if zh and zh.strip() == title.strip():
            zh = ""  # 通道原样返回不是译文，按失败处理走兜底/重试
        if zh and has_cjk(zh):
            it["title_zh"] = clean(zh, 120)
            got = True
        elif it.get("summary_zh"):
            # 标题是产品名等专有名词：保留原名，拼上中文摘要，页面一眼能看懂；
            # 中英混排标题（如「免费服务清单更新：Add X」）只留中文前缀+摘要首句，不重复英文
            head = re.split(r"[。！？]", it["summary_zh"])[0][:40]
            if "：" in title and has_cjk(title.split("：", 1)[0]) and title_en_part(title) != title:
                it["title_zh"] = clean(f"{title.split('：', 1)[0]}：{head}", 120)
            else:
                it["title_zh"] = clean(f"{title}：{it['summary_zh']}", 120)
            got = True
        if got:
            it.pop("zh_fail_at", None)
            done += 1
        else:
            it["zh_fail_at"] = NOW
            fails += 1
        time.sleep(0.4)
    if fails and not _retry:
        # 同轮再重试一次：通道抖动常是一过性的，别让英文条目挂到下一轮
        subset = [it for it in items
                  if title_untranslated(it)
                  or (needs_zh(strip_noise(it.get("summary", ""))) and not it.get("summary_zh"))]
        if subset:
            print(f"retrying translation for {len(subset)} items in same run")
            time.sleep(5)
            for it in subset:
                it.pop("zh_fail_at", None)
            done += add_translations(subset, limit=limit, _retry=True)
            fails = sum(1 for it in subset if title_untranslated(it))
    if fails:
        print(f"translation failed for {fails} items (free endpoints down/quota); will retry after 30min")
    return done


def main():
    raw = []
    raw += rss_items("https://rss.nodeseek.com/", "NodeSeek")
    raw += v2ex_items()
    raw += rss_items("https://lowendbox.com/feed/", "LowEndBox")
    raw += rss_items("https://lowendtalk.com/discussions/feed.rss", "LowEndTalk", keyword_filter=True)
    raw += freefordev_items()
    raw += hn_items()
    raw += github_items()
    raw += reddit_items()
    raw += devto_items()
    raw += rss_items("https://lobste.rs/rss", "Lobsters", keyword_filter=True)
    raw += atom_items("https://www.producthunt.com/feed", "Product Hunt")
    # 2026-12-31 哥哥扩大范围：国外源优先（YouTube/X/电报/GitHub热门），国内源靠后严筛（什么值得买；B站已按哥哥要求去掉）
    raw += youtube_items()
    raw += telegram_items()
    raw += github_trending_items()
    raw += x_items()
    raw += smzdm_items()
    # 羊毛+热搜合并一个流（哥哥 2026-12-31 定）
    raw += hot_items()

    if not raw:
        print("all sources failed; keeping old yangmao.json")
        return 1

    try:
        old = json.load(open("yangmao.json", encoding="utf-8"))
        # 上轮因漏译被暂存的条目也进合并池，翻好了这轮再发布，不丢条目
        old_items = old.get("items", []) + old.get("held", [])
        old_fp = old.get("fingerprint", "")
        ver = int(old.get("version", 0)) + 1
    except Exception:
        old_items, old_fp, ver = [], "", 1

    pool = {}
    for it in old_items + raw:
        prev = pool.get(it["id"])
        if prev:
            # 新抓的条目没译文时，沿用旧译文，别白翻；翻译失败时间也沿用，别每轮重试撞额度
            for k in ("title_zh", "summary_zh", "zh_fail_at"):
                if not it.get(k) and prev.get(k):
                    it[k] = prev[k]
            # 首次抓取时间保留最早的，别让旧条目看起来像刚抓到的
            if prev.get("fetched_at") and prev["fetched_at"] < it.get("fetched_at", NOW):
                it["fetched_at"] = prev["fetched_at"]
        it.setdefault("type", "羊毛")
        if it["type"] == "热搜":
            it["category"] = "热搜"
            it["price"] = ""
        else:
            # 分类规则更新后，旧条目也按新规则重分
            it["category"] = classify(it["title"], it.get("summary", ""))
            it["price"] = extract_price(it["title"], it.get("summary", ""))
            if it["category"] == "AI技巧与变现" and not OFFER.search(
                    NOTFREE.sub("", it["title"] + " " + it.get("summary", ""))):
                it["price"] = ""
        # 老数据没有 fetched_at 字段，用原发布时间兜底
        it.setdefault("fetched_at", it["ts"])
        pool[it["id"]] = it

    items = [it for it in pool.values() if acceptable(it)]

    items.sort(key=score, reverse=True)
    kept, fps = [], []
    for it in items:
        if it.get("type") == "热搜":  # 热搜剧集/电影标题相近，不参与去重
            kept.append(it)
            continue
        fp = title_fp(it["title"])
        dup = False
        for kfp in fps:
            if fp == kfp or (len(fp) > 8 and difflib.SequenceMatcher(None, fp, kfp).ratio() > 0.85):
                dup = True
                break
        if not dup:
            kept.append(it)
            fps.append(fp)

    counts, srccounts, final = {}, {}, []
    for it in kept:
        mk = merchant_key(it["title"], it["url"])
        if counts.get(mk, 0) >= 3:
            continue
        # 单源上限：国内源上限更低（哥哥 2026-12-31：国外优先、国内严筛），其余 15
        if srccounts.get(it["source"], 0) >= SOURCE_CAP.get(it["source"], 15):
            continue
        counts[mk] = counts.get(mk, 0) + 1
        srccounts[it["source"]] = srccounts.get(it["source"], 0) + 1
        final.append(it)

    final.sort(key=lambda x: x["ts"], reverse=True)
    hot_final = [it for it in final if it.get("type") == "热搜"]
    final = final[:120]
    for it in hot_final:  # 热搜汇总条目不被上限挤掉
        if it not in final:
            final.append(it)
    final.sort(key=lambda x: x["ts"], reverse=True)

    if len(final) < 3:
        print(f"too few items ({len(final)}); keeping old yangmao.json")
        return 1

    n_zh = add_translations(final)
    if n_zh:
        print(f"translated {n_zh} English items to Chinese")

    # 发布门槛：英文标题仍没译文的条目本轮不发布，暂存 held 下轮翻好再上，
    # 不让朋友圈挂纯英文标题（规格串等短标题不在此列）
    held = [it for it in final if title_untranslated(it)]
    if held:
        held_ids = {it["id"] for it in held}
        final = [it for it in final if it["id"] not in held_ids]
        print(f"holding {len(held)} untranslated items until next run: {[it['id'] for it in held]}")
        if len(final) < 3:
            print(f"too few items after hold ({len(final)}); keeping old yangmao.json")
            return 1

    fp_src = "|".join(f"{it['id']}:{it['title']}:{it.get('title_zh','')}:{it['price']}:{it['expiry']}:{it['category']}:{it.get('type','羊毛')}:{it['ts']}" for it in sorted(final, key=lambda x: x["id"]))
    fp = hashlib.sha256(fp_src.encode()).hexdigest()
    if fp == old_fp:
        print("unchanged; no version bump, no commit")
        return 0

    now_iso = datetime.datetime.now(TZ8).isoformat(timespec="seconds")
    doc = {"version": ver, "updatedAt": now_iso, "fingerprint": fp, "items": final, "held": held}
    with open("yangmao.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"yangmao.json v{ver}: {len(final)} items")
    for it in final[:8]:
        print(f"  [{it['category']}] {it['title'][:60]} | {it['source']} | {it['price']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
