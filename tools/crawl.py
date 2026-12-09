#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WhatsApp Groups Directory - crawler & link verifier.

Discovery: public directory pages that list chat.whatsapp.com invite links.
Verification: GET https://chat.whatsapp.com/<code> anonymously.
  - a live invite returns <meta property="og:title" content="<group name>">
  - a revoked / invalid invite returns an empty og:title
No joining, no login, no member scraping.

Rate limiting is part of the design: 1 request/second minimum, exponential
backoff on HTTP 429, hard per-run budget, and a persisted queue so the whole
corpus is re-checked across several runs/days instead of in one burst.
"""
import argparse
import html as htmlmod
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

INVITE_RE = re.compile(r"chat\.whatsapp\.com/(?:invite/)?([A-Za-z0-9]{14,30})")
OG_TITLE_RE = re.compile(r'<meta\s+property="og:title"\s+content="([^"]*)"', re.I)
LINK_TYPE_RE = re.compile(r'<meta\s+property="invite_link_type"\s+content="([^"]*)"', re.I)

CATEGORIES = ["clothes", "wholesale", "jobs", "education", "sports", "other"]

CATEGORY_LABELS = {
    "clothes": "ملابس وأزياء",
    "wholesale": "جملة وبراندات",
    "jobs": "وظائف وشغل",
    "education": "تعليم وكورسات",
    "sports": "رياضة",
    "other": "أقسام تانية",
}

# keyword -> category. First match wins by weight; longer phrases score higher.
KEYWORDS = {
    "clothes": [
        "ملابس", "ملابس حريمي", "ملابس رجالي", "ملابس اطفال", "فساتين", "فستان", "شنط", "حقيبة",
        "احذية", "جزمة", "كوتشي", "أزياء", "ازياء", "موضة", "موديل", "عبايات", "عباية", "بوتيك",
        "تيشيرت", "بنطلون", "جينز", "كارديجان", "بلوزة", "قميص", "سوت", "بيجامة", "لانجيري",
        "fashion", "clothes", "clothing", "dress", "bags", "shoes", "outfit", "boutique", "style",
        "ملابس محجبات", "محجبات", "كاجوال", "لبس",
    ],
    "wholesale": [
        "جملة", "بالجملة", "جمله", "براند", "براندات", "توريد", "موردين", "مورد", "تجار",
        "تاجر", "مصنع", "مصانع", "ستوك", "wholesale", "supplier", "suppliers", "brand", "bulk",
        "بيع بالجملة", "كتالوج", "كتالوجات", "اسعار الجملة", "شغل جملة",
    ],
    "jobs": [
        "وظائف", "وظيفة", "شغل", "توظيف", "فرص عمل", "فرصة عمل", "مطلوب", "تعيين", "تقديم",
        "jobs", "job", "hiring", "vacancy", "recruitment", "careers", "شغل من البيت", "remote",
        "كول سنتر", "خدمة عملاء", "سيلز", "مبيعات",
    ],
    "education": [
        "تعليم", "كورس", "كورسات", "دروس", "درس", "تعلم", "مذاكرة", "شرح", "جامعة", "ثانوية",
        "ابتدائي", "اعدادي", "انجليزي", "لغات", "course", "courses", "learn", "learning", "study",
        "education", "school", "university", "تأسيس", "منهج", "امتحانات",
    ],
    "sports": [
        "رياضة", "كورة", "كوره", "كورة قدم", "مباريات", "مباراة", "جيم", "نادي", "تمارين",
        "فتنس", "كمال اجسام", "كمال أجسام", "sport", "sports", "football", "gym", "fitness",
        "workout", "تمرين", "سباحة", "بوكس",
    ],
}

# Groups that look like scams / money bait are dropped before they ever show up.
SUSPICIOUS = [
    "ربح سريع", "ربح مضمون", "ربح اكيد", "ربح مؤكد", "استثمار", "تداول", "فوركس", "forex",
    "بيتكوين", "bitcoin", "عملات رقمية", "crypto", "ارباح", "أرباح", "كسب فلوس", "كسب سريع",
    "توصيات", "بينانس", "binance", "تسويق شبكي", "دولارات", "فلوس ببلاش", "هدية مجانية",
    "جائزة", "جوائز", "قمار", "مراهنات", "betting", "casino", "بونص", "bonus", "اعلان ممول",
    "اعلانات ممولة", "زيادة متابعين", "متابعين", "لايكات", "هاك", "hack", "اختراق",
    "شحن مجاني", "كوبونات خصم", "برامج مدفوعة مجانا", "تفعيل مجاني",
]
SHORTENERS = ["bit.ly", "tinyurl", "cutt.ly", "t.ly", "goo.gl", "is.gd", "shorturl", "rb.gy", "linktr.ee"]

DEFAULT_SOURCES = [
    "https://www.groupswhatsapplinks.com/2023/02/all-arab-world-chat-whatsapp-group.html",
    "https://www.groupswhatsapplinks.com/sitemap.xml",
    "https://www.chat-whatsapp-linke.com/",
    "https://whtgrouplinks.com/",
    "https://www.whatsapsgrouplinks.com/",
    "https://www.groupsmarkets.com/",
    "https://www.groupslinks.com/",
    "https://addwats.com/",
    "https://chat-whatsapp.hlhol.com/",
    "https://cheetahgroups.com/arabic-whatsapp-groups/",
    "https://groupwhat.com/",
    "https://groupsorlinks.com/",
    "https://whatzgrouplink.com/latest-whatsapp-group-links/",
    "https://wasapu.com/",
    "https://groupchatlink.com/",
    "https://activewalinks.com/",
    "https://whatsgrouplinks.github.io/index.html",
    "https://groupizo.com/",
]


def now():
    return int(time.time())


def fetch(url, timeout=30, tries=3):
    """GET with backoff on 429/5xx. Returns (status, body) or (None, None)."""
    delay = 0
    for attempt in range(tries):
        if delay:
            time.sleep(delay)
        req = urllib.request.Request(url, headers={
            "User-Agent": UA,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ar,en-US;q=0.8,en;q=0.7",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read()
                return r.status, raw.decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            if e.code == 429:
                delay = 60 * (attempt + 1) + random.randint(0, 20)
                log("  429 rate limited, backing off %ss" % delay)
                continue
            if 500 <= e.code < 600:
                delay = 10 * (attempt + 1)
                continue
            return e.code, None
        except Exception as e:  # noqa
            delay = 5 * (attempt + 1)
            last = e
    return None, None


def log(msg):
    print(msg, flush=True)


def extract_codes(text):
    out = set()
    for m in INVITE_RE.finditer(text):
        code = m.group(1)
        # invite codes are 20-24 chars; keep a sane window
        if 14 <= len(code) <= 30:
            out.add(code)
    return out


def classify(name):
    low = name.lower()
    best, best_score = "other", 0
    for cat, words in KEYWORDS.items():
        score = 0
        for w in words:
            if w in low:
                score += len(w)  # longer, more specific keyword wins
        if score > best_score:
            best, best_score = cat, score
    return best


def is_suspicious(name):
    low = name.lower()
    for w in SUSPICIOUS:
        if w in low:
            return True
    if len(re.sub(r"\s+", "", name)) < 3:
        return True
    return False


def load_json(path, default):
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path, data):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1, sort_keys=True)
    os.replace(tmp, path)


def verify(code, min_gap):
    """Return (status, name, link_type). status: active | dead | blocked"""
    time.sleep(min_gap + random.uniform(0, 0.4))
    url = "https://chat.whatsapp.com/" + code
    status, body = fetch(url, timeout=25, tries=2)
    if status is None:
        return "blocked", None, None
    if status == 429:
        return "blocked", None, None
    if status != 200 or not body:
        return "dead", None, None
    m = OG_TITLE_RE.search(body)
    title = htmlmod.unescape(m.group(1)).strip() if m else ""
    lt = LINK_TYPE_RE.search(body)
    link_type = lt.group(1) if lt else ""
    if not title:
        return "dead", None, link_type
    return "active", title, link_type


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="data/state.json")
    ap.add_argument("--out", default="docs/catalog.json")
    ap.add_argument("--max-discover", type=int, default=25)
    ap.add_argument("--max-check", type=int, default=120)
    ap.add_argument("--min-gap", type=float, default=1.1)
    ap.add_argument("--sources", default="")
    ap.add_argument("--recheck-after", type=int, default=86400 * 2)
    ap.add_argument("--prefer", default="")
    args = ap.parse_args()

    state = load_json(args.state, {"groups": {}, "sources": {}})
    groups = state["groups"]

    sources = [s.strip() for s in args.sources.split(",") if s.strip()] or DEFAULT_SOURCES
    # oldest-checked sources first
    sources.sort(key=lambda u: state["sources"].get(u, 0))

    # ---------- discovery ----------
    discovered = 0
    for url in sources[: args.max_discover]:
        st, body = fetch(url, timeout=30, tries=2)
        state["sources"][url] = now()
        if not body:
            log("source failed %s (%s)" % (url, st))
            continue
        codes = extract_codes(body)
        new = 0
        for c in codes:
            if c not in groups:
                groups[c] = {"code": c, "status": "new", "first_seen": now(), "last_checked": 0,
                             "fails": 0, "name": None, "cat": None, "source": url}
                new += 1
        discovered += new
        log("source ok %s -> %d links (%d new)" % (url, len(codes), new))
        time.sleep(args.min_gap)

    # ---------- verification queue ----------
    queue = []
    for g in groups.values():
        if g["status"] in ("new", "blocked"):
            queue.append(g)
        elif g["status"] == "active" and now() - g.get("last_checked", 0) > args.recheck_after:
            queue.append(g)
    pref = [x for x in (args.prefer or "").split(",") if x]
    def pri(g):
        src = g.get("source") or ""
        p = 0 if any(x in src for x in pref) else 1
        return (p, g["status"] != "new", g.get("last_checked", 0))
    queue.sort(key=pri)

    save_json(args.state, state)
    checked = active = dead = blocked = 0
    for g in queue[: args.max_check]:
        status, name, link_type = verify(g["code"], args.min_gap)
        g["last_checked"] = now()
        if status == "blocked":
            blocked += 1
            g["fails"] = g.get("fails", 0) + 1
            log("blocked (rate limit) - stopping this run")
            break
        checked += 1
        if status == "active":
            active += 1
            g["status"] = "active"
            g["fails"] = 0
            g["name"] = name
            g["cat"] = classify(name)
            g["suspicious"] = is_suspicious(name)
            g["link_type"] = link_type
        else:
            dead += 1
            g["fails"] = g.get("fails", 0) + 1
            g["status"] = "dead"
            g["dead_since"] = g.get("dead_since") or now()
        if checked % 5 == 0:
            save_json(args.state, state)
            log("  ... %d checked (%d active, %d dead)" % (checked, active, dead))

    # ---------- catalog ----------
    items = []
    for g in groups.values():
        if g["status"] != "active" or not g.get("name"):
            continue
        if g.get("suspicious"):
            continue
        items.append({
            "code": g["code"],
            "name": g["name"],
            "cat": g.get("cat") or "other",
            "verified": g["last_checked"],
            "first_seen": g["first_seen"],
        })
    items.sort(key=lambda x: (-x["verified"], x["name"]))
    per_cat = {}
    for it in items:
        per_cat[it["cat"]] = per_cat.get(it["cat"], 0) + 1
    catalog = {
        "version": int(time.time()),
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "counts": per_cat,
        "total": len(items),
        "groups": items,
    }
    save_json(args.out, catalog)
    save_json(args.state, state)
    log("RUN SUMMARY: discovered=%d checked=%d active=%d dead=%d blocked=%d | catalog total=%d %s"
        % (discovered, checked, active, dead, blocked, len(items), per_cat))


if __name__ == "__main__":
    main()
