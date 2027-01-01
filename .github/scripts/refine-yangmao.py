#!/usr/bin/env python3
"""朋友圈精选层（2027-01-01 Wang 定）：在原抓取后补官方/大论坛/Reddit/X，
剔垃圾、修分类摘要、按价值分排序、总量压到 60 条。仅标准库，失败不毁旧数据。
同日再收紧：Bloop/游戏平台/象棋/热搜/影视等弱相关全剔，只留强相关。"""
import datetime, email.utils, hashlib, html, json, re, sys
import urllib.parse, urllib.request, xml.etree.ElementTree as ET

NOW = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
TZ8 = datetime.timezone(datetime.timedelta(hours=8))
WEEK = 7 * 86400
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36"}

FREE = re.compile(r"(free|免费|0\s*元|零元|giveaway|免费额度|送额度|free\s+credits?|免费试用|free\s+trial|赠送|白嫖|free\s+tier|免费领|限时免费|注册送|新用户送|首月免费|免费体验|no\s+cost|free\s+forever|永久免费|免费版|free\s+plan)", re.I)
STRONG = re.compile(r"(免费额度|送额度|free\s+[\w/ ]{0,24}?credits?|giveaway|免费领|注册送|限时免费|免费试用|free\s+trial|赠送|白嫖|\$\s*0\b|0\s*元|零元|free\s+for\s+(everyone|all)|免费开放|免费提供)", re.I)
JUNK = re.compile(
    r"(gpt-?6|gemini\s*4\s*neon|gpt-?5\.5|claude\s*5\b|免费机场|机场订阅|节点订阅分享|"
    r"先充值|充值\s*1\s*元|充\s*1\s*元|首充|费用问题|收费吗|多少钱一个月|"
    r"代充|代付|母号|拼车|合租|出售|转让|求购|收购|加群|入群|电报频道|telegram\s*频道|"
    r"付费课程|买课|报名费|学费|私教|代认证|包过|验卡|绑卡才能|需要绑卡|credit\s+card\s+required)", re.I)
QUESTION = re.compile(r"^(ask\s*hn|what|how|why|which|请问|求助|有没有|怎么|如何|哪个好|求推荐|looking\s+for|request\s+for|.*[？?]\s*$)|求帮|求一个|求推荐|is\s+this\s+any\s+good|sponsorship\s+request", re.I)
BRAND = re.compile(r"(google|microsoft|adobe|canva|openai|anthropic|amazon|aws|azure|cloudflare|github|nvidia|apple|meta|阿里|腾讯|字节|百度|华为)", re.I)
# Wang 2027-01-01: 游戏等不相干全剔，只留 AI额度/工具/免费主机/域名/GPU/AI技巧
# 再收紧: Bloop/游戏平台/象棋/热搜/影视弱相关全剔，只强相关（见 strong_relevant）
GAME = re.compile(
    r"(epic|gog|steam|bloop|免费游戏|游戏免费|限时免费领.*游戏|payday|游戏入库|"
    r"game\s+giveaway|free\s+game|主机游戏|单机游戏|手游|网游|游戏礼包|游戏皮肤|dlc\b|"
    r"游戏平台|游戏站|小游戏|益智游戏|html5\s*游戏|game\s*(dev|development|platform)|"
    r"象棋|国际象棋|\bchess\b|围棋|五子棋|棋牌|free\s*fire|osu\b|sprite\s*sheet|"
    r"guessing\s+game|养宠|桌宠|磁带播放器)", re.I)
# 影视弱相关: 电影/剧集/综艺/热搜影视等; AI生成/配音/AI变现的强相关不误杀（junk 里放行）
FILM = re.compile(r"(热搜电影|热搜剧集|电影|剧集|电视剧|综艺|影视|影评|票房|豆瓣|"
                  r"\bfilms?\b|\bmovies?\b|public\s+domain\s+films)", re.I)
FILM_OK = re.compile(r"(ai\s*(视频|生成|变现|副业|赚钱)|视频生成|图生视频|配音|tts|声音克隆)", re.I)
# 弱相关新闻/讨论/课程: 只有话题没有可领的额度/工具，一律剔
WEAK = re.compile(
    r"(pricing\s+explained|prices?\s+(double|rise|increase)|涨价|价格说明|定价说明|"
    r"outlaws?\b|立法|法规|政策新闻|ai\s*健身|fitness|trading\s+rules|ai\s*trader|"
    r"\bcourse\b|课程|培训班|ebook|电子书|暗房|darkroom|star\s*\d+\s*并拿到赞助|"
    r"path\s*tracer|ray\s*tracing|low-poly|landmarks?|article\s+reader|voice\s+reader|"
    r"took\s+down|vpn\s+management|looking\s+for\s+feedback|删了吧|感觉还不如)", re.I)
RELEVANT = re.compile(r"(ai\b|人工智能|大模型|模型|token|\bapi\b|gpt|claude|gemini|deepseek|llm|chatgpt|openai|anthropic|额度|credits?|配音|tts|语音合成|声音克隆|视频生成|ai\s*视频|vids|\bgpu\b|显卡|算力|h100|a100|4090|cuda|tpu|vps|云服务器|云主机|免费主机|虚拟主机|hosting|云电脑|ec2|ecs|域名|domain|ssl|证书|建站|wordpress|dns|cloudflare|对象存储|存储桶|数据库|database|ai\s*(技巧|变现|赚钱|副业|搞钱|教程)|提示词)", re.I)

def strong_relevant(blob, source=""):
    """只强相关: 必须同时有强主题 + 可领/可用信号，沾边话题不算。
    强主题 = AI额度/token/API、免费云主机/VPS/域名/GPU、配音/转写/视频生成工具、AI变现。
    例: Bloop(Cloudflare免费栈+游戏平台)、象棋(AI分析)、热搜影视 都过不了这一关。"""
    b = blob.lower()
    offer = bool(STRONG.search(blob) or FREE.search(blob) or QUOTA.search(blob)
                 or AI_SKILL.search(blob)
                 or re.search(r"(开源|open[-\s]?source|不用登录|无需登录|不限次数|送\s*\d|体验|试用|清单|导航|白嫖|薅)", blob, re.I))
    if not offer:
        return False
    # AI 额度/模型/API: 模型词 + 额度类词，两者都要有
    if (re.search(r"(ai\b|大模型|llm|gpt|claude|gemini|deepseek|chatgpt|openai|anthropic|模型|人工智能)", b)
            and re.search(r"(额度|credits?|token|api|免费|free|送|试用|订阅|pro\b|plus\b|key\b|令牌|中转站|工具|tools?)", b)):
        return True
    # 免费基础设施: 免费信号 + VPS/主机/域名/GPU/存储等
    if (re.search(r"(免费|free|giveaway|送|0\s*元|\$\s*0|白嫖)", b)
            and re.search(r"(vps|云主机|云服务器|云电脑|虚拟主机|hosting|域名|domain|子域名|\bgpu\b|算力|显卡|colab|ssl|证书|对象存储|存储桶|数据库|database|服务器|server|cloudflare|workers)", b)):
        # VPN/节点/代理类弱相关不算基础设施羊毛
        if re.search(r"(\bvpn\b|节点|代理|机场|科学上网|wireguard)", b) and not re.search(r"(vps|云主机|域名)", b):
            return False
        return True
    # 配音/转写/字幕/AI视频生图工具
    if re.search(r"(配音|tts|语音合成|声音克隆|转文字|语音转|字幕|视频生成|ai\s*视频|vids|生图|图生视频|image\s+generation|video\s+generation)", b):
        return True
    # AI 技巧变现
    if AI_SKILL.search(blob):
        return True
    # 大厂官方活动 + 明确免费 offer
    if source.endswith("官方") and STRONG.search(blob):
        return True
    return False
QUOTA = re.compile(r"(\d+\s*(条|次|个|token|tokens|credits?|美元|刀|\$|元|gb|tb|核|g内存)|额度|quota|credits?)", re.I)
NOCARD = re.compile(r"(免绑卡|不用绑卡|无需绑卡|no\s+credit\s+card|免注册|无需注册|no\s+sign[- ]?up|免手机|不用手机号)", re.I)
AI_SKILL = re.compile(r"(ai\s*(技巧|变现|赚钱|副业|搞钱|教程)|提示词\s*(技巧|教程))", re.I)
SOURCE_W = {"Google官方": 30, "Microsoft官方": 28, "Adobe官方": 26, "Canva官方": 24,
            "Linux.do": 16, "美卡论坛": 12,
            "Slickdeals": 14, "Discourse Meta": 10, "Reddit": 13, "X": 15,
            "YouTube": 10, "NodeSeek": 9, "GitHub热门": 8, "V2EX": 7,
            "Product Hunt": 7, "Hacker News": 6, "什么值得买": 1, "Dev.to": 2, "Lobsters": 2}
SOURCE_CAP = {"什么值得买": 3, "Dev.to": 3, "Lobsters": 3, "LowEndTalk": 4,
              "Reddit": 8, "X": 10, "Linux.do": 8, "美卡论坛": 5, "Slickdeals": 6,
              "NodeSeek": 8, "V2EX": 7, "YouTube": 8, "Telegram": 6}

def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers=H)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()

def clean(t, limit=180):
    t = html.unescape(re.sub(r"<[^>]+>", " ", t or ""))
    t = re.sub(r"https?://\S+", " ", t)
    return re.sub(r"\s+", " ", t).strip()[:limit]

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
        return int(datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp())
    except Exception:
        return NOW

def classify(title, summary):
    blob = title + " " + summary
    if AI_SKILL.search(blob):
        return "AI技巧与变现"
    if re.search(r"(gpu|显卡|算力|h100|a100|4090|cuda|tpu)", blob, re.I):
        return "GPU算力"
    if re.search(r"(vids|ai\s*视频|视频生成|video\s+generation|gpt|claude|gemini|llm|大模型|模型|token|api|人工智能|chatgpt|deepseek|openai|anthropic|额度|credits|ai\b)", blob, re.I):
        return "AI额度与工具"
    if re.search(r"(域名|domain|ssl|证书|建站|wordpress|hosting|虚拟主机|dns)", blob, re.I):
        return "建站与域名"
    if re.search(r"(vps|云服务器|云主机|cloud|ec2|主机|实例|ecs|server|服务器|容器|docker|kubernetes)", blob, re.I):
        return "服务器与容器"
    return "其他免费"

def value_summary(it):
    blob = it["title"] + " " + it.get("summary", "")
    bits = []
    m = re.search(r"(\d+\s*(?:条|次|token|tokens|credits?|美元|刀|GB|TB))", blob, re.I)
    if m:
        bits.append("额度：" + m.group(1))
    if it.get("expiry"):
        bits.append("截止：" + it["expiry"])
    if NOCARD.search(blob):
        bits.append("免绑卡/免注册")
    if FREE.search(blob):
        bits.append("免费")
    return "；".join(bits)

def make(title, url, source, ts, summary=""):
    title, summary = clean(title, 120), clean(summary)
    if not title or not url or ts < NOW - WEEK:
        return None
    it = {"id": hashlib.sha1(url.strip().encode()).hexdigest()[:12], "title": title,
          "url": url.strip(), "source": source, "type": "羊毛",
          "category": classify(title, summary), "price": "免费" if FREE.search(title + summary) else "",
          "expiry": "", "ts": int(ts), "fetched_at": NOW, "summary": summary}
    m = re.search(r"(20\d{2})[-/](\d{1,2})[-/](\d{1,2})", title + summary)
    if m:
        try:
            it["expiry"] = datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
        except Exception:
            pass
    return it

def rss(url, source, need_free=True):
    out = []
    try:
        root = ET.fromstring(fetch(url))
    except Exception as e:
        print(f"[{source}] fail: {e}")
        return out
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = list(root.iter("item"))
    if entries:
        for e in entries:
            title = e.findtext("title") or ""
            link = e.findtext("link") or ""
            desc = e.findtext("description") or ""
            ts = parse_ts(e.findtext("pubDate") or "")
            if need_free and not (FREE.search(title + desc) or AI_SKILL.search(title + desc)):
                continue
            it = make(title, link, source, ts, desc)
            if it:
                out.append(it)
    else:
        for e in root.findall("a:entry", ns):
            title = e.findtext("a:title", default="", namespaces=ns) or ""
            link_el = e.find("a:link", ns)
            link = link_el.get("href", "") if link_el is not None else ""
            desc = e.findtext("a:summary", default="", namespaces=ns) or e.findtext("a:content", default="", namespaces=ns) or ""
            ts = parse_ts(e.findtext("a:updated", default="", namespaces=ns) or e.findtext("a:published", default="", namespaces=ns))
            if need_free and not (FREE.search(title + desc) or AI_SKILL.search(title + desc)):
                continue
            it = make(title, link, source, ts, desc)
            if it:
                out.append(it)
    print(f"[{source}] {len(out)} raw")
    return out

def extra_items():
    out = []
    # 大厂官方源：只收带免费信号的活动，失败静默
    out += rss("https://www.blog.google/rss/", "Google官方")
    out += rss("https://workspaceupdates.googleblog.com/feeds/posts/default?alt=rss", "Google官方")
    out += rss("https://blogs.microsoft.com/feed/", "Microsoft官方")
    out += rss("https://blog.adobe.com/en/feed.xml", "Adobe官方")
    out += rss("https://www.canva.com/newsroom/feed/", "Canva官方")
    # 大型知名论坛：公开 RSS，仍须免费/AI技巧信号
    out += rss("https://linux.do/latest.rss", "Linux.do")
    out += rss("https://www.uscardforum.com/latest.rss", "美卡论坛")
    out += rss("https://meta.discourse.org/latest.rss", "Discourse Meta")
    out += rss("https://slickdeals.net/newsearch.php?searchin=first&forumchoice%5B%5D=4&rss=1", "Slickdeals")
    # Reddit（Wang 指定）：公开 RSS，多版块，强免费信号才收，单源封顶
    for sub in ("eFreebies", "freebies", "deals", "selfhosted",
                "LocalLLaMA", "opensource", "VPS"):
        items = rss(f"https://www.reddit.com/r/{sub}/new.rss", "Reddit")
        out += [i for i in items if STRONG.search(i["title"] + " " + i["summary"])]
    # X（Wang 指定）：公开镜像订官方/线报账号，强信号才收
    for acc in ("Google", "Microsoft", "Adobe", "canva",
                "VonBeau", "Hunt4Freebies", "dotey", "op7418", "Khazix0918"):
        root = None
        for host in ("nitter.cf", "nitter.gq", "xitter.cf", "teapaw.org"):
            try:
                root = ET.fromstring(fetch(f"https://{host}/{acc}/rss", timeout=15))
                break
            except Exception:
                continue
        if root is None:
            print(f"[X:{acc}] all mirrors fail")
            continue
        kept = 0
        for e in root.iter("item"):
            if kept >= 3:
                break
            title = clean(re.sub(r"https?://\S+", " ", e.findtext("title") or ""), 120)
            desc = clean(re.sub(r"https?://\S+", " ", e.findtext("description") or ""))
            guid = (e.findtext("guid") or "").strip()
            ts = parse_ts(e.findtext("pubDate") or "")
            if not title or not guid or title.startswith(("Pinned:", "R to @", "RT by @")):
                continue
            if not (STRONG.search(title + desc) or AI_SKILL.search(title + desc)):
                continue
            it = make(title, f"https://x.com/{acc}/status/{guid}", "X", ts, desc)
            if it:
                out.append(it)
                kept += 1
        print(f"[X:{acc}] {kept} raw")
    return out

def junk(it):
    blob = it["title"] + " " + it.get("summary", "")
    # 热搜全剔（豆瓣热搜电影/剧集等弱相关，Wang 2027-01-01 再收紧），不再豁免
    if it.get("type") == "热搜" or it.get("category") == "热搜" or "热搜" in it.get("source", ""):
        return True
    # Bloop/游戏平台/象棋/游戏等全剔，哪怕沾 Cloudflare/AI 边
    if GAME.search(blob) or it["source"] in ("Epic官方", "GOG官方"):
        return True
    # 影视弱相关全剔；AI视频生成/配音/AI变现强相关放行到强相关门槛再判
    if FILM.search(blob) and not FILM_OK.search(blob):
        return True
    if JUNK.search(blob) or WEAK.search(blob):
        return True
    # 账号/席位买卖（600出48Team、老号带订阅等）
    if re.search(r"(\d+\s*(个|元)?\s*出|出\s*\d+\s*(个|team)|老号|账号出售|卖号)", blob, re.I):
        return True
    # Show HN / HN 小工具、装修家居等不相干一律剔（Wang 2027-01-01）
    if re.search(r"(show\s*hn|装修|家居|家装|室内设计|renovation|interior\s*design|home\s*design)", blob, re.I):
        return True
    # 只强相关：沾边话题（cloud/server/api/model 单词）不算，必须过 strong_relevant
    if not strong_relevant(blob, it.get("source", "")):
        return True
    if QUESTION.search(it["title"].strip()) and not STRONG.search(blob):
        return True
    # 文章类无明确 offer 不收（Dev.to 无名小工具等）
    if it["source"] in ("Dev.to", "Lobsters", "什么值得买") and not STRONG.search(blob):
        return True
    if it.get("expiry"):
        try:
            if datetime.date.fromisoformat(it["expiry"]) < datetime.datetime.now(TZ8).date():
                return True
        except Exception:
            pass
    return False

def score(it):
    blob = it["title"] + " " + it.get("summary", "")
    s = SOURCE_W.get(it["source"], 5)
    if BRAND.search(blob):
        s += 18
    if STRONG.search(blob):
        s += 16
    if QUOTA.search(blob):
        s += 10
    if NOCARD.search(blob):
        s += 8
    if it.get("price") == "免费":
        s += 8
    age_h = max(0, (NOW - it["ts"]) // 3600)
    s += max(0, 24 - age_h // 6)
    if it.get("expiry"):
        try:
            days = (datetime.date.fromisoformat(it["expiry"]) - datetime.datetime.now(TZ8).date()).days
            if 0 <= days <= 7:
                s += 12 - days
        except Exception:
            pass
    return s

def main():
    try:
        doc = json.load(open("yangmao.json", encoding="utf-8"))
    except Exception as e:
        print(f"no yangmao.json: {e}")
        return 1
    pool = {}
    for it in doc.get("items", []) + extra_items():
        key = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", it["title"].lower())[:48] or it["id"]
        prev = pool.get(key)
        if prev is None or score(it) > score(prev):
            if prev:
                for k in ("title_zh", "summary_zh", "zh_fail_at"):
                    if not it.get(k) and prev.get(k):
                        it[k] = prev[k]
            pool[key] = it
    items = [it for it in pool.values() if not junk(it)]
    for it in items:
        if it.get("type") != "热搜":
            it["category"] = classify(it["title"], it.get("summary", ""))
            # 摘要清洗：话题标签串/过短摘要换成价值信息，一眼能判断
            summ = it.get("summary", "")
            tags = len(re.findall(r"#\S+", summ))
            if tags >= 3 or len(clean(re.sub(r"#\S+", "", summ))) < 8:
                vs = value_summary(it)
                it["summary"] = vs or clean(re.sub(r"#\S+", "", summ))
                if it.get("summary_zh") and len(re.findall(r"#\S+", it["summary_zh"])) >= 3:
                    it["summary_zh"] = it["summary"]
    items.sort(key=lambda x: (score(x), x["ts"]), reverse=True)
    counts, final = {}, []
    for it in items:
        cap = SOURCE_CAP.get(it["source"], 10)
        if counts.get(it["source"], 0) >= cap:
            continue
        counts[it["source"]] = counts.get(it["source"], 0) + 1
        final.append(it)
        if len(final) >= 60:
            break
    if len(final) < 3:
        print("too few after refine; keep old")
        return 1
    fp_src = "|".join(f"{i['id']}:{i['title']}:{i.get('category','')}:{i['ts']}" for i in final)
    fp = hashlib.sha256(fp_src.encode()).hexdigest()
    if fp == doc.get("fingerprint"):
        print("refine unchanged")
        return 0
    doc["items"] = final
    doc["version"] = int(doc.get("version", 0)) + 1
    doc["updatedAt"] = datetime.datetime.now(TZ8).isoformat(timespec="seconds")
    doc["fingerprint"] = fp
    with open("yangmao.json", "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False, indent=2)
    print(f"refined: {len(final)} items, sources={counts}")
    for it in final[:10]:
        print(f"  [{score(it)}][{it['category']}] {it['title'][:60]} | {it['source']}")
    return 0

if __name__ == "__main__":
    sys.exit(main())
