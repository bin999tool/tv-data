import json, re, sys, urllib.request, datetime

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36", "Accept-Language": "zh-CN,zh;q=0.9"}

def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", "ignore")

def titles_from(html, limit):
    # Douban list items carry data-title attributes / title links
    out = []
    for m in re.finditer(r'data-title="([^"]+)"', html):
        t = m.group(1).strip()
        if t and t not in out:
            out.append(t)
    if len(out) < limit:
        for m in re.finditer(r'class="title"[^>]*>([^<]+)<', html):
            t = m.group(1).strip()
            if t and t not in out:
                out.append(t)
    return out[:limit]

def main():
    tv_html = fetch("https://movie.douban.com/tv/")
    tv = titles_from(tv_html, 20)
    chart_html = fetch("https://movie.douban.com/chart")
    movie = titles_from(chart_html, 12)
    if len(tv) < 10 or len(movie) < 5:
        print(f"short lists tv={len(tv)} movie={len(movie)}; keeping old hot.json")
        return 1
    try:
        old = json.load(open("hot.json"))
        ver = int(old.get("version", 0)) + 1
    except Exception:
        ver = 1
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")
    hot = {"version": ver, "updatedAt": now, "source": "豆瓣最近热门剧集/新片榜（脚本更新）", "tv": tv[:15], "movie": movie[:8]}
    json.dump(hot, open("hot.json", "w"), ensure_ascii=False, indent=2)
    print(f"hot.json v{ver}: tv={len(hot['tv'])} movie={len(hot['movie'])}")
    return 0

sys.exit(main())
