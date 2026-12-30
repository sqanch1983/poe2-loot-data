#!/usr/bin/env python3
"""Ceny w Divine Orbach z poe2scout.com -> prices.json. Uruchamiane co godzinę przez GitHub Actions.

  python3 prices.py wynik.json
"""
import datetime, json, re, statistics, sys, time, urllib.parse, urllib.request

API = "https://api.poe2scout.com/poe2/Leagues"
SIDE = re.compile(r"\b(HC|Hardcore|Standard|SSF|Ruthless)\b", re.I)


def get(path=""):
    for i in range(4):
        try:
            r = urllib.request.Request(API + path, headers={"User-Agent": "poe2-loot-data (github.com, hourly price list)", "Accept": "application/json"})
            with urllib.request.urlopen(r, timeout=60) as f:
                return json.load(f)
        except Exception as e:
            err = e
            time.sleep(5 * 2 ** i)
    raise RuntimeError(f"{path or '/'}: {err}")


def low(x):
    """Klucze bez względu na wielkość pierwszej litery (CurrentPrice / currentPrice)."""
    if isinstance(x, dict): return {k[:1].lower() + k[1:]: low(v) for k, v in x.items()}
    return [low(v) for v in x] if isinstance(x, list) else x


def price(item):
    """Bieżąca cena; gdy odbiega ponad dwukrotnie od mediany tygodnia (zawyżona oferta), to mediana."""
    logs = [p["price"] for p in item.get("priceLogs") or [] if p and p.get("price")]
    now = item.get("currentPrice") or 0
    if len(logs) < 3: return now
    mid = statistics.median(logs)
    # szybki, ale ciągły wzrost: potwierdza go cena z poprzedniego notowania
    return now if mid / 2 <= now <= mid * 2 or logs[1] / 2 <= now <= logs[1] * 2 else mid


def main(out):
    leagues = low(get())
    lg = next((l for l in leagues if l["isCurrent"] and not SIDE.search(l["value"])), None)
    if not lg or not lg["divinePrice"] > 0: sys.exit("Brak bieżącej ligi albo ceny Divine Orb")
    base = "/" + urllib.parse.quote(lg["value"])
    ref = "&referenceCurrency=" + urllib.parse.quote("divine")
    cats, res = low(get(base + "/Items/Categories")), {"u": {}, "c": {}}
    for kind, route, l in (("u", "Uniques", cats["uniqueCategories"]), ("c", "Currencies", cats["currencyCategories"])):
        for c in l:
            page, pages = 1, 1
            while page <= pages:
                d = low(get(f"{base}/{route}/ByCategory?category={urllib.parse.quote(c['apiId'])}&perPage=250&page={page}{ref}"))
                for i in d["items"]:
                    div = price(i)
                    if div < 1: continue
                    key = f"{i['name']}|{i['type']}" if kind == "u" else i["text"]
                    res[kind][key] = max(res[kind].get(key, 0), round(div, 1))
                pages = d["pages"]; page += 1
                time.sleep(.6)
    if len(res["u"]) < 5: sys.exit(f"Podejrzanie mało cen unikatów: {len(res['u'])}")
    now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    d = {"schema": 1, "generated": now, "league": lg["value"], "source": "poe2scout.com", **res}
    raw = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    if "<" in raw: sys.exit("Niedozwolony znak w danych")
    open(out, "w").write(raw)
    print(lg["value"], f"Divine = {lg['divinePrice']} ex;", len(res["u"]), "unikatów i", len(res["c"]), "innych od 1 div")
    print("20+ div:", {k: v for m in (res["u"], res["c"]) for k, v in sorted(m.items(), key=lambda x: -x[1]) if v >= 20})


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "prices.json")
