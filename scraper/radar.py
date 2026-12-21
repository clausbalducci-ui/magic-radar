"""Magic Radar: legge mtgdecks.net, Scryfall e CoinGecko e scrive docs/data.json.

Gira ogni ora su GitHub Actions. Ricorda cosa ha già visto (data/state.json),
così segna le liste nuove e manda su Telegram solo quello che non ha già mandato.
"""
import json, os, re, sys, time, datetime as dt
from urllib.parse import urljoin
from pathlib import Path
import requests
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "config.json").read_text())
STATE_F = ROOT / "data" / "state.json"
OUT_F = ROOT / "docs" / "data.json"
OFFLINE = os.environ.get("RADAR_OFFLINE")  # cartella con html salvati, per i test
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
      "Accept-Language": "en-US,en;q=0.9"}
BASE = "https://mtgdecks.net"
NOW = dt.datetime.now(dt.timezone.utc)
S = requests.Session(); S.headers.update(UA)
log = lambda *a: print(*a, file=sys.stderr, flush=True)


FC_BUDGET = [int(os.environ.get("FIRECRAWL_MAX", "15"))]


def fetch(url, firecrawl=False):
    """Pagina html. Prima diretto; se bloccato e c'è una chiave Firecrawl (solo dove serve), passa da lì."""
    if OFFLINE:
        f = Path(OFFLINE) / (re.sub(r"[^a-z0-9]+", "_", url.lower())[-120:] + ".html")
        return f.read_text() if f.exists() else ""
    for attempt in range(3):
        try:
            r = S.get(url, timeout=30)
            if r.status_code == 200 and "<html" in r.text[:2000].lower():
                time.sleep(1.2)
                return r.text
            log("http", r.status_code, url)
            if r.status_code in (403, 404, 410):
                break
        except requests.exceptions.InvalidURL as e:
            log("err", e, url); return ""
        except Exception as e:
            log("err", e, url)
        time.sleep(3 * (attempt + 1))
    key = os.environ.get("FIRECRAWL_API_KEY")
    if key and firecrawl and FC_BUDGET[0] > 0:
        FC_BUDGET[0] -= 1
        r = requests.post("https://api.firecrawl.dev/v2/scrape", timeout=90,
                          headers={"Authorization": f"Bearer {key}"},
                          json={"url": url, "formats": ["rawHtml"]})
        if r.ok:
            return r.json().get("data", {}).get("rawHtml", "")
        log("firecrawl", r.status_code, r.text[:200])
    return ""


txt = lambda el: re.sub(r"\s+", " ", el.get_text(" ", strip=True)).replace("\xa0", " ").strip() if el else ""


def parse_record(s):
    m = re.search(r"\((\d+)\s*-\s*(\d+)(?:\s*-\s*(\d+))?\)", s.replace("\xa0", " "))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else (0, 0, 0)


def absu(u):
    return urljoin(BASE + "/", u.split("#")[0])


def deck_id(url):
    m = re.search(r"-(\d+)$", url.split("#")[0].rstrip("/"))
    return m.group(1) if m else url


def paper_price(td):
    p = td.select_one(".paper") if td else None
    m = re.search(r"\$(\d+)", txt(p) if p else txt(td))
    return int(m.group(1)) if m else None


def parse_archetype(html, archetype):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tr in soup.select("tr"):
        a = tr.find("a", href=re.compile(r"-decklist-by-"))
        tds = tr.find_all("td", recursive=False)
        if not a or len(tds) < 10:
            continue
        head = txt(tds[0])
        w, l, d = parse_record(head)
        rank = head.split(" ")[0]
        by = re.sub(r"^By\s+", "", txt(a.find_next("strong")))
        ev_td = next((t for t in tds if t.find("img", class_="platform-icon")), None)
        icon = ev_td.find("img", class_="platform-icon") if ev_td else None
        source = "MTGO" if icon is not None and "mtgo" in (icon.get("src") or "") else "Paper"
        idx = tds.index(ev_td) if ev_td else 6
        players = next((int(txt(t)) for t in tds[idx + 1:idx + 3] if txt(t).isdigit()), None)
        spicy = re.search(r"(\d+)%", txt(tds[idx + 3])) if len(tds) > idx + 3 else None
        date_td = next((t for t in tds if re.search(r"\d{1,2}-[A-Z][a-z]{2}", txt(t))), None)
        dm = re.search(r"(\d{1,2})-([A-Z][a-z]{2})\s*-?\s*(\d{4})?", txt(date_td))
        date = None
        if dm:
            y = int(dm.group(3) or NOW.year)
            date = dt.datetime.strptime(f"{dm.group(1)} {dm.group(2)} {y}", "%d %b %Y").date()
            if not dm.group(3) and date > NOW.date() + dt.timedelta(days=2):
                date = date.replace(year=y - 1)
        out.append(dict(id=deck_id(a["href"]), url=absu(a["href"]), name=txt(a) or "deck", player=by,
                        archetype=archetype, rank=rank, w=w, l=l, d=d,
                        event=txt(ev_td), source=source, players=players,
                        spicy=int(spicy.group(1)) if spicy else None,
                        date=date.isoformat() if date else None,
                        price=paper_price(tds[-2] if len(tds) > 1 else None)))
    return out


def parse_league(html, url):
    soup = BeautifulSoup(html, "lxml")
    title = txt(soup.find("h1")) or "MTGO League"
    title = re.sub(r"\s*\|.*$", "", title)
    m = re.search(r"\|\s*([A-Z][a-z]+ \d{1,2})", txt(soup.find("title")))
    date = None
    if m:
        d = dt.datetime.strptime(f"{m.group(1)} {NOW.year}", "%B %d %Y").date()
        date = (d if d <= NOW.date() + dt.timedelta(days=2) else d.replace(year=NOW.year - 1)).isoformat()
    out = []
    for tr in soup.select("table tr"):
        a = tr.find("a", href=re.compile(r"-decklist-by-"))
        tds = tr.find_all("td", recursive=False)
        if not a or len(tds) < 4:
            continue
        w, l, d = parse_record(txt(tds[0]))
        by = txt(tds[1].find(class_="text-capitalize")).removeprefix("by ").strip()
        arch = txt(tds[2].find("span", class_="small")) if len(tds) > 2 else ""
        out.append(dict(id=deck_id(a["href"]), url=absu(a["href"]), name=txt(a) or "deck", player=by,
                        archetype=arch or "Non classificato", rank=f"{w}-{l}", w=w, l=l, d=d,
                        event=title, event_url=url, source="MTGO", players=None, spicy=None,
                        date=date, price=paper_price(tds[1])))
    return out


def parse_arch_cards(html):
    """Archetipo -> carta simbolo, dalla tabella degli archetipi di mtgdecks."""
    soup = BeautifulSoup(html, "lxml")
    out = {}
    for tr in soup.select("#archetype-breakdown tr, table tr"):
        img = tr.find("img", src=re.compile(r"/img/cropped/"))
        a = tr.find("a", href=re.compile(r"/%s/[a-z0-9-]+$" % CFG["format"]))
        if img and a:
            name = requests.utils.unquote(img["src"].rsplit("/", 1)[-1]).rsplit(".", 1)[0]
            out.setdefault(txt(a), name)
    return out


def parse_deck(html):
    soup = BeautifulSoup(html, "lxml")
    cards, sec = [], None
    box = soup.select_one("#compact .wholeDeck") or soup
    for el in box.select("th.type, tr.cardItem"):
        if el.name == "th":
            sec = txt(el).split(" [")[0].split("[")[0].strip()
            continue
        name = el.get("data-card-id")
        q = int(el.get("data-required") or 0)
        if name and q:
            cards.append(dict(q=q, card=name, sec=sec or "Main"))
    return cards


def scryfall(names, cache):
    todo = [n for n in names if n not in cache]
    for i in range(0, len(todo), 75):
        chunk = todo[i:i + 75]
        try:
            r = requests.post("https://api.scryfall.com/cards/collection", timeout=60,
                              headers={"User-Agent": "MagicRadar/1.0", "Accept": "application/json"},
                              json={"identifiers": [{"name": n.split(" // ")[0]} for n in chunk]})
            r.raise_for_status()
            found = r.json().get("data", [])
        except Exception as e:
            log("scryfall", e); break
        byname = {}
        for c in found:
            img = c.get("image_uris") or (c.get("card_faces") or [{}])[0].get("image_uris") or {}
            info = dict(img=img.get("normal"), art=img.get("art_crop"), cost=c.get("mana_cost") or "",
                        type=c.get("type_line", ""), cmc=c.get("cmc", 0), uri=c.get("scryfall_uri"))
            byname[c["name"].lower()] = info
            byname[c["name"].split(" // ")[0].lower()] = info
        for n in chunk:
            cache[n] = byname.get(n.lower()) or byname.get(n.split(" // ")[0].lower()) or {}
        time.sleep(0.2)
    return cache


def crypto(ids):
    out = {}
    try:
        r = requests.get("https://api.coingecko.com/api/v3/coins/markets", timeout=30,
                         params={"vs_currency": "eur", "ids": ",".join(ids), "sparkline": "true",
                                 "price_change_percentage": "24h,7d"})
        r.raise_for_status()
        for c in r.json():
            spark = (c.get("sparkline_in_7d") or {}).get("price") or []
            out[c["id"]] = dict(name=c["name"], sym=c["symbol"].upper(), eur=c["current_price"],
                                ch24=c.get("price_change_percentage_24h_in_currency"),
                                ch7=c.get("price_change_percentage_7d_in_currency"),
                                spark=[round(x, 6) for x in spark[::6]])
    except Exception as e:
        log("coingecko", e)
    return out


def telegram(text):
    tok, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if not (tok and chat):
        return False
    r = requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", timeout=30,
                      json={"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
    log("telegram", r.status_code)
    return r.ok


def main():
    state = json.loads(STATE_F.read_text()) if STATE_F.exists() else {}
    seen, lists, cards_cache = state.get("seen", {}), state.get("lists", {}), state.get("cards", {})
    sent = set(state.get("sent", []))
    fmt = CFG["format"]
    decks = []
    for arch in CFG["archetypes"]:
        got = []
        for page in range(1, CFG.get("archetype_pages", 2) + 1):
            url = f"{BASE}/{fmt}/{arch['slug']}" + (f"/page:{page}" if page > 1 else "")
            got += parse_archetype(fetch(url), arch["name"])
        log(arch["name"], len(got), "liste")
        decks += got
    # MTGO League: prendo le ultime dalla lista tornei
    league_urls = []
    for page in (1, 2):
        html = fetch(f"{BASE}/{fmt}/tournaments" + (f"/page:{page}" if page > 1 else ""))
        for u in re.findall(r'href="((?:https?://mtgdecks\.net)?/%s/mtgo-[a-z0-9-]*league[a-z0-9-]*-tournament-\d+)"' % fmt, html):
            u = absu(u)
            if u not in league_urls:
                league_urls.append(u)
    league, arch_cards = [], dict(state.get("arch_cards", {}))
    for u in league_urls[:CFG.get("leagues", 4)]:
        h = fetch(u)
        league += parse_league(h, u)
        arch_cards.update(parse_arch_cards(h))
    for a in CFG["archetypes"]:
        if a.get("card"):
            arch_cards[a["name"]] = a["card"]
    log("league", len(league_urls), "eventi,", len(league), "liste")

    if not decks and not league:
        log("Nessun dato letto: tengo i dati precedenti."); sys.exit(1 if not OUT_F.exists() else 0)

    # dedupe e prima volta vista
    allx = {}
    for x in decks + league:
        if x["id"] in allx:
            allx[x["id"]].update({k: v for k, v in x.items() if v not in (None, "")})
        else:
            allx[x["id"]] = x
    for x in allx.values():
        x["first_seen"] = seen.setdefault(x["id"], NOW.isoformat(timespec="minutes"))

    # liste complete (cache: scarico solo le nuove)
    tracked = {a["name"] for a in CFG["archetypes"]}
    want = [x for x in allx.values() if x["id"] not in lists and (x["archetype"] in tracked or x["w"] >= 5)]
    want.sort(key=lambda x: (x["archetype"] not in tracked, -(x["w"] - x["l"])))
    fails = 0
    for x in want[:CFG.get("max_new_lists", 60)]:
        c = parse_deck(fetch(x["url"], firecrawl=x["archetype"] in tracked))
        if c:
            lists[x["id"]] = c; fails = 0
        else:
            fails += 1
            if fails >= 3 and not os.environ.get("FIRECRAWL_API_KEY"):
                log("Le pagine delle liste non rispondono: riprovo al prossimo giro.")
                break
    names = sorted({c["card"] for l in lists.values() for c in l} | set(arch_cards.values()))
    cards_cache = scryfall(names, cards_cache)

    for x in allx.values():
        l = lists.get(x["id"])
        if l:
            spells = [c for c in l if c["sec"] not in ("Land", "Sideboard")]
            key = max(spells or l, key=lambda c: (c["q"], cards_cache.get(c["card"], {}).get("cmc", 0)))
            x["key"] = key["card"]
        if not x.get("key") and arch_cards.get(x["archetype"]):
            x["key"] = arch_cards[x["archetype"]]

    items = sorted(allx.values(), key=lambda x: (x["date"] or "", x["first_seen"]), reverse=True)
    used = {c["card"] for x in items for c in lists.get(x["id"], [])} | {x.get("key") for x in items}
    data = dict(updated=NOW.isoformat(timespec="minutes"), format=fmt,
                archetypes=[a["name"] for a in CFG["archetypes"]],
                hero=CFG.get("hero_card"), leagues=league_urls[:CFG.get("leagues", 4)],
                items=items, lists={k: v for k, v in lists.items() if k in allx},
                cards={k: v for k, v in cards_cache.items() if k in used or k == CFG.get("hero_card")},
                crypto=crypto(CFG.get("crypto", [])))
    if CFG.get("hero_card") and CFG["hero_card"] not in data["cards"]:
        data["cards"].update(scryfall([CFG["hero_card"]], {}))

    # Telegram: 5-0 nuovi degli archetipi seguiti subito, riepilogo alle 8 di Roma
    rome_hour = NOW.astimezone(ZoneInfo("Europe/Rome")).hour
    hot = [x for x in items if x["archetype"] in tracked and x["w"] >= 5 and x["l"] == 0 and x["id"] not in sent]
    site = CFG.get("site_url", "")
    for x in hot:
        if telegram(f"🔥 <b>{x['archetype']} 5-0!</b>\n<a href=\"{x['url']}\">{x['name']}</a> di {x['player']}\n{x['event']}\n{site}"):
            sent.add(x["id"])
    if rome_hour == CFG.get("digest_hour", 8) and state.get("digest_day") != NOW.date().isoformat():
        since = (NOW - dt.timedelta(days=1)).isoformat()
        lines = []
        for a in tracked:
            new = [x for x in items if x["archetype"] == a and x["first_seen"] >= since]
            best = sorted(new, key=lambda x: (x["l"], -x["w"]))[:3]
            five = sum(1 for x in new if x["w"] >= 5 and x["l"] == 0)
            lines.append(f"<b>{a}</b>: {len(new)} liste nuove, {five} da 5-0" +
                         "".join(f"\n• <a href=\"{x['url']}\">{x['name']}</a> {x['w']}-{x['l']}" + (f"-{x['d']}" if x['d'] else "") + f" ({x['player']})" for x in best))
        c = data["crypto"]
        if c:
            lines.append(" · ".join(f"{v['sym']} {v['eur']:,.0f}€ ({(v['ch24'] or 0):+.1f}%)".replace(",", ".") for v in c.values()))
        if telegram("☀️ <b>Magic Radar, buongiorno</b>\n\n" + "\n\n".join(lines) + f"\n\n{site}"):
            state["digest_day"] = NOW.date().isoformat()

    OUT_F.parent.mkdir(parents=True, exist_ok=True)
    OUT_F.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    state.update(arch_cards=arch_cards, seen=seen, lists=lists, cards=cards_cache, sent=sorted(sent)[-2000:])
    STATE_F.parent.mkdir(parents=True, exist_ok=True)
    STATE_F.write_text(json.dumps(state, ensure_ascii=False, separators=(",", ":")))
    log("ok:", len(items), "liste,", len(data["lists"]), "complete,", len(data["cards"]), "carte")


if __name__ == "__main__":
    main()
