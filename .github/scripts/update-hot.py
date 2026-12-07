import json, sys, urllib.request, datetime

H = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 16_0 like Mac OS X) AppleWebKit/605.1.15", "Referer": "https://m.douban.com/"}
BASE = "https://m.douban.com/rexxar/api/v2/subject_collection/{}/items?start=0&count={}"

def coll(name, count):
    req = urllib.request.Request(BASE.format(name, count), headers=H)
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return [i["title"].replace("​", "").strip() for i in d.get("subject_collection_items", []) if i.get("title")]

def main():
    tv = coll("tv_hot", 25)
    # exclude short dramas: drop titles also present in short-drama collections if reachable
    shorts = set()
    for name in ("tv_short_drama", "short_drama", "tv_micro"):
        try:
            shorts.update(coll(name, 30))
        except Exception:
            pass
    tv = [t for t in tv if t not in shorts][:15]
    movie = coll("movie_hot", 12)[:8]
    if len(tv) < 10 or len(movie) < 5:
        print(f"short lists tv={len(tv)} movie={len(movie)}; keeping old hot.json")
        return 1
    try:
        ver = int(json.load(open("hot.json")).get("version", 0)) + 1
    except Exception:
        ver = 1
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(timespec="seconds")
    hot = {"version": ver, "updatedAt": now, "source": "豆瓣热门剧集/热门电影（脚本更新）", "tv": tv, "movie": movie}
    json.dump(hot, open("hot.json", "w"), ensure_ascii=False, indent=2)
    print(f"hot.json v{ver}: tv={len(tv)} movie={len(movie)}")
    return 0

sys.exit(main())
