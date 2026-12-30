#!/usr/bin/env python3
"""Buduje db.json dla aplikacji PoE2 Loot z publicznych eksportów danych PoE2.

  python3 build_db.py --fetch          # pobierz świeże źródła, zbuduj, sprawdź i zapisz, jeśli coś się zmieniło
  python3 build_db.py                  # zbuduj z już pobranych plików (.cache/)
  python3 build_db.py --fetch --force  # pomiń porównanie z poprzednią bazą (po świadomej dużej zmianie)

Źródła: RePoE (bazy, mody), Path of Building PoE2 (unikaty),
NeverSink (tier baz i unikatów). Wymaga tylko biblioteki standardowej.
"""
import argparse, collections, datetime, json, re, sys, time, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RAW = "https://raw.githubusercontent.com/"
REPOE = RAW + "repoe-fork/poe2/master/"
POB = RAW + "PathOfBuildingCommunity/PathOfBuilding-PoE2/dev/src/Data/"
NS = RAW + "NeverSinkDev/NeverSink-Filter-for-PoE2/main/"
UNIQUE_FILES = ("amulet belt body boots bow buckler crestshield crossbow dagger flask focus gloves helmet jewel mace "
                "quarterstaff quiver ring sceptre spear staff sword talisman targe towershield traptool wand").split()
SOURCES = {f"{n}.json": REPOE + f"data/{n}.json" for n in ("base_items", "item_classes", "mods", "augments")}
SOURCES["version.txt"] = REPOE + "version.txt"
SOURCES["essence.lua"] = POB + "Essence.lua"
SOURCES["neversink.filter"] = NS + urllib.parse.quote("NeverSink's filter 2 - 0-SOFT.filter")
SOURCES |= {f"unique_{n}.lua": POB + f"Uniques/{n}.lua" for n in UNIQUE_FILES}
OPTIONAL = {"version.txt"}


def fetch(cache):
    cache.mkdir(parents=True, exist_ok=True)

    def one(item):
        name, url = item
        for i in range(4):
            try:
                with urllib.request.urlopen(url, timeout=90) as r:
                    return (cache / name).write_bytes(r.read())
            except Exception as e:
                err = e
                time.sleep(5 * 2 ** i)
        if name not in OPTIONAL:
            raise RuntimeError(f"Nie udało się pobrać {url}: {err}")
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(one, SOURCES.items()))


def clean(t):
    """[Tag|Tekst] -> Tekst, [Tag] -> Tag"""
    t = re.sub(r"\[(?:[^\]|]*\|)?([^\]]*)\]", r"\1", t or "")
    return re.sub(r"[ \t]+\n", "\n", t.replace("\r", "")).strip()


def parse_filter(text):
    """typ -> tier -> [nazwy baz]; czyta także bloki wyłączone (#Show)."""
    out = collections.defaultdict(lambda: collections.defaultdict(list))
    for blk in re.split(r"\n(?=#?(?:Show|Hide)\b)", text):
        head = re.match(r"#?(?:Show|Hide).*?\$type->(\S+) \$tier->(\S+)", blk)
        if head:
            for line in re.findall(r"^#?\s*BaseType == (.+)$", blk, re.M):
                out[head[1]][head[2]] += re.findall(r'"([^"]+)"', line)
    return out


def build(cache, today):
    rules = json.loads((ROOT / "rules.json").read_text())
    load = lambda n: json.loads((cache / n).read_text())
    items, mods = load("base_items.json"), load("mods.json")
    ns_text = (cache / "neversink.filter").read_text(encoding="utf-8-sig")
    ns = parse_filter(ns_text)
    key_re = [re.compile(p) for p in rules["keyMods"]]
    ok = lambda v: v["release_state"] == "released" and v["name"] and "[DNT" not in v["name"]

    # --- tiery baz ---------------------------------------------------------
    tier = {}
    def put(typ, names, t):
        for ns_tier in names:
            for n in ns[typ].get(ns_tier, []):
                tier.setdefault(n, t)
    put("exoticbases", ["superexoticbases", "kalandrabases", "pseudocrafts1", "pseudocrafts2", "commonexoticbases"], "X")
    put("endgame->normalcraft->any", ["t1"], "1")
    put("endgame->jewellery", ["jt1"], "1")
    put("endgame->normalcraft->any", ["t2onlevel"], "2")
    put("endgame->jewellery", ["jt2"], "2")
    put("endgame->normalcraft->any", ["t3onlevel"], "3")
    put("endgame->jewellery", ["jt3", "jt4"], "3")
    chance = {n for t in ns["chancing"].values() for n in t}

    # --- mody: rodziny + pule (która baza może wylosować który mod) ---------
    affixes = [(k, v) for k, v in mods.items() if v["generation_type"] in ("prefix", "suffix")]
    families, fam_index, pools, pool_index = [], {}, [], {}

    def family(entries):
        ids = tuple(k for k, _ in entries)
        if ids not in fam_index:
            top = entries[0][1]
            tiers = [[v["required_level"], clean(v["text"]).replace("\n", " / ")] for _, v in entries]
            fam_index[ids] = len(families)
            families.append({"g": top["type"], "a": "P" if top["generation_type"] == "prefix" else "S",
                             "k": int(any(r.search(top["type"]) for r in key_re)), "t": tiers})
        return fam_index[ids]

    def pool(tags, domain):
        """Pierwszy pasujący tag z listy wag decyduje o tym, czy mod może wypaść."""
        groups = collections.defaultdict(list)
        for k, v in affixes:
            if v["domain"] != domain:
                continue
            w = next((w["weight"] for w in v["spawn_weights"] if w["tag"] in tags), 0)
            if w > 0 and v["text"]:
                groups[v["type"], v["generation_type"], tuple(s["id"] for s in v["stats"])].append((k, v))
        fams = [family(sorted(e, key=lambda x: -x[1]["required_level"])) for e in groups.values()]
        key = tuple(sorted(fams))
        if key not in pool_index:
            pool_index[key] = len(pools)
            pools.append(sorted(fams, key=lambda i: (-families[i]["k"], -families[i]["t"][0][0], families[i]["g"])))
        return pool_index[key]

    # --- osobne pule: mody z desekracji i zaklęcia z korupcji (ulepszanie) -----
    extra = {"fam": [], "pools": []}
    xfam, xpool = {}, {}
    lich = {"Amanamu": "Omen of the Liege", "Kurgal": "Omen of the Blackblooded", "Ulaman": "Omen of the Sovereign"}

    def craft_pool(tags, domain, kinds):
        found = {}
        for k, v in mods.items():
            if v["domain"] != domain or v["generation_type"] not in kinds or not v["text"] or "[DNT" in v["text"]:
                continue
            if next((w["weight"] for w in v["spawn_weights"] if w["tag"] in tags), 0) <= 0:
                continue
            txt = clean(v["text"]).replace("\n", " / ")
            key = (v["type"], v["generation_type"], tuple(s["id"] for s in v["stats"]))
            if key not in found or found[key]["l"] < v["required_level"]:
                f = {"a": {"prefix": "P", "suffix": "S"}.get(v["generation_type"], "C"), "l": v["required_level"], "x": txt}
                who = next((l for l in lich if l in v["name"]), None)
                if who: f["o"] = who
                found[key] = f
        ids = []
        for f in found.values():
            sig = tuple(sorted(f.items()))
            if sig not in xfam:
                xfam[sig] = len(extra["fam"]); extra["fam"].append(f)
            ids.append(xfam[sig])
        ids = tuple(sorted(set(ids), key=lambda i: (extra["fam"][i]["a"], extra["fam"][i]["x"])))
        if ids not in xpool:
            xpool[ids] = len(extra["pools"]); extra["pools"].append(list(ids))
        return xpool[ids]

    # --- bazy ----------------------------------------------------------------
    classes = {c: s["id"] for s in rules["slots"] for c in s["classes"]}
    bases, seen = [], set()
    for iid, v in items.items():
        cls, tags = v["item_class"], v["tags"]
        if cls not in classes or not ok(v) or "runeforged" in tags or "demigods" in tags:
            continue
        if cls == "Jewel" and v["name"] == "Timeless Jewel":
            continue
        t = tier.get(v["name"], "4")
        if cls == "Jewel" and t == "4":
            t = "2"
        lvl = (v.get("requirements") or {}).get("level") or v["drop_level"]
        if t == "4" and lvl < 45:       # baza levelingowa - nieistotna w endgame
            continue
        p = v["properties"]
        imp = [clean(mods[i]["text"]) for i in v["implicits"] if i in mods and mods[i]["text"]]
        b = {"id": iid.rsplit("/", 1)[-1], "n": v["name"], "c": cls, "l": lvl, "t": t}
        dfn = {s: p[f]["max"] for f, s in (("armour", "ar"), ("evasion", "ev"), ("energy_shield", "es"), ("ward", "wa")) if p.get(f)}
        if dfn:
            b["d"] = dfn
        if p.get("attack_time") and p.get("physical_damage_max"):
            aps, lo, hi = 1000 / p["attack_time"], p["physical_damage_min"], p["physical_damage_max"]
            b["w"] = {"aps": round(aps, 2), "crit": round((p["critical_strike_chance"] or 0) / 100, 1),
                      "dmg": [lo, hi], "dps": round((lo + hi) / 2 * aps, 1)}
        if imp:
            b["i"] = imp
        b["p"] = pool(set(tags), v["domain"])
        b["e"] = craft_pool(set(tags), "desecrated", ("prefix", "suffix"))
        b["o"] = craft_pool(set(tags), v["domain"], ("corrupted",))
        g = []
        if t in "X12": g.append("crafting-base")
        if t == "X": g.append("exotic")
        if v["name"] in chance: g.append("chance-base")
        b["g"] = g
        sig = (b["n"], str(dfn), str(imp))
        if sig not in seen:
            seen.add(sig)
            bases.append(b)
    bases.sort(key=lambda b: ("X1234".index(b["t"]) if b["t"] != "X" else 1.5, -b["l"], b["n"]))

    # --- unikaty (bloki tekstowe PoB) ----------------------------------------
    utier = {}
    for src, t in (("t1", "S"), ("t2", "A"), ("multispecialhigh", "?"), ("multispecial", "?"), ("t3boss", "B"), ("t3", "C"), ("hideable", "D")):
        for n in ns["uniques"].get(src, []):
            utier.setdefault(n, t)
    cls_of = {}
    for v in items.values():
        if ok(v) and (v["item_class"] in classes or "Flask" in v["item_class"] or v["item_class"] == "UtilityFlask"):
            cls_of.setdefault(v["name"], (v["item_class"], (v.get("requirements") or {}).get("level") or 0))
    uniques = []
    for f in UNIQUE_FILES:
        for blk in re.findall(r"\[\[\n(.*?)\n?\]\]", (cache / f"unique_{f}.lua").read_text(), re.S):
            lines = [x.strip() for x in blk.split("\n") if x.strip()]
            u = {"n": lines[0], "b": lines[1]}
            # baza zmieniona w patchu: kilka linii {version:N}Baza - bierzemy ostatnią
            alt = [x for x in lines[1:10] if re.match(r"\{v(ersion|ariant):[\d,]+\}", x) and re.sub(r"\{[^}]*\}", "", x) in cls_of]
            if alt:
                u["b"] = re.sub(r"\{[^}]*\}", "", alt[-1])
                lines = [x for x in lines if x not in alt]
                lines.insert(1, u["b"])
            elif u["b"].startswith(("Version:", "Variant:")):
                u["b"] = next(x for x in lines if x in cls_of)
                lines.remove(u["b"]); lines.insert(1, u["b"])
            opts = {"variant": [], "version": []}
            body, src, lvl = [], [], None
            for ln in lines[2:]:
                m = re.match(r"(Variant|Version|Source|League|Implicits|Requires Level|LevelReq|Selected[\w ]*|Has Alt[\w ]*|Limited to|Radius|Sockets|Item Level|Upgrade|Talisman Tier|Unreleased|Allow Duplicate[\w ]*)\b:? ?(.*)", ln)
                if m and not (m[1] == "Radius" and "%" in ln):
                    if m[1] in ("Variant", "Version"): opts[m[1].lower()].append(m[2])
                    elif m[1] == "Source": src.append(re.sub(r"\w+\{([^}]*)\}", r"\1", m[2]))
                    elif m[1] in ("Requires Level", "LevelReq"):
                        d = re.search(r"\d+", m[2]); lvl = int(d[0]) if d else None
                    continue
                keep = True
                for kind, names in opts.items():
                    tg = re.search(r"\{%s:([\d,]+)\}" % kind, ln)
                    # "Pre X / Current" to historia zmian: zostaje ostatni; inne warianty to realne odmiany
                    if tg and names and (kind == "version" or re.search(r"Pre |Current", " ".join(names))):
                        keep &= str(len(names)) in tg[1].split(",")
                if keep:
                    body.append(re.sub(r"\{[^}]*\}", "", ln))
            cls, blvl = cls_of.get(u["b"], (None, 0))
            if any("No longer obtainable" in s for s in src):
                continue
            u |= {"f": f, "c": cls or f, "l": lvl or blvl, "x": body, "t": utier.get(u["b"], "C")}
            boss = [s for s in src if s.startswith("Drops from")]
            if len(body) > 14:      # np. Mageblood: dziesiątki wariantów do wyboru
                u["x"], u["m"] = body[:14], len(body) - 14
            if src: u["s"] = "; ".join(src)
            u["g"] = (["boss-drop"] if boss else []) + (["high-value"] if u["t"] in "SA" else [])
            uniques.append(u)
    # baza spoza eksportu (np. Timeless Jewel): klasa jak u reszty unikatów z tego samego pliku
    for u in uniques:
        if u["c"] in UNIQUE_FILES:
            u["c"] = collections.Counter(x["c"] for x in uniques if x["f"] == u["f"] and x["c"] not in UNIQUE_FILES).most_common(1)[0][0]
    for u in uniques: del u["f"]
    uniques.sort(key=lambda u: ("SA?BCD".index(u["t"]), u["n"]))

    craft = extra | build_craft(rules, items, mods, load("augments.json"), (cache / "essence.lua").read_text(), ns_text, classes)
    craft["lich"] = lich

    ver = (cache / "version.txt").read_text().strip() if (cache / "version.txt").exists() else ""
    nsver = re.search(r"VERSION:\s*(\S+)", ns_text)
    out = {
        "bases": bases, "mods": {"families": families, "pools": pools}, "uniques": uniques, "craft": craft,
    }
    # nazwy klas i slotów wprost z danych gry; własną etykietę mają tylko sloty zbierające kilka klas
    names = {c: v["name"] for c, v in load("item_classes.json").items()}
    slots = [{"id": s["id"], "label": s.get("label") or names[s["classes"][0]], "classes": [[c, names[c]] for c in s["classes"]]} for s in rules["slots"]]
    uclasses = sorted({u["c"] for u in uniques}, key=lambda c: names[c])
    out["manifest"] = {
        "schema": 2, "patch": ver or "nieznany", "generated": today, "filter": nsver[1] if nsver else "?",
        "slots": slots, "uniqueClasses": [[c, names[c]] for c in uclasses], "breakpointMin": rules["breakpointMin"], "aliases": rules["aliases"],
        "counts": {"bases": len(bases), "modFamilies": len(families), "uniques": len(uniques),
                   "currencies": len(craft["cur"]), "essences": len(craft["ess"]), "augments": len(craft["aug"])},
    }
    validate(out, tier, {b["n"] for b in bases})
    return out


def build_craft(rules, items, mods, augments, essence, ns_text, classes):
    """Dane do kolejności ulepszania: waluty z opisami z gry, esencje i to, co można włożyć w gniazda."""
    r = rules["craft"]
    # tylko to, co filtr nadal obsługuje: wycofane waluty (np. część omenów) zostają pominięte
    in_filter = set(re.findall(r'"([^"\n]+)"', "\n".join(re.findall(r"^#?\s*BaseType .*$", ns_text, re.M))))
    want = [re.compile(p) for p in r["currencies"]]
    cur = {}
    for v in items.values():
        d = clean((v.get("properties") or {}).get("description"))
        if v["name"] in in_filter and d and v["release_state"] == "released" and any(w.search(v["name"]) for w in want):
            cur[v["name"]] = re.sub(r"\s*\n\s*", " ", d)

    grades = (("Lesser ", "L"), ("Greater ", "G"), ("Perfect ", "P"))
    ess = []
    for name, lvl, body in re.findall(r'name = "([^"]+)".*?tierLevel = (\d+), mods = \{(.*?)\}, \}', essence):
        grade = next((g for p, g in grades if name.startswith(p)), "N")
        d = next((clean(v["properties"].get("description")) for v in items.values() if v["name"] == name), "")
        if grade == "N" and "Removes a random" in d: grade = "C"
        if name not in in_filter: continue
        by_class = {}
        for cls, mid in re.findall(r'\["([^"]+)"\] = "([^"]+)"', body):
            m = mods.get(mid)
            if cls in classes and m and m["text"]:
                a = {"prefix": "P", "suffix": "S"}.get(m["generation_type"], "?")
                by_class.setdefault((a, clean(m["text"]).replace("\n", " / "), m["required_level"]), []).append(cls)
        if by_class:
            ess.append({"n": name, "g": grade, "m": [[a, t, l, c] for (a, t, l), c in by_class.items()]})

    aug = []
    for iid, a in augments.items():
        b = items.get(iid)
        if not b or b["release_state"] != "released" or "[DNT" in b["name"]:
            continue
        eff = []
        for cat, v in a["categories"].items():
            cl = r["augmentClasses"].get(cat)
            if cl and v.get("stat_text"):
                eff.append([[c for c in cl if c in classes], clean(" / ".join(v["stat_text"])).replace("\n", " / ")])
        if eff:
            aug.append({"n": b["name"], "k": clean(a["type_name"]), "l": a.get("required_level") or 1, "e": eff} | ({"u": clean(a["limit"])} if a.get("limit") else {}))
    unknown = {c for a in augments.values() for c in a["categories"]} - set(r["augmentClasses"])
    if unknown: print("Ostrzeżenie: nieznane kategorie gniazd", sorted(unknown))
    return {"cur": cur, "ess": ess, "aug": aug, "minLevel": r["minLevel"], "quality": r["quality"], "bones": r["bones"]}


def validate(db, tier, names):
    """Zatrzymaj build, gdy po patchu zmienił się format źródeł, zamiast wydać pustą bazę."""
    err = []
    for k, n in (("bases", 250), ("uniques", 250)):
        if len(db[k]) < n: err.append(f"{k}: tylko {len(db[k])} rekordów (oczekiwano >= {n})")
    for s in db["manifest"]["slots"]:
        for c, _ in s["classes"]:
            top = [b for b in db["bases"] if b["c"] == c and b["t"] in "X12"]
            if not top: err.append(f"klasa {c}: brak baz endgame")
            elif not db["mods"]["pools"][top[0]["p"]]: err.append(f"klasa {c}: pusta pula modów")
    fam, pools = db["mods"]["families"], db["mods"]["pools"]
    if any(not f["t"] or not f["t"][0][1] for f in fam): err.append("mody: rodzina bez tierów lub tekstu")
    if any(i >= len(fam) for p in pools for i in p) or any(b["p"] >= len(pools) for b in db["bases"]): err.append("mody: błędny indeks")
    if not 78 <= max(f["t"][0][0] for f in fam if f["k"]) <= 100: err.append("mody kluczowe: podejrzany najwyższy ilvl")
    if not any(b["t"] == "1" for b in db["bases"]) or not any(u["t"] == "S" for u in db["uniques"]):
        err.append("filtr NeverSink: brak najwyższych tierów")
    cr = db["craft"]
    need = ("Orb of Transmutation", "Orb of Augmentation", "Regal Orb", "Exalted Orb", "Chaos Orb", "Orb of Annulment", "Divine Orb", "Vaal Orb")
    if missing := [n for n in need if n not in cr["cur"]]: err.append(f"ulepszanie: brak walut {missing}")
    if len(cr["ess"]) < 40 or len(cr["aug"]) < 100: err.append(f"ulepszanie: {len(cr['ess'])} esencji, {len(cr['aug'])} wkładek do gniazd")
    if any(i >= len(cr["fam"]) for p in cr["pools"] for i in p): err.append("ulepszanie: błędny indeks")
    if err: sys.exit("BŁĄD WALIDACJI:\n  " + "\n  ".join(err))
    lost = sorted(set(tier) - names)
    print(f"Ostrzeżenia: {len(lost)} baz z filtra bez rekordu {lost[:12]}")


def compare(new, old):
    """Nagły ubytek danych to raczej zmiana formatu źródła niż patch."""
    err = []
    for k, was in old["manifest"]["counts"].items():
        now = new["manifest"]["counts"].get(k, was)     # moduł usunięty celowo
        if now < was * 0.8: err.append(f"{k}: {was} -> {now}")
    if err: sys.exit("BŁĄD: ubyło ponad 20% danych, nie publikuję (świadoma zmiana: --force):\n  " + "\n  ".join(err))


def content(db):
    """Baza bez daty budowy: do sprawdzenia, czy coś się naprawdę zmieniło."""
    return json.dumps(db | {"manifest": db["manifest"] | {"generated": ""}}, ensure_ascii=False, sort_keys=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--fetch", action="store_true", help="pobierz źródła przed budowaniem")
    ap.add_argument("--force", action="store_true", help="pomiń porównanie z poprzednią bazą")
    ap.add_argument("--cache", type=Path, default=ROOT / ".cache")
    a = ap.parse_args()
    if a.fetch: fetch(a.cache)
    now = datetime.datetime.now(datetime.timezone.utc)
    # Aplikacja odrzuca pliki ze znakiem "<" (ochrona przed wstrzyknięciem HTML)
    db = json.loads(json.dumps(build(a.cache, now.strftime("%Y-%m-%dT%H:%MZ")), ensure_ascii=False).replace("<", "‹"))
    out, check = ROOT / "db.json", ROOT / "last_check.txt"
    old = json.loads(out.read_text()) if out.exists() else None
    if old and not a.force: compare(db, old)
    print("Patch", db["manifest"]["patch"], db["manifest"]["counts"])
    if old and content(old) == content(db):
        print("Bez zmian w danych.")
        # Wpis co 2 tygodnie: GitHub wyłącza harmonogram po 60 dniach bez aktywności w repo
        if not check.exists() or (now.date() - datetime.date.fromisoformat(check.read_text().strip())).days >= 14:
            check.write_text(f"{now.date()}\n")
    else:
        out.write_text(json.dumps(db, ensure_ascii=False, separators=(",", ":")))
        m = db["manifest"]
        (ROOT / "version.json").write_text(json.dumps({k: m[k] for k in ("schema", "patch", "generated")}) + "\n")
        check.write_text(f"{now.date()}\n")
        print(f"Nowa baza: {out.stat().st_size // 1024} KB")
