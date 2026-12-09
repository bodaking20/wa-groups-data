#!/usr/bin/env python3
# Expand Blogger/WordPress sitemaps into listing pages, then harvest invite codes.
import json, re, sys, time, urllib.request, urllib.error
sys.path.insert(0, ".")
from crawl import fetch, extract_codes, load_json, save_json, log, now

SITEMAPS = [
    "https://www.groupswhatsapplinks.com/sitemap.xml",
    "https://www.whatsapsgrouplinks.com/sitemap.xml",
    "https://whtgrouplinks.com/sitemap.xml",
    "https://www.groupsmarkets.com/sitemap.xml",
    "https://www.groupslinks.com/sitemap.xml",
]
LIMIT = int(sys.argv[1]) if len(sys.argv) > 1 else 30
STATE = "tools/data/state.json"
state = load_json(STATE, {"groups": {}, "sources": {}})
groups = state["groups"]
pages = []
for sm in SITEMAPS:
    st, body = fetch(sm, timeout=25, tries=1)
    if not body:
        log("sitemap fail %s (%s)" % (sm, st)); continue
    locs = re.findall(r"<loc>([^<]+)</loc>", body)
    keep = [u for u in locs if "whatsapp" in u.lower() or "group" in u.lower() or "chat" in u.lower()]
    log("sitemap %s -> %d urls, %d candidates" % (sm, len(locs), len(keep)))
    pages.extend(keep[:40])
    time.sleep(1.2)
seen = set(); total_new = 0
for u in pages[:LIMIT]:
    if u in seen: continue
    seen.add(u)
    st, body = fetch(u, timeout=25, tries=1)
    if not body:
        continue
    codes = extract_codes(body)
    new = 0
    for c in codes:
        if c not in groups:
            groups[c] = {"code": c, "status": "new", "first_seen": now(), "last_checked": 0,
                         "fails": 0, "name": None, "cat": None, "source": u}
            new += 1
    total_new += new
    log("%-70s %3d links (%d new)" % (u[:70], len(codes), new))
    time.sleep(1.3)
save_json(STATE, state)
log("TOTAL new codes: %d | corpus: %d" % (total_new, len(groups)))
