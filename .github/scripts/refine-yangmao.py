#!/usr/bin/env python3
"""朋友圈精选层（2027-01-01 Wang 定）：在原抓取后补官方/大论坛/Reddit/X，
剔垃圾、修分类摘要、按价值分排序、总量压到 60 条。仅标准库，失败不毁旧数据。
同日再收紧：Bloop/游戏平台/象棋/热搜/影视等弱相关全剔。
同日晚修正条数太少/新源没进来：Reddit 官方 RSS 已停改 OpenRSS、Linux.do 改
福利羊毛版 RSS、入选信号放宽、强相关不够时中档相关补位到约 45 条、
给 Reddit/X/大论坛/官方留名额保多样性。"""
import datetime, email.utils, hashlib, html, json, re, sys
import urllib.error, urllib.parse, urllib.request, xml.etree.ElementTree as ET

NOW = int(datetime.datetime.now(datetime.timezone.utc).timestamp())
TZ8 = datetime.timezone(datetime.timedelta(hours=8))
WEEK = 7 * 86400
H = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/120 Safari/537.36", "Accept-Encoding": "identity"}

FREE = re.compile(r"(free|免费|0\s*元|零元|giveaway|免费额度|送额度|free\s+credits?|免费试用|free\s+trial|赠送|白嫖|free\s+tier|免费领|限时免费|注册送|新用户送|首月免费|免费体验|no\s+cost|free\s+forever|永久免费|免费版|free\s+plan)", re.I)
STRONG = re.compile(r"(免费额度|送额度|free\s+[\w/ ]{0,24}?credits?|giveaway|免费领|注册送|限时免费|免费试用|free\s+trial|赠送|白嫖|\$\s*0\b|0\s*元|零元|free\s+for\s+(everyone|all)|免费开放|免费提供)", re.I)
JUNK = re.compile(
    r"(gpt-?6|gemini\s*4\s*neon|gpt-?5\.5|claude\s*5\b|免费机场|机场订阅|节点订阅分享|"
    r"先充值|充值\s*1\s*元|充\s*1\s*元|首充|费用问题|收费吗|多少钱一个月|"
    r"代充|代付|母号|拼车|合租|出售|转让|求购|收购|加群|入群|电报频道|telegram\s*频道|porn|成人视频|色情|"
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
    r"took\s+down|vpn\s+management|looking\s+for\s+feedback|删了吧|感觉还不如|"
    r"播放器|media\s+player|authorization\s+fails|oauth.*fails|报错求助|求助帖)", re.I)
# 入选信号（比 FREE 宽）：论坛羊毛帖常只写送/抽/兑换码/公益站，不写免费二字
OFFER = re.compile(r"(免费|free|白嫖|羊毛|送\s*\d|赠送|抽奖|抽\s*\d+\s*(个|份|名)|兑换码|注册码|邀请码|额度|credits?|token|试用|体验卡|公益站|学生.*(免费|认证|优惠)|0\s*元|零元|\$\s*0|giveaway|限时|注册送|新用户|首月|永久免费|always\s+free)", re.I)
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
def medium_relevant(blob, source=""):
    """中档相关（强相关不够 45 条时补位）：相关主题 + 可领/可用信号。
    例: 开源 TTS/生图工具、免费档清单、学生免费、公益站、免费域名/主机经验帖。
    游戏/影视/热搜/提问/买卖仍由 junk() 先剔，不靠这里放行。"""
    if not RELEVANT.search(blob):
        return False
    if OFFER.search(blob) or FREE.search(blob):
        return True
    if re.search(r"(开源|open[-\s]?source|自托管|self-hosted|docker|nas|本地部署)", blob, re.I) \
            and re.search(r"(ai\b|模型|tts|配音|生图|视频生成|llm|gpt|claude|gemini|浏览器|服务器|主机)", blob, re.I):
        return True
    return False
QUOTA = re.compile(r"(\d+\s*(条|次|个|token|tokens|credits?|美元|刀|\$|元|gb|tb|核|g内存)|额度|quota|credits?)", re.I)
NOCARD = re.compile(r"(免绑卡|不用绑卡|无需绑卡|no\s+credit\s+card|免注册|无需注册|no\s+sign[- ]?up|免手机|不用手机号)", re.I)
AI_SKILL = re.compile(r"(ai\s*(技巧|变现|赚钱|副业|搞钱|教程|线报|情报)|提示词\s*(技巧|教程)|免费薅|薅羊毛|线报|情报)", re.I)
SOURCE_W = {"Google官方": 30, "Microsoft官方": 28, "Adobe官方": 26, "Canva官方": 24,
            "Linux.do": 16, "美卡论坛": 12,
            "Slickdeals": 14, "Discourse Meta": 10, "Reddit": 13, "X": 15,
            "YouTube": 10, "NodeSeek": 9, "GitHub热门": 8, "V2EX": 7,
            "Product Hunt": 7, "Hacker News": 6, "什么值得买": 1, "Dev.to": 2, "Lobsters": 2}
SOURCE_CAP = {"什么值得买": 3, "Dev.to": 3, "Lobsters": 3, "LowEndTalk": 6,
              "Reddit": 12, "X": 12, "Linux.do": 12, "美卡论坛": 6, "Slickdeals": 8,
              "NodeSeek": 10, "V2EX": 8, "YouTube": 8, "Telegram": 6,
              "GitHub": 8, "GitHub热门": 8, "Discourse Meta": 4}
# 保多样性名额：这些源只要有合格条目，先留这么多，免得被 NodeSeek/GitHub 挤没
SOURCE_RESERVE = {"Reddit": 6, "X": 6, "Linux.do": 6, "Google官方": 3,
                  "Microsoft官方": 2, "Adobe官方": 2, "Canva官方": 2,
                  "美卡论坛": 3, "Slickdeals": 3}
TARGET_MIN = 45   # 强相关不够时中档补位到这个数
TARGET_MAX = 60
# Wang 自己在朋友圈输入框填的抓取关键词：每轮从聊天站读，作用到 X 搜索+筛选优先
USER_KW = []
USER_KW_RE = None
def load_user_keywords():
    global USER_KW, USER_KW_RE
    kws = ["AI线报", "情报", "免费薅", "AI变现", "免费额度"]
    try:
        doc = json.loads(fetch("https://chat.sxwhb.ggff.net/yangmao.php?keywords=1", timeout=15))
        got = [w for w in re.split(r"[\s,，、;；]+", str(doc.get("keywords", ""))) if w]
        if got:
            kws = got
    except Exception as e:
        print(f"[keywords] fail, use default: {e}")
    USER_KW = kws[:20]
    USER_KW_RE = re.compile("|".join(re.escape(w) for w in USER_KW), re.I) if USER_KW else None
    print(f"[keywords] {USER_KW}")
    return USER_KW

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
    # 页面只留近3天：X/Reddit旧帖进items也看不见，只收近3天
    if source in ("X", "Reddit", "Linux.do") and ts < NOW - 3*86400:
        return None
    if source in ("X", "Reddit", "Linux.do") and not title.startswith(f"【{source}】"):
        title = f"【{source}】" + title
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

def _intake(items, mode):
    """新源入选过滤。mode: official=免费+相关; forum=相关+可领信号; strong=强信号+相关。
    以前只认 STRONG，普通 Free 帖/送额度帖全被挡，新源一条进不来。"""
    out = []
    for i in items:
        blob = i["title"] + " " + i["summary"]
        if mode == "official":
            ok = (FREE.search(blob) or STRONG.search(blob)) and RELEVANT.search(blob)
        elif mode == "strong":
            ok = STRONG.search(blob) and RELEVANT.search(blob)
        else:
            ok = RELEVANT.search(blob) and (OFFER.search(blob) or AI_SKILL.search(blob))
        if ok:
            out.append(i)
    return out


def linuxdo_items():
    """Linux.do直连被Cloudflare拦机房IP。Feedly中转优先(实测200)，rss2json备，直连兜底。"""
    for attempt in range(3):
        try:
            u="https://api.rss2json.com/v1/api.json?rss_url="+urllib.parse.quote("https://linux.do/c/welfare/36.rss",safe="")
            doc=json.loads(fetch(u));out=[]
            for e in doc.get("items",[]):
                it=make(e.get("title",""),e.get("link",""),"Linux.do",parse_ts(e.get("pubDate","")),e.get("description",""))
                if it: out.append(it)
            print(f"[Linux.do:rss2json] {len(out)} raw")
            if out: return out
        except Exception as e:
            print(f"[Linux.do:rss2json] fail: {e}")
            import time;time.sleep(8)
    for attempt in range(1):
        try:
            stream=urllib.parse.quote("feed/https://linux.do/c/welfare/36.rss",safe="")
            doc=json.loads(fetch(f"https://feedly.com/v3/streams/contents?count=50&streamId={stream}"));out=[]
            for e in doc.get("items",[]):
                link=next((a["href"] for a in e.get("alternate",[]) if a.get("href")),"")
                it=make(e.get("title",""),link,"Linux.do",int(e.get("published",NOW*1000))//1000,(e.get("summary") or {}).get("content",""))
                if it: out.append(it)
            print(f"[Linux.do:feedly] {len(out)} raw")
            if out: return out
        except Exception as e:
            print(f"[Linux.do:feedly] fail: {e}")
            if attempt==0:
                import time;time.sleep(5)
    try:
        u="https://api.rss2json.com/v1/api.json?rss_url="+urllib.parse.quote("https://linux.do/c/welfare/36.rss",safe="")
        doc=json.loads(fetch(u));out=[]
        for e in doc.get("items",[]):
            it=make(e.get("title",""),e.get("link",""),"Linux.do",parse_ts(e.get("pubDate","")),e.get("description",""))
            if it: out.append(it)
        print(f"[Linux.do:rss2json] {len(out)} raw")
        if out: return out
    except Exception as e: print(f"[Linux.do:rss2json] fail: {e}")
    return rss("https://linux.do/c/welfare/36.rss","Linux.do",need_free=False)

def _reddit_ok(it):
    blob = it["title"] + " " + it.get("summary", "")
    return bool(RELEVANT.search(blob) or OFFER.search(blob) or AI_SKILL.search(blob))

def reddit_items():
    import time
    subs = ("LocalLLaMA", "selfhosted", "opensource", "VPS", "webhosting", "eFreebies")
    got, raw_ok = [], set()
    def collect(sub, items, relay):
        ok = [i for i in items if _reddit_ok(i)]
        print(f"[Reddit:{sub}:{relay}] raw={len(items)} ok={len(ok)}")
        if items:
            raw_ok.add(sub)
        got.extend(ok)
    # 第一路 OpenRSS
    for sub in subs:
        collect(sub, rss(f"https://openrss.org/feed/www.reddit.com/r/{sub}/new",
                         "Reddit", need_free=False), "openrss")
        time.sleep(1)
    # 第二路 rss2json：只补第一路没抓到的版块，匿名限流严，间隔+重试
    elig = lambda: sum(1 for i in got if not junk(i, allow_medium=True))
    if elig() < 12:
        for sub in subs:
            if sub in raw_ok:
                continue
            for attempt in range(2):
                try:
                    u = ("https://api.rss2json.com/v1/api.json?rss_url=" +
                         urllib.parse.quote(f"https://www.reddit.com/r/{sub}/new/.rss", safe=""))
                    doc = json.loads(fetch(u))
                    items = []
                    for e in doc.get("items", []):
                        it = make(e.get("title", ""), e.get("link", ""), "Reddit",
                                  parse_ts(e.get("pubDate", "")), e.get("description", ""))
                        if it:
                            items.append(it)
                    collect(sub, items, "rss2json")
                    break
                except Exception as e:
                    print(f"[Reddit:{sub}:rss2json] fail: {e}")
                    time.sleep(12)
            time.sleep(5)
            if elig() >= 12:
                break
    # 第三路 Google News site: 搜索：GH Actions 上最稳的兜底
    if elig() < 12:
        for sub in subs:
            q = urllib.parse.quote(f"site:reddit.com/r/{sub} when:3d")
            items = rss(f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en",
                        "Reddit", need_free=False)
            # GNews 摘要只有来源名、标题带 " - Reddit" 后缀，清洗后入选
            for i in items:
                i["title"] = re.sub(r"\s*-\s*Reddit\s*$", "", i["title"])
                if not i["title"].startswith("【Reddit】"):
                    i["title"] = "【Reddit】" + i["title"]
            collect(sub, items, "gnews")
            if elig() >= 12:
                break
    print(f"[Reddit] total ok={len(got)}")
    return got


def x_search_items():
    """X 关键词搜索（Google News site:x.com）：镜像缓存多停在上月、官方号很少发免费，
    只订账号今天只有 1 条旧帖（Wang 2027-01-01 实锤）。改关键词搜今日帖：
    用户词 + 免费额度类词，近 2 天，相关+可领才收，垃圾仍由 junk 剔。"""
    queries = []
    for w in USER_KW:
        queries.append(w)
    queries += ['"free credits" AI', '"free API" credits', '"free tokens" AI',
                '"free tier" API', 'Perplexity credits free', '"free GPU"',
                '"giveaway" Claude OR ChatGPT OR Gemini', '"免费额度" AI',
                '"白嫖" AI OR GPT OR Claude', '"free trial" AI tool']
    out, seen = [], set()
    for q in queries:
        qq = urllib.parse.quote(f"site:x.com {q} when:2d")
        items = rss(f"https://news.google.com/rss/search?q={qq}&hl=en-US&gl=US&ceid=US:en",
                    "X", need_free=False)
        kept = 0
        for i in items:
            i["title"] = re.sub(r"\s*-\s*X\s*$", "", i["title"])
            if not i["title"].startswith("【X】"):
                i["title"] = "【X】" + i["title"]
            blob = i["title"] + " " + i.get("summary", "")
            # 标题是账号名/回复列表的空帖不要
            if re.search(r"(@\w+\)\s*-?\s*X?$|Replies by|Reposts by|on X$)", i["title"]):
                continue
            # 放宽但不灌水：须强可领信号（免费额度/送/giveaway/试用等）+相关主题；
            # 用户词命中也须带可领信号，纯话题帖不进
            if not (RELEVANT.search(blob) and (STRONG.search(blob) or FREE.search(blob)
                    or re.search(r"(free\s+\d|\d+\s*(free\s+)?(credits?|tokens)|额度|送\s*\d|giveaway|抽奖)", blob, re.I))):
                continue
            if i["title"].startswith("【X】@"):
                continue
            tkey = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", i["title"].lower())[:60]
            if i["id"] in seen or tkey in seen:
                continue
            seen.add(i["id"]); seen.add(tkey); out.append(i); kept += 1
        print(f"[X:search:{q}] kept={kept}")
    print(f"[X:search] total={len(out)}")
    return out

def x_status_url(url):
    m = re.search(r"(?:x|twitter)\.com/([A-Za-z0-9_]{1,15})/status/(\d+)", url or "")
    return (f"https://x.com/{m.group(1)}/status/{m.group(2)}", m.group(2)) if m else ("", "")

def x_snowflake_ts(status_id):
    try:
        return int(((int(status_id) >> 22) + 1288834974657) // 1000)
    except Exception:
        return 0

def resolve_gnews_x(url):
    """Google News 跳转链解回 x.com 原帖。解不出返回空（不拿未核验链接充数）。
    实测本机 IP 解码口会 429/captcha，GH 上通则用、拦则该条丢弃，
    绝不用 Wang 的 X 账号登录抓取（封号风险），也不直抓 x.com 搜索/API
    （无登录只有空壳、API 401/403，2027-01-01 实测）。"""
    direct, _ = x_status_url(url)
    if direct:
        return direct
    if "news.google.com/rss/articles/" not in (url or ""):
        return ""
    try:
        page_url = url + ("&" if "?" in url else "?") + "hl=en-US&gl=US&ceid=US:en"
        req = urllib.request.Request(page_url, headers=H)
        with urllib.request.urlopen(req, timeout=10) as r:
            page = r.read(600000).decode("utf-8", "ignore")
        sg = re.search(r'data-n-a-sg="([^"]+)"', page)
        ts = re.search(r'data-n-a-ts="([^"]+)"', page)
        aid = re.search(r'data-n-a-id="([^"]+)"', page)
        if not (sg and ts and aid):
            return ""
        inner = ["garturlreq",
                 [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
                   None, None, None, None, None, 0, 1],
                  "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                 aid.group(1), int(ts.group(1)), sg.group(1)]
        payload = [[["Fbv4je", json.dumps(inner), None, "generic"]]]
        data = urllib.parse.urlencode({"f.req": json.dumps(payload)}).encode()
        req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute?rpcids=Fbv4je",
            data=data, headers={**H, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8",
                                "Referer": page_url})
        with urllib.request.urlopen(req, timeout=10) as r:
            resp = r.read().decode("utf-8", "ignore")
        m = re.search(r"https?://(?:x|twitter)\.com/[A-Za-z0-9_]+/status/\d+", resp)
        return x_status_url(m.group(0))[0] if m else ""
    except Exception as e:
        print(f"[X:resolve] fail: {e}")
        return ""

def resolve_gnews_x_many(items):
    """批量解 Google News 跳转链：签名并行取、batchexecute 一次 POST 全解。
    逐条 POST 实测很快 429/captcha；批量一发是新快准的关键。返回 {id(it): status_url}。"""
    import concurrent.futures
    def sig(it):
        try:
            page_url = it["url"] + ("&" if "?" in it["url"] else "?") + "hl=en-US&gl=US&ceid=US:en"
            req = urllib.request.Request(page_url, headers=H)
            with urllib.request.urlopen(req, timeout=10) as r:
                page = r.read(900000).decode("utf-8", "ignore")
            sg = re.search(r'data-n-a-sg="([^"]+)"', page)
            ts = re.search(r'data-n-a-ts="([^"]+)"', page)
            aid = re.search(r'data-n-a-id="([^"]+)"', page)
            if sg and ts and aid:
                return it, aid.group(1), int(ts.group(1)), sg.group(1)
        except Exception as e:
            print(f"[X:resolve] sig fail: {e}")
        return it, "", 0, ""
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        sigs = [x for x in ex.map(sig, items) if x[1]]
    if not sigs:
        return {}
    payload = []
    for it, aid, ts, sg in sigs:
        inner = ["garturlreq",
                 [["X", "X", ["X", "X"], None, None, 1, 1, "US:en", None, 1,
                   None, None, None, None, None, 0, 1],
                  "X", "X", 1, [1, 1, 1], 1, 1, None, 0, 0, None, 0],
                 aid, ts, sg]
        payload.append(["Fbv4je", json.dumps(inner), None, "generic"])
    try:
        data = urllib.parse.urlencode({"f.req": json.dumps([payload])}).encode()
        req = urllib.request.Request(
            "https://news.google.com/_/DotsSplashUi/data/batchexecute?rpcids=Fbv4je",
            data=data, headers={**H, "Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"})
        with urllib.request.urlopen(req, timeout=15) as r:
            resp = r.read().decode("utf-8", "ignore")
    except Exception as e:
        print(f"[X:resolve] batch fail: {e}")
        return {}
    urls = [x_status_url(u)[0] for u in
            re.findall(r"https?://(?:x|twitter)\.com/[A-Za-z0-9_]+/status/\d+", resp)]
    urls = [u for u in urls if u]
    print(f"[X:resolve] batch {len(urls)}/{len(sigs)} resolved")
    if len(urls) != len(sigs):
        # 数量对不上不乱配对，准确优先：整批作废靠镜像直达帖
        return {}
    return {id(it): u for (it, *_), u in zip(sigs, urls)}

def oembed_verify(status_url):
    """X 公开 oEmbed 核验原帖存活（免登录、免钥匙，不碰 Wang 账号）。
    返回 (state, canonical_url, author): alive=200 / dead=404/401/403 / unknown=限流网络。"""
    u = ("https://publish.twitter.com/oembed?omit_script=1&dnt=1&url="
         + urllib.parse.quote(status_url, safe=""))
    try:
        req = urllib.request.Request(u, headers=H)
        with urllib.request.urlopen(req, timeout=10) as r:
            doc = json.loads(r.read())
        canon, _ = x_status_url(doc.get("url", ""))
        return "alive", canon or status_url, doc.get("author_name", "")
    except urllib.error.HTTPError as e:
        return ("dead" if e.code in (400, 401, 403, 404, 410) else "unknown"), "", ""
    except Exception:
        return "unknown", "", ""

def verify_x_items(items, limit=20):
    """X 条目入选前核验：Google 搜索索引会留已删号/删帖（Wang 2027-01-01 实锤），
    必须解回原帖 + oEmbed 存活才进精选；镜像直达帖同样验，404 剔除。
    核验结果缓存进条目（x_verified_at），12 小时内不重复验，保速度。
    oEmbed 限流/网络 unknown 时：镜像直达帖保留（刚从镜像抓到），
    Google 未解开的丢弃（准确优先，不留打不开的链接）。"""
    import concurrent.futures
    xs = [i for i in items if i.get("source") == "X"]
    others = [i for i in items if i.get("source") != "X"]
    # 直达原帖（镜像）优先核验，Google 索引条目排后：解码口易限流，
    # 不能让一堆未解开的索引条目挤掉已直达的真帖
    xs.sort(key=lambda x: (bool(x_status_url(x.get("url", ""))[0]),
                            score(x), x.get("ts", 0)), reverse=True)
    todo, kept = [], []
    for it in xs:
        direct, sid = x_status_url(it.get("url", ""))
        if direct and NOW - int(it.get("x_verified_at", 0) or 0) < 12 * 3600:
            kept.append(it)
        elif len(todo) < limit:
            todo.append(it)
        # 超出核验上限的 X 不进精选：没验过的不上朋友圈
    def accept(it, state, canon, author):
        direct, sid = x_status_url(it.get("url", ""))
        if state == "alive":
            it["url"] = canon
            it["x_verified_at"] = NOW
            if author:
                it["x_author"] = author
            # 原帖时间以雪花 ID 为准，纠正索引/镜像的时间偏差
            sts = x_snowflake_ts(x_status_url(canon)[1])
            if sts:
                it["ts"] = sts
            kept.append(it)
            return True
        if state == "unknown" and direct:
            kept.append(it)
            return True
        print(f"[X:verify] drop {state}: {it['title'][:50]}")
        return False
    direct_todo = [i for i in todo if x_status_url(i.get("url", ""))[0]]
    gnews_todo = [i for i in todo if not x_status_url(i.get("url", ""))[0]]
    if direct_todo:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            results = ex.map(lambda it: (it,) + oembed_verify(x_status_url(it["url"])[0]),
                             direct_todo)
            for it, state, canon, author in results:
                accept(it, state, canon or x_status_url(it["url"])[0], author)
    # Google 条目批量解码（一次 POST）+ oEmbed 并行核验，解不开/已删全丢
    gnews_todo = gnews_todo[:12]
    resolved = resolve_gnews_x_many(gnews_todo) if gnews_todo else {}
    checks = []
    for it in gnews_todo:
        status_url = resolved.get(id(it), "")
        if status_url:
            checks.append((it, status_url))
        else:
            print(f"[X:verify] drop unresolved: {it['title'][:50]}")
    if checks:
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
            results = ex.map(lambda c: (c[0], c[1]) + oembed_verify(c[1]), checks)
            for it, status_url, state, canon, author in results:
                accept(it, state, canon or status_url, author)
    # 新快准：X 只留 48 小时内原帖
    kept = [i for i in kept if i.get("ts", 0) >= NOW - 2 * 86400]
    print(f"[X:verify] kept={len(kept)} of {len(xs)}")
    return others + kept

def x_mirror_search_items():
    """镜像关键词搜索补充（直达原帖链接+雪花时间，比 Google 索引新且准）。
    xcopy 搜索实测会 503 限流：只搜少量高价值词、失败静默跳过，
    账号 RSS + Google 发现 + oEmbed 核验仍是主路。"""
    since = datetime.datetime.fromtimestamp(NOW - 2 * 86400, TZ8).strftime("%Y-%m-%d")
    queries = [f'"{w}" since:{since}' for w in USER_KW[:3]]
    queries += [f'"free credits" AI since:{since}', f'"免费额度" AI since:{since}',
                f'"giveaway" Claude OR ChatGPT since:{since}']
    out, seen = [], set()
    for q in queries:
        try:
            page = fetch("https://xcopy.uk/search?f=tweets&q=" + urllib.parse.quote(q),
                         timeout=10).decode("utf-8", "ignore")
        except Exception as e:
            print(f"[X:mirror-search:{q}] fail: {e}")
            continue
        kept = 0
        for chunk in page.split('class="timeline-item')[1:]:
            m = re.search(r'href="/([A-Za-z0-9_]+)/status/(\d+)', chunk)
            if not m or m.group(2) in seen:
                continue
            cm = re.search(r'class="tweet-content[^"]*"[^>]*>(.*?)</div>', chunk, re.S)
            text = clean(cm.group(1) if cm else "", 160)
            if not text or text.startswith("R to @"):
                continue
            blob = text
            if not (RELEVANT.search(blob) and (STRONG.search(blob) or FREE.search(blob)
                    or OFFER.search(blob) or AI_SKILL.search(blob))):
                continue
            ts = x_snowflake_ts(m.group(2)) or NOW
            it = make(text, f"https://x.com/{m.group(1)}/status/{m.group(2)}", "X", ts, text)
            if it:
                seen.add(m.group(2)); out.append(it); kept += 1
        print(f"[X:mirror-search:{q}] kept={kept}")
    return out

def extra_items():
    load_user_keywords()
    out = []
    # 大厂官方源：博客很少写免费二字，入选改免费信号+相关主题，失败静默
    # Adobe/Canva 博客 RSS 已 404/403（2027-01-01 实测），换能通的官方源
    for url, src in (("https://www.blog.google/rss/", "Google官方"),
                     ("https://workspaceupdates.googleblog.com/feeds/posts/default?alt=rss", "Google官方"),
                     ("https://deepmind.google/blog/rss.xml", "Google官方"),
                     ("https://blogs.microsoft.com/feed/", "Microsoft官方"),
                     ("https://openai.com/news/rss.xml", "OpenAI官方"),
                     ("https://blog.cloudflare.com/rss/", "Cloudflare官方"),
                     ("https://github.blog/feed/", "GitHub官方"),
                     ("https://developer.nvidia.com/blog/feed/", "NVIDIA官方")):
        out += _intake(rss(url, src, need_free=False), "official")
    # 大型知名论坛：Linux.do 抓福利羊毛版（latest 是杂谈洪流，羊毛帖被冲没）
    out += _intake(linuxdo_items(), "forum")
    out += _intake(rss("https://www.uscardforum.com/latest.rss", "美卡论坛", need_free=False), "forum")
    out += _intake(rss("https://meta.discourse.org/latest.rss", "Discourse Meta", need_free=False), "strong")
    out += _intake(rss("https://slickdeals.net/newsearch.php?searchin=first&forumchoice%5B%5D=4&rss=1", "Slickdeals", need_free=False), "forum")
    out += _intake(rss("https://lowendtalk.com/discussions/feed.rss", "LowEndTalk", need_free=False), "forum")
    out += _intake(rss("https://lowendbox.com/feed/", "LowEndBox", need_free=False), "forum")
    out += _intake(rss("https://www.v2ex.com/feed/free.xml", "V2EX", need_free=False), "forum")
    out += _intake(rss("https://www.v2ex.com/feed/promotions.xml", "V2EX", need_free=False), "forum")
    # Reddit（Wang 指定）：官方 RSS 已停服、直连 403；OpenRSS 在 GH Actions 上
    # 503/429 全灭致线上 0 条（2027-01-01 实测）。三路中转兜底：
    # OpenRSS → rss2json（限流重试）→ Google News site: 搜索（GH 上最稳）。
    # Feedly 缓存停在数月前不用。入选放宽：版块本身即主题，标题沾相关或
    # 可领信号即可，垃圾仍由 junk() 剔（Reddit 中档门槛同步放宽）。
    out += reddit_items()
    out += x_search_items()
    out += x_mirror_search_items()
    # X（Wang 指定）：公开镜像订官方/线报账号（直达原帖、时间准），
    # 并行抓保速度；不用 Wang 账号登录、不直抓 x.com（封号/拦截风险）。
    # 账号名 2027-01-01 实测修正：Perplexity_AI（非 PerplexityAI），
    # 删停更/空号 GitHubCopilot/cursor_ai/windsurf_ai/freebies/deals。
    def x_account_items(acc):
        root = None
        for host in ("xcopy.uk", "nitter.cz"):
            try:
                root = ET.fromstring(fetch(f"https://{host}/{acc}/rss", timeout=8))
                break
            except Exception:
                continue
        if root is None:
            print(f"[X:{acc}] all mirrors fail")
            return []
        got = []
        entries = sorted(root.iter("item"),
                         key=lambda e: parse_ts(e.findtext("pubDate") or ""), reverse=True)
        for e in entries:
            if len(got) >= 5:
                break
            title = clean(re.sub(r"https?://\S+", " ", e.findtext("title") or ""), 120)
            desc = clean(re.sub(r"https?://\S+", " ", e.findtext("description") or ""))
            guid = (e.findtext("guid") or "").strip()
            if not title or not guid.isdigit() or title.startswith(("Pinned:", "R to @")):
                continue
            # 原帖时间以雪花 ID 为准，不信镜像 pubDate
            ts = x_snowflake_ts(guid) or parse_ts(e.findtext("pubDate") or "")
            blob = title + " " + desc
            if not ((OFFER.search(blob) or AI_SKILL.search(blob)) and RELEVANT.search(blob)):
                continue
            it = make(title, f"https://x.com/{acc}/status/{guid}", "X", ts, desc)
            if it:
                got.append(it)
        print(f"[X:{acc}] {len(got)} raw")
        return got
    import concurrent.futures
    accounts = ("Google", "Microsoft", "Adobe", "canva", "OpenAI", "AnthropicAI",
                "Cloudflare", "github", "nvidia", "huggingface",
                "VonBeau", "Hunt4Freebies", "dotey", "op7418", "Khazix0918",
                "Perplexity_AI", "replit", "vercel", "supabase", "railway",
                "render", "flyio", "ollama", "lmstudio", "ProductHunt")
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as ex:
        for got in ex.map(x_account_items, accounts):
            out += got
    return out

def junk(it, allow_medium=False):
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
    # 相关性门槛：先强相关；补位轮次 allow_medium 时中档相关也可进
    if not strong_relevant(blob, it.get("source", "")):
        # Reddit 版块本身即主题（LocalLLaMA/selfhosted 等），标题沾相关词即中档，
        # 否则 GNews 中转只有标题、凑不齐"相关+可领"双信号，线上永远 0 条
        reddit_med = (it.get("source") == "Reddit" and RELEVANT.search(blob))
        x_med = (it.get("source") == "X" and (RELEVANT.search(blob) or OFFER.search(blob)))
        kw_med = bool(USER_KW_RE and USER_KW_RE.search(blob) and (RELEVANT.search(blob) or OFFER.search(blob)))
        if not (allow_medium and (medium_relevant(blob, it.get("source", "")) or reddit_med or x_med or kw_med)):
            return True
    # 提问/求助帖剔（哪怕标题带免费优惠，如“免费1个月怎么支付求支招”）；
    # 明确是活动公告（注册送/领取入口）的不算提问
    if QUESTION.search(it["title"].strip()) and not re.search(r"(注册送|领取入口|活动入口|免费领取|限时免费领)", blob):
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
    if USER_KW_RE and USER_KW_RE.search(blob):
        s += 20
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

def needs_zh(text):
    """外文待翻：剥链接/图片后字母够多且基本没中文（同 update-yangmao 口径）。"""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text or "")
    t = re.sub(r"https?://\S+", " ", t)
    letters = [c for c in t if c.isalpha()]
    if len(letters) < 8:
        return False
    cjk = sum(1 for c in letters if 0x4E00 <= ord(c) <= 0x9FFF)
    return cjk / len(letters) < 0.1

def translate_zh(text):
    """免费翻译：Google dict-chrome-ex → gtx → MyMemory；全失败返回空，页面回退原文。"""
    q = urllib.parse.quote(text[:450])
    for url in (
        f"https://translate.googleapis.com/translate_a/t?client=dict-chrome-ex&sl=auto&tl=zh-CN&q={q}",
        f"https://translate.googleapis.com/translate_a/single?client=gtx&sl=auto&tl=zh-CN&dt=t&q={q}",
    ):
        try:
            data = json.loads(fetch(url, timeout=15))
            out = ""
            if isinstance(data, list) and data:
                if isinstance(data[0], str):
                    out = data[0].strip()
                elif isinstance(data[0], list):
                    out = "".join(seg[0] for seg in data[0]
                                  if isinstance(seg, list) and seg and isinstance(seg[0], str)).strip()
            if out:
                return out
        except Exception:
            continue
    try:
        data = json.loads(fetch(
            f"https://api.mymemory.translated.net/get?q={q}&langpair=en|zh-CN&de=yangmao@bin999tool.github.io",
            timeout=15))
        if str(data.get("responseStatus")) == "200":
            out = (data.get("responseData") or {}).get("translatedText", "").strip()
            if out and "MYMEMORY WARNING" not in out.upper():
                return out
    except Exception:
        pass
    return ""

def add_translations(items, limit=40):
    """给精选层补进来的外文条目（Linux.do/X/Reddit 等）补中文标题/摘要。

    原抓取脚本的翻译在 refine 之前跑，refine 新补的源没经过翻译，页面就挂英文
    （2027-01-01 Wang 实锤）。只补 title_zh/summary_zh，原文 title/summary/url 不动，
    页面中文优先、原文小字、原帖链接照旧。已有译文不重复翻。"""
    done = 0
    for it in items:
        if done >= limit:
            break
        title = it.get("title", "")
        prefix = ""
        m = re.match(r"^(【[^】]+】)\s*", title)
        if m:
            prefix, title = m.group(1), title[m.end():]
        summary = it.get("summary", "")
        did = False
        if needs_zh(title) and not it.get("title_zh"):
            zh = translate_zh(title)
            if zh and zh != title:
                it["title_zh"] = clean(prefix + zh, 120)
                did = True
        if needs_zh(summary) and not it.get("summary_zh"):
            zh = translate_zh(summary)
            if zh and zh != summary:
                it["summary_zh"] = clean(zh, 200)
                did = True
        if did:
            done += 1
    if done:
        print(f"translated {done} items in refine")
    return done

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
        # 同帖直达原帖链接优先于 Google 跳转链，免得核验时被解码限流误杀
        if prev is not None and prev.get("source") == "X" and it.get("source") == "X":
            prev_direct = bool(x_status_url(prev.get("url", ""))[0])
            it_direct = bool(x_status_url(it.get("url", ""))[0])
            if prev_direct and not it_direct:
                continue
            if it_direct and not prev_direct:
                for k in ("title_zh", "summary_zh", "zh_fail_at"):
                    if not it.get(k) and prev.get(k):
                        it[k] = prev[k]
                pool[key] = it
                continue
        if prev is None or score(it) > score(prev):
            if prev:
                for k in ("title_zh", "summary_zh", "zh_fail_at",
                          "x_verified_at", "x_author"):
                    if not it.get(k) and prev.get(k):
                        it[k] = prev[k]
                # 已核验的原帖直达链接优先于 Google 跳转链
                if prev.get("x_verified_at") and x_status_url(prev.get("url", ""))[0] \
                        and not x_status_url(it.get("url", ""))[0]:
                    it["url"] = prev["url"]
            pool[key] = it
    deduped = [it for it in pool.values() if not (it.get("source") in ("X","Reddit","Linux.do") and it.get("ts",0) < NOW-3*86400)]
    for it in deduped:
        if it.get("source") in ("X","Reddit","Linux.do") and not it["title"].startswith(f"【{it['source']}】"):
            it["title"]=f"【{it['source']}】"+it["title"]
    deduped = verify_x_items(deduped)
    strong_items = [it for it in deduped if not junk(it)]
    medium_items = [it for it in deduped if junk(it) and not junk(it, allow_medium=True)]
    items = strong_items + medium_items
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
    strong_items.sort(key=lambda x: (score(x), x["ts"]), reverse=True)
    medium_items.sort(key=lambda x: (score(x), x["ts"]), reverse=True)
    counts, final, chosen = {}, [], set()
    def take(it):
        if id(it) in chosen or len(final) >= TARGET_MAX:
            return False
        if counts.get(it["source"], 0) >= SOURCE_CAP.get(it["source"], 10):
            return False
        chosen.add(id(it))
        counts[it["source"]] = counts.get(it["source"], 0) + 1
        final.append(it)
        return True
    # 第一遍保名额：Reddit/X/大论坛/官方先留位，免得被旧源挤没看不到
    for src, quota in SOURCE_RESERVE.items():
        n = 0
        for it in strong_items + medium_items:
            if n >= quota:
                break
            if it["source"] == src and take(it):
                n += 1
    # 第二遍今日新帖优先入选：顶部计数与时间线同口径，今天合格条目先占位，
    # 不让昨天的置顶/高分帖把今天的挤出精选（2027-01-01 Wang 实锤对不上）
    today0 = datetime.datetime.now(TZ8).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    for it in strong_items + medium_items:
        if it.get("ts", 0) >= today0:
            take(it)
    # 第三遍强相关按价值分填
    for it in strong_items:
        take(it)
    # 第三遍强相关不够 TARGET_MIN 时中档补位（保 40-60 条质量，不凑垃圾）
    if len(final) < TARGET_MIN:
        for it in medium_items:
            if len(final) >= TARGET_MIN:
                break
            take(it)
    # 第四遍仍不足 40：相关主题即可补位（游戏/影视/热搜/买卖等硬垃圾仍由 junk 剔）
    if len(final) < 40:
        weak_items = [it for it in deduped if id(it) not in chosen
                      and RELEVANT.search(it["title"] + " " + it.get("summary", ""))
                      and not GAME.search(it["title"] + it.get("summary", ""))
                      and not JUNK.search(it["title"] + it.get("summary", ""))
                      and it.get("type") != "热搜"]
        weak_items.sort(key=lambda x: (score(x), x["ts"]), reverse=True)
        for it in weak_items:
            if len(final) >= 40:
                break
            take(it)
    # 时间线与计数同口径：先按原帖日期（今天→昨天→更早），同日三家置顶，
    # 其余按价值分。顶部“今日新帖N条”即列表最前面连续N条。
    def day_bucket(x):
        return datetime.datetime.fromtimestamp(x.get("ts", 0), TZ8).date().toordinal()
    final.sort(key=lambda x: (day_bucket(x), x["source"] in ("X", "Reddit", "Linux.do"), score(x), x["ts"]), reverse=True)
    add_translations(final)
    print(f"tiers: strong={len(strong_items)} medium={len(medium_items)} final={len(final)}")
    if len(final) < 3:
        print("too few after refine; keep old")
        return 1
    fp_src = "|".join(f"{i['id']}:{i['title']}:{i.get('url','')}:{i.get('title_zh','')}:{i.get('summary_zh','')}:{i.get('category','')}:{i['ts']}" for i in final)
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
