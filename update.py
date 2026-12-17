#!/usr/bin/env python3
"""The Follow-Through: data pipeline.

Pulls every major EU decision of the last two years from EUR-Lex (Cellar SPARQL), sorts each
into a section, collects its milestones and follow-up acts, and adds Eurostat data for the
targets we track. Writes data.json, which the site reads.

New decisions are picked up automatically each time this runs (e.g. once a day).

Optional: with ANTHROPIC_API_KEY set, Claude writes a catchy headline, a plain-English summary
and picks the section for each new decision (cached in ai_cache.json, so each costs once).

Run:  python3 update.py
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
SPARQL = "https://publications.europa.eu/webapi/rdf/sparql"
EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/"
TODAY = date.today()
P = "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>\nPREFIX xsd: <http://www.w3.org/2001/XMLSchema#>\n"
ENG = "<http://publications.europa.eu/resource/authority/language/ENG>"
RT = "http://publications.europa.eu/resource/authority/resource-type/"


def http_json(url, data=None, headers=None, tries=3):
    for i in range(tries):
        try:
            req = urllib.request.Request(url, data=data, headers=headers or {})
            with urllib.request.urlopen(req, timeout=180) as r:
                return json.load(r)
        except Exception as e:
            if i == tries - 1:
                raise
            print("  retry after error:", e)
            time.sleep(5 * (i + 1))


def sparql(q):
    body = urllib.parse.urlencode({"query": P + q}).encode()
    d = http_json(SPARQL, data=body, headers={"Accept": "application/sparql-results+json"})
    return [{k: v["value"] for k, v in b.items()} for b in d["results"]["bindings"]]


# ---------------------------------------------------------------- 1. decisions
def fetch_decisions(start, end):
    types = ",".join(f"<{RT}{t}>" for t in ("REG", "DIR", "DEC"))
    q = f"""SELECT ?celex ?date ?title
  (GROUP_CONCAT(DISTINCT STR(?dc); separator=" ") AS ?codes)
  (GROUP_CONCAT(DISTINCT STR(?eif); separator=" ") AS ?eifs)
  (GROUP_CONCAT(DISTINCT STR(?dl); separator=" ") AS ?deadlines)
WHERE {{
  ?w cdm:resource_legal_id_celex ?celex ; cdm:work_date_document ?date ; cdm:work_has_resource-type ?type .
  FILTER(?type IN ({types}))
  FILTER(?date >= "{start}"^^xsd:date && ?date < "{end}"^^xsd:date)
  FILTER(STRSTARTS(?celex, "3") && !CONTAINS(?celex, "("))
  ?e cdm:expression_belongs_to_work ?w ; cdm:expression_title ?title ; cdm:expression_uses_language {ENG} .
  FILTER(
    CONTAINS(SUBSTR(?title, 1, 130), "of the European Parliament and of the Council")
    || STRSTARTS(?title, "Council Regulation (EU)") || STRSTARTS(?title, "Council Directive (EU)")
    || STRSTARTS(?title, "Council Decision (CFSP)")
    || STRSTARTS(?title, "Council Decision (EU)") || STRSTARTS(?title, "Council Decision (Euratom)")
  )
  FILTER(!REGEX(SUBSTR(?title, 1, 260), "position to be (taken|adopted)|appointing |replacing (a|an|the) |nominated by|external auditors|alternate member", "i"))
  FILTER(!CONTAINS(?title, "Corrigendum"))
  OPTIONAL {{ ?w cdm:resource_legal_is_about_concept_directory-code ?dc }}
  OPTIONAL {{ ?w cdm:resource_legal_date_entry-into-force ?eif }}
  OPTIONAL {{ ?w cdm:resource_legal_date_deadline ?dl }}
}} GROUP BY ?celex ?date ?title"""
    return sparql(q)


def follow_ups(celexes):
    """Acts and documents linked to each decision after its adoption."""
    vals = " ".join(f'"{c}"^^xsd:string' for c in celexes)
    q = f"""SELECT ?parent ?rel ?celex ?date ?title WHERE {{
  VALUES ?parent {{ {vals} }}
  ?p cdm:resource_legal_id_celex ?parent .
  {{ ?w cdm:resource_legal_based_on_resource_legal ?p . BIND("based_on" AS ?rel) }}
  UNION {{ ?w cdm:resource_legal_amends_resource_legal ?p . BIND("amended_by" AS ?rel) }}
  UNION {{ ?p cdm:resource_legal_amends_resource_legal ?w . BIND("changes" AS ?rel) }}
  ?w cdm:resource_legal_id_celex ?celex ; cdm:work_date_document ?date .
  FILTER(!CONTAINS(?celex, "("))
  OPTIONAL {{ ?e cdm:expression_belongs_to_work ?w ; cdm:expression_title ?title ; cdm:expression_uses_language {ENG} . }}
}}"""
    return sparql(q)


# ---------------------------------------------------------------- 2. text helpers
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def subject_of(title):
    t = re.sub(r"\s+", " ", title.replace("\xa0", " "))   # older titles use non-breaking spaces
    t = re.sub(r"\s*\(Text with EEA relevance\)\s*", " ", t).strip().rstrip(".")
    m = re.search(rf"\b\d{{1,2}} (?:{MONTHS}) \d{{4}}\s+(.*)$", t)
    return m.group(1) if m else t


def reference(title):
    m = re.search(r"(Regulation|Directive|Decision)(?: \((?:EU|CFSP|EU, Euratom)\))? (\d{4}/\d+)", title)
    return f"{m.group(1)} {m.group(2)}" if m else title[:40]


def is_update(title):
    """A foreign-policy decision that changes an earlier one (sanctions lists, mission mandates, aid budgets)."""
    return "(CFSP)" in title[:40] and bool(re.match(r"amending |updating ", subject_of(title), re.I))


def kind_of(title):
    if "European Parliament and of the Council" in title[:130]:
        return "EU law"
    if is_update(title):
        return "Foreign policy update"
    if "(CFSP)" in title[:40]:
        return "Foreign policy decision"
    return "Council act"


def tidy(s, n=105):
    s = re.sub(r"\s+", " ", s).strip(" ,;")
    s = re.split(r",? and (?:amending|repealing|correcting) |,? amending (?:Council )?(?:Regulation|Directive|Decision)s? ", s)[0]
    s = re.sub(r"^(?:the|a|an) ", "", s)
    s = re.split(r",? and (?:establishing|laying down|repealing|on the|setting up|providing for) |, establishing |, laying down ", s)[0]
    s = re.sub(r"(?<!European )(?<!Customs )(?<!Banking )(?<!Energy )(?<!Markets )\bUnion\b(?= [a-z])", "EU", s)
    if len(s) > n:
        # cut at a natural break rather than mid-sentence; only very long subjects get an ellipsis
        k = max(s.rfind(", ", 0, n + 30), s.rfind(" for the purposes of", 0, n + 30))
        if k > n * 0.55:
            s = s[:k]
        elif len(s) > 230:
            s = s[:220].rsplit(" ", 1)[0] + "…"
    return s[0].upper() + s[1:] if s else s


REF = r"(?:Council |Commission )?(?:Implementing |Delegated )?(?:Regulations?|Directives?|Decisions?)(?: \((?:EU|EC|CFSP|EU, Euratom)\))?(?: No)? \d+(?:/\d+)*(?:/(?:EC|EU|EEC|CFSP))?(?:,? (?:and )?(?:\((?:EU|EC)\) )?(?:No )?\d+(?:/\d+)*(?:/(?:EC|EU|EEC))?)*"


# who the sanctions regimes are aimed at, in plain words (checked in this order)
SANCTION_TARGETS = [
    ("illegal recognition, occupation or annexation", "Russian-occupied areas of Ukraine"),
    ("annexation of Crimea", "Crimea and Sevastopol"),
    ("military support to Russia", "Iran over arms for Russia"),
    ("Belarus", "Belarus"),
    ("Transnistrian", "Transnistria's leaders"),
    ("Moldova", "those destabilising Moldova"),
    ("Russia’s destabilising activities", "Russia's hybrid attacks"),
    ("Russia's destabilising activities", "Russia's hybrid attacks"),
    ("Russia’s destabilizing activities", "Russia's hybrid attacks"),
    ("Russia's destabilizing activities", "Russia's hybrid attacks"),
    ("situation in Russia", "Russia over human rights"),
    ("bodies in view of the situation in Ukraine", "former Ukrainian officials over stolen funds"),
    ("Ukraine", "Russia over the war in Ukraine"),
    ("human rights violations", "human rights abusers worldwide"),
    ("cyber-attacks", "cyber-attackers"),
    ("chemical weapons", "chemical weapons users"),
    ("ISIL", "ISIL (Da'esh) and Al-Qaeda"),
    ("Hamas", "Hamas and Palestinian Islamic Jihad"),
    ("terrorism", "terrorist groups"),
    ("Türkiye", "Türkiye over drilling off Cyprus"),
    ("Democratic People", "North Korea"),
    ("Republic of the Congo", "DR Congo"),
    ("Myanmar", "Myanmar"),
    ("Sudan", "Sudan"),
]


def sanction_target(s):
    """Plain-words name of who a sanctions regime targets, or None."""
    return next((w for k, w in SANCTION_TARGETS if k.lower() in s.lower()), None)


def update_headline(s):
    """Neutral headline for a decision that changes an earlier one: the title says what is changed, not how."""
    if "restrictive measures" in s or "specific measures to combat terrorism" in s:
        who = next((w for k, w in SANCTION_TARGETS if k.lower() in s.lower()), None)
        if not who:
            rest = s.split("restrictive measures", 1)[-1]
            rest = rest.rsplit("situation in ", 1)[-1] if "situation in " in rest else re.sub(r"^\s*(?:against|in view of|concerning|directed against) ", "", rest)
            m = re.match(r"\s*(?:the )?(.*?)(?: and the |,|$)", rest)
            who = tidy(m.group(1), 50) if m and m.group(1) else "an existing regime"
        return f"Sanctions update: {who}"
    if "European Peace Facility" in s:
        if re.search(r"establishing a European Peace Facility\s*$", s):
            return "Rules of the European Peace Facility (EU military aid fund) changed"
        m = re.search(r"(?:to support|support to|for the supply to|capacities of) (?:the )?(.*?)(?: with | in | of military|,|$)", s)
        return f"Military aid update: {tidy(m.group(1), 70) if m else 'European Peace Facility'}"
    m = re.search(r"Special Representative for (?:the )?(.*?)(?:,|$)", s)
    if m:
        return f"EU envoy update: {tidy(m.group(1), 70)}"
    if re.search(r"mission|operation", s, re.I):
        acr = re.findall(r"\((EU[^)]*)\)", s)
        m = re.search(r"((?:European Union|Union) [^,(]*?(?:[Mm]ission|[Oo]peration)[^,(]*)", s)
        name = acr[-1] if acr else tidy(re.sub(r"^(?:European )?Union ", "EU ", m.group(1)), 70) if m else "an EU mission"
        return f"Mission update: {name}"
    rest = re.sub(r"^(?:amending|updating) (?:Council )?(?:Joint Action|Decision|Common Position)s? (?:\(CFSP\) )?[\d/]+(?:/CFSP)?\s*", "", s)
    rest = re.sub(r"^(?:on|concerning) (?:a |an |the )?", "", rest)
    return "Foreign policy update: " + lower1(tidy(rest or s, 80))


def find_photo_candidates(decisions, cache, budget_s=2700):
    """One-off photo search (photo_queries.json: decision id -> picture searches written by hand).
    Results go to ai_cache.json as 'cand:<id>' and are NOT shown on the site: they are checked
    by eye first, and only the approved ones are copied into photos.json > decisions."""
    qpath = os.path.join(HERE, "photo_queries.json")
    if not os.path.exists(qpath):
        return
    import photo_match as P
    Q = json.load(open(qpath))
    last, errors = [0.0], [0]

    def commons(q, offset=0, n=50, qi=False):
        u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(dict(
            action="query", format="json", generator="search", gsrnamespace=6, gsrlimit=n, gsroffset=offset,
            gsrsearch="filetype:bitmap " + q, prop="imageinfo", iiprop="url|extmetadata|size", iiextmetadatalanguage="en"))
        for attempt in range(8):
            wait = 2.0 - (time.time() - last[0])
            if wait > 0:
                time.sleep(wait)
            last[0] = time.time()
            try:
                with urllib.request.urlopen(urllib.request.Request(u, headers=P.UA), timeout=40) as r:
                    js = json.load(r)
            except Exception:
                errors[0] += 1
                time.sleep(20)
                continue
            if "error" in js:
                errors[0] += 1
                time.sleep(20)
                continue
            pages = sorted(js.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
            for pg in pages:
                ii = (pg.get("imageinfo") or [{}])[0]
                url = ii.get("url", "")
                m = re.match(r"https://upload\.wikimedia\.org/wikipedia/commons/(\w/\w\w)/(.+)$", url)
                if m and ii.get("width", 0) > 1280 and url.lower().endswith((".jpg", ".jpeg")):
                    ii["thumburl"] = f"https://thumb.wikimedia.org/wikipedia/commons/thumb/{m.group(1)}/{m.group(2)}/1280px-{m.group(2)}"
            return pages
        return []

    P.commons = commons
    used = {x["source"] for k, x in cache.items() if k.startswith(("photo:", "cand:")) and x}
    f = P.Finder(used)
    f.offset = {}
    _more = f._more

    def more_all(q, max_off=200):   # no 'Quality images' pass: those searches are the ones Commons refuses
        f.offset[(q, "qi")] = None
        return _more(q, max_off)
    f._more = more_all
    t0, n, miss = time.time(), 0, 0
    for d in sorted(decisions, key=lambda d: d["date"], reverse=True):
        key = f"cand:{d['id']}"
        if d["id"] not in Q or key in cache:
            continue
        if time.time() - t0 > budget_s:
            break
        p, e0 = None, errors[0]
        for q in Q[d["id"]]:
            p = f.take(q, strict=True)
            if p:
                break
        if p is None and errors[0] > e0:
            continue   # Commons refused some searches: try this one again on the next run
        cache[key] = p
        n += 1
        miss += p is None
    left = sum(1 for k in Q if f"cand:{k}" not in cache)
    print(f"  photo candidates: {n} searched ({miss} without a match), {left} still to do, {f.calls} searches")


def unique_photos(decisions, picked, pool, cache):
    """A photo picked by hand for one decision belongs to that decision only: any other decision that got
    the same picture from the shared pool is given another pool photo (least used, never a hand-picked one)."""
    taken = {p["url"] for p in picked.values()} | {p.get("source") for p in picked.values()}
    uses = {}
    for d in decisions:
        if d.get("photo"):
            uses[d["photo"]["url"]] = uses.get(d["photo"]["url"], 0) + 1
    moved = 0
    for d in sorted(decisions, key=lambda d: d["date"], reverse=True):
        p = d.get("photo")
        if d["id"] in picked or not p or (p["url"] not in taken and p.get("source") not in taken):
            continue
        q = (cache.get(f"photo:{d['id']}") or {}).get("q")
        ok = [c for c in pool.get(q) or [] if c["url"] not in taken and c.get("source") not in taken]
        if ok:   # another photo from the same search, so the subject stays the same
            k = int(hashlib.md5(d["id"].encode()).hexdigest(), 16) % len(ok)
            c = min(ok[k:] + ok[:k], key=lambda c: uses.get(c["url"], 0))
            uses[c["url"]] = uses.get(c["url"], 0) + 1
            d["photo"] = {k2: v for k2, v in c.items() if k2 not in ("q", "qi")}
        else:    # none left: the page falls back to its topic or section picture
            d.pop("photo", None)
        moved += 1
    print(f"  {moved} photos changed so that hand-picked photos are used only once")


HAND_HEADLINES = {}   # filled in main() from headlines.json: headlines written by hand, preferred to the rules below

SHORT_CUTS = [" in the context of ", " as regards ", " in view of ", " pursuant to ", " relating to ", " concerning ",
              " with a view to ", " in order to ", " for the purpose of ", " for the period ", " in relation to ",
              " in the field of ", " on the implementation of ", ", ", " and the ", " on the "]


def polish(h, title=""):
    """Last pass on a rule-made headline: never longer than ~85 characters, never cut mid-phrase."""
    h = re.sub(r"\s+", " ", h).strip(" ,;").rstrip("…").strip()
    h = h.replace(", on behalf of the European Union,", "").replace(", on behalf of the Union,", "")
    h = re.sub(r"\s*\((?:Text with EEA relevance|recast)\)", "", h)
    if len(h) <= 85:
        return h
    for sep in SHORT_CUTS:
        k = h.find(sep, 30)
        if 30 <= k <= 85:
            return h[:k].strip(" ,")
    h = h[:82].rsplit(" ", 1)[0]
    while True:   # never end on a dangling 'of the', 'and', 'between the European'...
        t = re.sub(r"[\s,(]+(?:the|of|in|on|and|or|to|for|a|an|by|with|between|from|at|its|their|European|Union|EU|Member|certain)$", "", h)
        if t == h:
            return h.strip(" ,")
        h = t


def headline(title):
    """Readable headline from the official title (used when no hand-written headline exists)."""
    return polish(_headline(title), title)


def _headline(title):
    s = subject_of(title)
    if is_update(title):
        return update_headline(s)
    low = s.lower()
    rules = [
        (r"^(?:further )?extending the mandate of the European Union Special Representative for (?:the )?(.*?)(?: and amending|,|$)",
         lambda m: f"Mandate of EU envoy for {tidy(m.group(1), 60)} extended"),
        (r"^empowering (\w+) to (.*)", lambda m: f"{m.group(1)} allowed to {tidy(m.group(2), 70)}"),
        (r"^(?:inviting|authorising) (?:the )?Member States to (\w+)(?:, in the interest of the European Union,)? (?:the )?(.*)",
         lambda m: f"EU countries {'asked' if m.group(0).lower().startswith('inviting') else 'allowed'} to {m.group(1)} {tidy(m.group(2), 60)}"),
        (r"^authorising the (?:European )?Commission to (?:participate|take part)(?:, on behalf of the (?:European )?Union,)? in (?:the )?negotiations (?:within .*? )?(?:for|on) (?:an? |the )?(.*)",
         lambda m: f"Commission to negotiate {tidy(m.group(1), 70)}"),
        (r"^authorising the opening of negotiations with (?:the )?(.*?) (?:for|on) (?:an? |the )?(?:agreement (?:on |between .*? on )?)?(.*)",
         lambda m: f"EU opens talks with {short_name(m.group(1))} on {lower1(tidy(m.group(2), 50))}"),
        (r"^adopting the Council.s position on (?:the )?(draft (?:amending )?budget.*?)(?: of the European Union| for|$)",
         lambda m: f"EU countries adopt position on {m.group(1)}"),
        (r"^on the submission, on behalf of the (?:European )?Union, of (?:an? )?(?:proposals? (?:for (?:the |an? )?|to )?)?(.*)",
         lambda m: f"EU proposes {'to ' if m.group(0).find('proposal to') > 0 or m.group(0).find('proposals to') > 0 else ''}{lower1(tidy(m.group(1), 70))}"),
        (r"^on the position to be taken on behalf of the (?:European )?Union (?:in|within) (?:the )?(.*?)(?: as regards| with regard to| on |,|$)",
         lambda m: f"EU sets its position in {tidy(m.group(1), 60)}"),
        (r"financial contributions to be paid by the parties to the European Development Fund",
         lambda m: "European Development Fund: contributions set"),
        (r"restrictive measures to combat the serious threats posed by certain organised actions",
         lambda m: "EU sanctions regime against hostile actions from outside the EU"),
        (r"restrictive measures (?:in view of the situation in|in view of|in respect of|against|concerning) (?:the )?(.*?)(?: and the involvement| and |,|$)",
         lambda m: f"EU sanctions decision: {sanction_target(s) or tidy(m.group(1), 60)}"),
        (r"restrictive measures", lambda m: f"EU sanctions decision: {sanction_target(s)}" if sanction_target(s) else "EU sanctions decision"),
        (r"European Peace Facility to support (?:the )?(.*?)(?: with | in |$)",
         lambda m: f"Military aid: EU backs {tidy(m.group(1), 70)}"),
        (r"Globalisation Adjustment Fund.*?application from (\w+)(?:.*?/([A-Z][\w ]+?)(?: \d|$))?",
         lambda m: f"EU fund steps in for laid-off workers in {m.group(1)}" + (f" ({m.group(2).strip()})" if m.group(2) else "")),
        (r"Solidarity Fund to provide assistance to (.*?)(?: regarding| following| in |$)",
         lambda m: f"Disaster aid: EU sends money to {tidy(m.group(1), 50)}"),
        (r"financial assistance .*?available to (.*)", lambda m: f"EU money released to {tidy(m.group(1), 60)}"),
        (r"fixing for ([\d, and]+) the fishing opportunities", lambda m: f"Fishing quotas set for {m.group(1)}"),
        (r"fishing opportunities", lambda m: "Fishing quotas adjusted"),
        (r"tariff quotas|customs tariff duties", lambda m: "Customs duties adjusted for selected imports"),
        (r"^appointing (?:the )?(.*)", lambda m: f"EU names new {tidy(m.group(1), 80)}"),
        (r"^in support of (.*)", lambda m: f"EU backs {tidy(m.group(1), 90)}"),
        (r"^(?:on )?(?:a |an |the )?(European Union .*?mission.*)", lambda m: f"EU launches {tidy(m.group(1), 90)}"),
        (r"^(?:on )?(?:the )?conclusion(?:,? on behalf of the (?:European )?Union,?)? of (?:the )?(.*)", lambda m: f"EU seals {agreement(m.group(1))}"),
        (r"^(?:on )?(?:the )?signing(?:,? on behalf of the (?:European )?Union,?)?(?: and provisional application)?(?:,? on behalf of the (?:European )?Union,?)? of (?:the )?(.*)", lambda m: f"EU signs {agreement(m.group(1))}"),
        (r"^authorising (?:the )?(?:opening of|participation in the) negotiations(?: on behalf of the (?:European )?Union)? (?:for|on|with a view to) (?:the conclusion of )?(?:an? |the )?(.*)", lambda m: f"EU opens talks on {agreement(m.group(1))}"),
        (r"^on the existence of an excessive deficit in (\w+)", lambda m: f"EU finds excessive public deficit in {m.group(1)}"),
        (r"^abrogating .*?excessive deficit in (\w+)", lambda m: f"{m.group(1)} no longer under EU excessive deficit procedure"),
    ]
    for pat, fn in rules:
        m = re.search(pat, s, re.I)
        if m:
            return fn(m)
    m = re.match(r"amending .*? as regards (?:the )?(.*)", s, re.I)
    if m:
        return "Rules rewritten: " + tidy(re.sub(r"^(?:the )?(?:setting|establishment|introduction) of (?:a |an |the )?", "", m.group(1)), 95)
    if low.startswith("amending"):
        rest = re.sub(r"^amending " + REF + r"\s*", "", s)
        rest = re.sub(r"^(?:on|concerning|establishing|laying down|relating to) (?:a |an |the )?", "", rest)
        rest = re.split(r", (?:Council )?(?:Directive|Regulation|Decision) ", rest)[0]
        return "Rules rewritten: " + tidy(rest or s, 95)
    m = re.match(r"^(?:on )?establishing (?:a |an |the )?(.*)", s, re.I)
    if m:
        return "EU creates " + lower1(tidy(m.group(1), 95))
    m = re.match(r"^laying down (.*)", s, re.I)
    if m:
        rest = tidy(m.group(1), 95)
        return ("New EU rules: " + lower1(rest[3:])) if rest.startswith("EU ") else "EU sets " + lower1(rest)
    m = re.match(r"^(?:on|concerning|relating to) (?:the |a |an )?(.*)", s, re.I)
    if m:
        return ("New EU law: " if kind_of(title) == "EU law" else "EU decides: ") + lower1(tidy(m.group(1), 95))
    return tidy(s)


SHORT_NAMES = [("United Kingdom of Great Britain and Northern Ireland", "the United Kingdom"), ("Swiss Confederation", "Switzerland"),
               ("People’s Democratic Republic of Algeria", "Algeria"), ("People's Republic of China", "China"), ("People’s Republic of China", "China"),
               ("United Mexican States", "Mexico"), ("Republic of Korea", "South Korea"), ("Government of Japan", "Japan"),
               ("Arab Republic of Egypt", "Egypt"), ("Lebanese Republic", "Lebanon"), ("Russian Federation", "Russia"),
               ("Argentine Republic", "Argentina"), ("Federative Republic of Brazil", "Brazil"), ("Islamic Republic of Pakistan", "Pakistan"),
               ("Oriental Republic of Uruguay", "Uruguay"), ("Republic of Paraguay", "Paraguay"), ("Commonwealth of Australia", "Australia"),
               ("Hashemite Kingdom of Jordan", "Jordan"), ("Common Market of the South", "Mercosur")]


def agreement(s):
    """'Agreement between the European Union and the Kingdom of Norway on X' -> 'agreement with Norway on X'."""
    for a, b in SHORT_NAMES:
        s = s.replace("the " + a, b).replace(a, b)
    s = re.sub(r"\b(?:the )?(?:Democratic |Socialist |Federal |Plurinational |Bolivarian )?(?:Kingdom|Republic|Principality|Grand Duchy|State) of (?=[A-Z])", "", s)
    s = re.sub(r",? of the (?:one|other|first|second) part,?", "", s)
    s = re.sub(r"^((?:[A-Z][\w-]* ){0,4}Agreement(?: on [A-Z]\w+)?)(?:,? in the form of an Exchange of Letters,?)? between the European Union(?: and its Member States)?(?:,? of the one part,?)? and (?:the )?(.+?)(?:,? of the other part)?(?=,| on | regarding | concerning | laying down | pursuant | amending |$)",
               lambda m: f"{m.group(1)[0].lower() + m.group(1)[1:]} with {m.group(2)}", s)
    s = re.sub(r"^((?:\w+ )?Agreement) between (?:the )?(.+?) and the European Union", lambda m: f"{m.group(1)[0].lower() + m.group(1)[1:]} with {m.group(2)}", s)
    s = re.sub(r" with (United Kingdom|Netherlands|United States|Holy See)\b", r" with the \1", s)
    return lower1(tidy(s, 100))


def short_name(s):
    """'the Republic of Korea' -> 'South Korea', 'the Kingdom of Norway' -> 'Norway'."""
    s = re.sub(r"^the ", "", s.strip())
    for a, b in SHORT_NAMES:
        s = s.replace(a, b)
    s = re.sub(r"^(?:Democratic |Socialist |Federal |Plurinational |Bolivarian |Islamic )?(?:Kingdom|Republic|Principality|Grand Duchy|State) of (?=[A-Z])", "", s)
    return ("the " + s) if s in ("United Kingdom", "Netherlands", "United States", "Philippines") else s


def lower1(s):
    words = s.split()
    proper = len(words) > 1 and words[1][:1].isupper()
    return s if not s or proper or s[:2].isupper() or s.startswith(("European", "Union", "EU ")) else s[0].lower() + s[1:]


# ---------------------------------------------------------------- 3. sections
def classify(title, codes, cfg):
    secs = {s["id"]: s for s in cfg["sections"]}
    hits = set()
    for c in codes:
        for s in cfg["sections"]:
            if any(c.startswith(x) for x in s["codes"]):
                hits.add(s["id"])
    if not hits:
        low = subject_of(title).lower()
        for s in cfg["sections"]:
            if any(k.lower() in low for k in s["keywords"]):
                hits.add(s["id"])
    if not hits:
        return None, []
    ordered = [p for p in cfg["priority"] if p in hits]
    # a few words leave no doubt about the subject, whatever the codes say
    low = subject_of(title).lower()
    if any(k in low for k in ("medicinal product", "pharmaceutical", "medical device", "tobacco", "cosmetic product")) and "health" in secs:
        return "health", ["health"] + [p for p in ordered if p != "health"]
    # if the title clearly names a section, prefer it
    low = subject_of(title).lower()
    for p in ordered:
        if any(k.lower() in low for k in secs[p]["keywords"]):
            return p, ordered
    return ordered[0], ordered


# ---------------------------------------------------------------- front-page headlines (no AI)
# The lead story of the day (Security & Defence, Migration, Trade) gets a proper newspaper headline
# and a short explanation. These templates only state what the official title says, plus short,
# stable background facts about some countries.
CONTEXT = {
    "Mauritania": "Mauritania borders Mali, where armed jihadist groups are active.",
    "Nigeria": "Nigeria is fighting armed jihadist groups in its north-east.",
    "Togo": "Jihadist violence from the Sahel has been spreading towards coastal West Africa.",
    "Togolese": "Jihadist violence from the Sahel has been spreading towards coastal West Africa.",
    "Benin": "Jihadist violence from the Sahel has been spreading towards coastal West Africa.",
    "Beninese": "Jihadist violence from the Sahel has been spreading towards coastal West Africa.",
    "Ivoire": "Jihadist violence from the Sahel has been spreading towards coastal West Africa.",
    "Moldova": "Moldova, an EU candidate country, borders Ukraine.",
    "Lebanon": "Lebanon borders Israel and Syria.",
    "Lebanese": "Lebanon borders Israel and Syria.",
    "Libya": "Libya has been split between rival governments for over a decade.",
    "Belarus": "Belarus let Russia use its territory to invade Ukraine in 2022.",
    "Congo": "Eastern Congo has seen heavy fighting involving the M23 armed group.",
}
LEAD_FIXED = [  # (pattern in the official subject, headline, explanation)
    (r"agile and rapid defence innovation", "EU launches AGILE to fast-track new defence technology",
     "A new EU programme is meant to get innovative defence products from the lab to the armed forces faster."),
    (r"Defence readiness and facilitating defence investments", "EU cuts red tape to speed up defence investment",
     "Parliament and governments changed several EU rules at once so that money can flow to defence projects more quickly."),
    (r"permit-granting processes for defence readiness", "EU fast-tracks permits for defence projects",
     "A new law shortens the paperwork for building factories, depots and other defence projects."),
    (r"intra-EU transfers of defence-related products", "EU makes it easier to move military equipment between its countries",
     "Simpler rules for sending defence products from one EU country to another."),
    (r"Security Action for Europe", "EU creates SAFE: €150 billion in loans to rearm Europe",
     "The EU will borrow on the markets and lend to member states that buy defence equipment together."),
    (r"European Defence Industry Programme", "EU launches a programme to boost Europe's arms industry",
     "Money and rules meant to help European companies produce more weapons and ammunition, faster."),
    (r"Ukraine Support Loan", "EU agrees a new support loan for Ukraine",
     "A group of EU countries set up a loan to keep Ukraine's state running and defended."),
    (r"Ukraine Facility", "EU changes the rules of its Ukraine aid fund",
     "Changes to the Ukraine Facility, the EU fund that pays for Ukraine's recovery and reforms."),
    (r"Space Threat Response Architecture", "EU sets up a system to respond to threats in space",
     "A framework for how the EU reacts when its satellites or space services are threatened."),
    (r"return of third-country nationals", "EU agrees one system to send back people with no right to stay",
     "A new EU law replaces 27 different national approaches with common rules for returning non-EU citizens who are staying illegally."),
    (r"safe countries of origin", "EU agrees a common list of 'safe countries' for asylum claims",
     "Asylum requests from people coming from countries on the list can be handled faster."),
    (r"safe third country", "EU rewrites the 'safe third country' rule for asylum",
     "The rule decides when an asylum seeker can be sent to another country outside the EU to have their claim examined."),
    (r"Talent Pool", "EU creates a Talent Pool to recruit workers from outside Europe",
     "An EU-wide platform to match employers with job seekers from non-EU countries."),
    (r"combatting corruption", "EU agrees common rules to fight corruption",
     "The same definitions and minimum penalties for corruption offences across the EU."),
    (r"suspension mechanism", "EU makes it easier to suspend visa-free travel",
     "New grounds for suspending visa-free travel for countries whose citizens can visit the EU without a visa."),
    (r"advance passenger information", "Airlines will have to share passenger data with border authorities",
     "Passenger details collected before flights will be sent to border and police authorities."),
    (r"victims of crime", "EU strengthens the rights of victims of crime",
     "Updated minimum standards for the support and protection of crime victims."),
    (r"Europol", "EU gives Europol a bigger role against migrant smuggling",
     "More support from the EU police agency for national police forces."),
    (r"identity cards", "EU tightens the security of ID cards",
     "Common security standards for national identity cards and residence documents."),
    (r"transfer of proceedings in criminal matters", "EU countries will be able to hand criminal cases to each other",
     "Rules for moving a prosecution to the EU country best placed to handle it."),
    (r"Customs Authority", "EU creates its own customs authority to police imports",
     "A single EU customs authority and a shared data hub will oversee the goods entering Europe, from container ships to small online parcels."),
    (r"overcapacity on the Union steel market", "EU shields its steel industry from cheap imports",
     "New limits on steel imports, as global overproduction pushes cheap steel onto the European market."),
    (r"safeguard clauses of the EU-Mercosur", "EU sets an emergency brake for imports under the Mercosur deal",
     "The rules for pausing tariff cuts if imports from South America hurt European producers."),
    (r"forced labour", "EU bans products made with forced labour",
     "Goods made with forced labour will be barred from the EU market, wherever they come from."),
    (r"generalised scheme of tariff preferences", "EU renews its trade perks for developing countries",
     "Lower tariffs for poorer countries' exports, tied to respect for human and labour rights."),
    (r"Growth Facility for the Republic of Moldova", "EU launches a reform and growth fund for Moldova",
     "EU money for Moldova, an EU candidate country, paid out as it carries out reforms."),
    # other sections: big laws that deserve the front page
    (r"Union code relating to medicinal products", "EU rewrites its medicines rulebook, replacing laws from 2001",
     "A new EU code replaces the 2001 rules on how medicines for human use are approved, made and sold in Europe."),
    (r"authorisation and supervision of medicinal products", "EU redraws how new medicines are approved",
     "New EU procedures for approving and supervising medicines, and new rules for the European Medicines Agency."),
    (r"enforcement of passenger rights", "EU gives more teeth to passenger rights on planes, trains, buses and ships",
     "Five EU laws are changed so that passengers' rights to help and compensation are better enforced in every country."),
    (r"compensation and assistance to passengers", "EU rewrites the rules on compensation for cancelled and delayed flights",
     "Changes to the 2004 law that sets what airlines owe passengers when a flight is cancelled, delayed or overbooked."),
    (r"charges for heavy-duty vehicles based on their CO2", "Lorry tolls will depend on how much CO2 trucks emit",
     "Road charges for heavy goods vehicles will vary with their CO2 emissions, under changes to the EU road-charging law."),
    (r"exposure to carcinogens", "EU tightens protection of workers from cancer-causing substances",
     "Updated EU rules on exposure at work to substances that can cause cancer, damage genes or harm fertility."),
    (r"market stability reserve for buildings, road transport", "EU sets a safety valve for the new carbon price on heating and fuel",
     "Rules for the reserve that steadies the price of emission allowances in the new carbon market for buildings and road transport."),
    (r"declaration of the posting of workers", "EU creates one online portal to declare workers sent abroad",
     "Companies posting staff to another EU country will declare them through a single EU interface."),
    (r"coordination of social security systems", "EU updates social security rules for people who work in another country",
     "Changes to how EU countries coordinate benefits such as pensions, health cover and unemployment pay for people who move."),
    (r"trade-liberalisation measures applicable to certain products originating in the Republic of Armenia",
     "EU opens its market further to products from Armenia", "Temporary trade measures for certain products from Armenia."),
    (r"number-independent interpersonal communications", "EU lets messaging services keep detecting child sexual abuse",
     "A temporary exception to EU privacy rules allows messaging and email services to detect child sexual abuse online."),
    (r"implementation of harmonised rules on artificial intelligence", "EU simplifies how its AI Act will be applied",
     "Changes to the AI Act and related laws to simplify how the rules on artificial intelligence are put into practice."),
    (r"end-of-life vehicles", "EU sets rules to make cars easier to recycle",
     "New requirements for car design and for handling vehicles when they are scrapped."),
    (r"export of mixed municipal waste", "EU changes its rules on exporting household rubbish",
     "Changes to the ban on exporting mixed municipal waste outside the EU for recovery."),
    (r"position of farmers in the food supply chain", "EU strengthens farmers' hand in the food supply chain",
     "Changes to EU farm rules meant to give farmers more weight when they sell to buyers."),
    (r"customs duties on imports of certain goods originating in the United States", "EU adjusts tariffs on American goods",
     "Changes to customs duties on certain goods from the United States, and new tariff quotas."),
    (r"new genomic techniques", "EU sets rules for gene-edited plants",
     "New rules for plants obtained with new genomic techniques and the food and products made from them."),
    (r"screening of foreign investments", "EU overhauls how it screens foreign investments",
     "A new law replaces the 2019 rules on checking foreign investments in Europe for security risks."),
    (r"welfare of dogs and cats", "EU sets common rules for the welfare of dogs and cats",
     "EU-wide welfare standards for dogs and cats that are bred and sold, and rules to trace them."),
    (r"railway infrastructure capacity", "EU reorganises how train paths are shared out across Europe",
     "New rules on how rail network capacity is allocated to train operators."),
    (r"protection of travellers more effective", "EU strengthens protection for package holiday travellers",
     "Changes to the package travel law to make travellers' protection more effective."),
    (r"harmonising certain aspects of insolvency law", "EU brings national bankruptcy rules closer together",
     "Common EU rules on some aspects of insolvency proceedings."),
    (r"scope of deposit protection", "EU updates the protection of bank savings",
     "Changes to the scope of deposit protection and to how deposit guarantee funds can be used."),
    (r"intermediate climate target for 2040", "EU writes its 2040 climate target into law",
     "An intermediate climate target for 2040 is added to the European Climate Law."),
    (r"greenhouse gas emissions accounting of transport services", "EU sets one method to count the emissions of a journey",
     "A common way to calculate the greenhouse gas emissions of transport services for passengers and goods."),
]


LEAD_MINOR = (r"posting of workers|Armenia|insolvency|railway infrastructure|accounting of transport|municipal waste"
              r"|intra-EU transfers")


def context_for(text):
    return next((v for k, v in CONTEXT.items() if k in text), "")


def lead_text(d):
    """(headline, explanation) for the front page, or (None, None) when no template fits."""
    s = subject_of(d["title"])
    for pat, hl, why in LEAD_FIXED:
        if re.search(pat, s, re.I) or re.search(pat, d["title"], re.I):
            # hand-written headline: preferred for the front page, unless the subject is a technical one
            d["lead_pri"] = 1 if re.search(LEAD_MINOR, pat) else 2
            return hl, why
    if d["section"] not in ("defence", "justice", "world") or d["kind"] == "Foreign policy update":
        return None, None
    m = re.search(r"European Peace Facility (?:to support|to strengthen the capacities of|for the supply to) (?:the )?(.*?)(?: with | in the | through |,|$)", s)
    if m:
        who = m.group(1).strip()
        c = re.search(r"(?:Armed Forces|Army|Navy) of (?:the )?(?:Republic of |Islamic Republic of |Federal Republic of )?(.+)", who)
        if c:
            name = c.group(1).strip()
            name = "the " + name if name in ("Philippines", "Democratic Republic of the Congo") else name
            who_txt = f"{name}'" + ("" if name.endswith("s") else "s") + " armed forces"
        else:
            who_txt = "the " + re.sub(r"Armed Forces", "armed forces", who)
        return (f"New EU military aid for {who_txt}",
                ("EU governments approved a new package under the European Peace Facility, the EU fund that pays for "
                 "equipment and training for partner armies. " + context_for(who)).strip())
    if "restrictive measures" in s:
        who = next((w for k, w in SANCTION_TARGETS if k.lower() in s.lower()), None)
        if who:
            return (f"EU adopts a new sanctions decision on {who}",
                    ("EU sanctions usually mean asset freezes and travel bans for the people and companies listed, and "
                     "sometimes trade bans. " + context_for(s)).strip())
    m = re.search(r"Special Representative for (?:the )?(.*?)(?:,|$)", s)
    if m and re.match(r"appointing", s, re.I):
        topic = tidy(m.group(1), 60)
        topic = "human rights" if topic.lower() == "human rights" else ("the " + topic if "for the " in m.group(0) else topic)
        return (f"EU names a new special envoy for {topic}",
                "EU Special Representatives speak for the EU in a region or on a theme, and report to the EU's foreign policy chief.")
    m = re.search(r"(European Union [^,(]*?(?:Mission|mission|Operation|operation)) in (?:the )?([A-Z][\w ]+?)(?: \(([^)]+)\))?\s*$", s)
    if m and not re.match(r"amending|extending", s, re.I):
        return (f"EU sends a new mission to {m.group(2)}",
                f"EU governments set up {m.group(3) or 'a new EU mission'}. The official text sets out its mandate, staff and budget. "
                + context_for(m.group(2)))
    m = re.search(r"macro-financial assistance to (?:the )?(.*?)(?:,|$)", s)
    if m:
        name = re.sub(r"^(?:Hashemite Kingdom of |Arab Republic of |Republic of )", "", m.group(1))
        return (f"EU lends money to {name}",
                "Macro-financial assistance: EU loans to a partner country in financial difficulty, paid out in stages as it carries out agreed reforms.")
    return None, None


def topic_of(headline, title, cfg):
    """Photo topic of a decision (config.json > photo_topics): the headline is checked first, then the full title."""
    for text in (headline, headline + " | " + subject_of(title)):
        for t in cfg.get("photo_topics", []):
            if re.search(t["match"], text, re.I):
                return t["id"]
    return None


# ---------------------------------------------------------------- 4. AI (optional)
def ai_enrich(d, cfg):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        return None
    sections = ", ".join(f'{s["id"]} ({s["name"]})' for s in cfg["sections"])
    prompt = f"""You write for "The Follow-Through", a news site that tracks whether EU decisions deliver.
Official title of an EU decision: {d['title']}

Reply with JSON only:
{{"headline": "catchy but accurate newspaper headline, max 12 words, no clickbait",
 "summary": "2 short sentences in plain English: what it does and who it affects",
 "section": "one id from: {sections}"}}"""
    body = json.dumps({"model": "claude-haiku-5-5", "max_tokens": 400,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    try:
        r = http_json("https://api.anthropic.com/v1/messages", data=body, tries=2, headers={
            "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
        txt = r["content"][0]["text"]
        return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
    except Exception as e:
        print("  (AI skipped:", e, ")")
        return None


# ---------------------------------------------------------------- 5. targets (Eurostat)
def eurostat(dataset, **params):
    params["format"] = "JSON"
    d = http_json(EUROSTAT + dataset + "?" + urllib.parse.urlencode(params))
    years = list(d["dimension"]["time"]["category"]["index"])
    var = next((k for k, s in zip(d["id"], d["size"]) if s > 1 and k != "time"), None)
    codes = list(d["dimension"][var]["category"]["index"]) if var else ["_"]
    n = len(years)
    return {c: {int(y): round(d["value"][str(i * n + j)], 2) for j, y in enumerate(years) if str(i * n + j) in d["value"]}
            for i, c in enumerate(codes)}


EU27_GEO = ["BE", "BG", "CZ", "DK", "DE", "EE", "IE", "EL", "ES", "FR", "HR", "IT", "CY", "LV", "LT", "LU",
        "HU", "MT", "NL", "AT", "PL", "PT", "RO", "SI", "SK", "FI", "SE"]


def eurostat_cube(dataset, **params):
    """Raw Eurostat query returning {(code of each dimension...): value}, for multi-dimension needs."""
    q = urllib.parse.urlencode({**params, "format": "JSON"}, doseq=True)
    d = http_json(EUROSTAT + dataset + "?" + q)
    cats = [list(d["dimension"][k]["category"]["index"]) for k in d["id"]]
    out = {}
    for k, v in d["value"].items():
        i, idx = int(k), []
        for s in reversed(d["size"]):
            idx.append(i % s)
            i //= s
        out[tuple(c[j] for c, j in zip(cats, reversed(idx)))] = v
    return d["id"], out


def organic_share():
    """Eurostat stopped publishing the EU total after 2020, so we rebuild it from the 27 countries:
    organic hectares / farmland hectares (farmland = organic ha / organic share). A country missing
    a year keeps its latest known figures."""
    ids, cube = eurostat_cube("org_cropar", geo=EU27_GEO, crops="UAAXK0000", agprdmet="TOTAL", unit=["HA", "PC_UAA"])
    gi, ui, ti = ids.index("geo"), ids.index("unit"), ids.index("time")
    data = {}
    for key, v in cube.items():
        data.setdefault(key[gi], {}).setdefault(int(key[ti]), {})[key[ui]] = v
    years = sorted({y for g in data.values() for y in g})
    out, last = {}, {}
    for y in years:
        for g in EU27_GEO:
            row = data.get(g, {}).get(y, {})
            if row.get("HA") and row.get("PC_UAA"):
                last[g] = (row["HA"], row["HA"] * 100 / row["PC_UAA"])
        fresh = sum(1 for g in EU27_GEO if data.get(g, {}).get(y, {}).get("HA"))
        if len(last) == 27 and fresh >= 24:   # only years most countries have reported
            out[y] = round(sum(a for a, _ in last.values()) / sum(b for _, b in last.values()) * 100, 2)
    return out


def pace(series, start, target, target_year):
    ys = sorted(series)
    ly = ys[-1]
    done = series[ly] - start
    need = target - start
    first = ly - 10 if ly - 10 in series else min(y for y in ys if y >= ly - 10)
    real_rate = (series[ly] - series[first]) / max(1, ly - first)
    need_rate = (target - series[ly]) / max(1, target_year - ly)
    return {"progress": round(max(0, min(1, done / need)) * 100), "last_year": ly,
            "real_rate": round(real_rate, 3), "need_rate": round(need_rate, 3)}


def target_data(cfg_targets):
    """Fetch the Eurostat series of every target in config.json and work out progress and pace."""
    out = {}
    for t in cfg_targets:
        spec = t["data"]
        try:
            sectors = None
            if spec.get("calc") == "ghg_net":
                gge = eurostat("env_air_gge", geo="EU27_2020", unit="MIO_T", airpol="GHG")
                series = {y: round(v + gge["CRF1D1A"].get(y, 0), 1) for y, v in gge["TOTXMEMO"].items()}
                sectors = {name: gge[c] for c, name in (("CRF1A1", "Power plants"), ("CRF1A3", "Transport"), ("CRF1A4", "Buildings"),
                                                         ("CRF2", "Industry"), ("CRF3", "Farming"), ("CRF5", "Waste")) if c in gge}
                source = "Eurostat env_air_gge"
            elif spec.get("calc") == "childcare":   # share of under-3s in formal childcare = 100% minus those with 0 hours
                none = next(iter(eurostat("ilc_caindformal", geo="EU27_2020", age="Y_LT3", duration="H0", unit="PC").values()))
                series, source = {y: round(100 - v, 1) for y, v in none.items()}, "Eurostat ilc_caindformal"
            elif spec.get("calc") == "organic":
                series, source = organic_share(), "Eurostat org_cropar (EU total computed from the 27 countries)"
            else:
                series = next(iter(eurostat(spec["dataset"], geo="EU27_2020", **spec["filters"]).values()))
                source = "Eurostat " + spec["dataset"]
            scale = spec.get("scale", 1)
            series = {y: round(v * scale, 3) for y, v in series.items()}
            start = series[t["start_year"]]
            if "goal_change" in t:
                goal = start * (1 + t["goal_change"] / 100)
            elif "goal_delta" in t:
                goal = start + t["goal_delta"]
            else:
                goal = t["goal"]
            later = t.get("later", [])
            if t["id"] == "ghg2030":
                later = [{"year": 2040, "value": round(start * 0.10, 1), "label": "−90% (2040)"},
                         {"year": 2050, "value": 0, "label": "Net zero (2050)"}]
            out[t["id"]] = {"source": source, "series": series, "start": start, "goal": round(goal, 3),
                            "goal_year": 2030, "later": later, **pace(series, start, goal, 2030),
                            **({"sectors": sectors} if sectors else {})}
        except Exception as e:   # one broken dataset must not stop the daily update
            print(f"  target {t['id']} skipped: {e}")
    return out


# ---------------------------------------------------------------- climate: one chart per part of the economy
# The overall emissions goal is the same for every climate decision. Most of them act on one part of the
# economy, which has its own EU target (or, when it has none, its own trend). Each view is shaped like a target.
CLIMATE_VIEWS = [
    # id, title, label, sources (airpol, src_crf), start year, goal change % (None = no EU target for this part alone), basis
    ("ets1", "Cut emissions from power plants and heavy industry by 62% by 2030",
     "Emissions from power plants and heavy industry, the sectors in the EU carbon market (national inventories)",
     [("GHG", "CRF1A1"), ("GHG", "CRF1A2"), ("GHG", "CRF2")], 2005, -62, "EU Emissions Trading System, Directive 2003/87/EC as amended by Directive (EU) 2023/959"),
    ("ets2", "Cut emissions from heating and road fuels by 42% by 2030",
     "Emissions from heating buildings and from road transport, the sectors of the new carbon price (ETS2)",
     [("GHG", "CRF1A4"), ("GHG", "CRF1A3B")], 2005, -42, "ETS2, Directive (EU) 2023/959"),
    ("esr", "Cut emissions from transport, buildings, farming and waste by 40% by 2030",
     "Emissions from transport, buildings, farming and waste (the sectors shared out among EU countries)",
     [("GHG", "CRF1A3"), ("GHG", "CRF1A4"), ("GHG", "CRF3"), ("GHG", "CRF5")], 2005, -40, "Effort Sharing Regulation (EU) 2018/842 as amended by Regulation (EU) 2023/857"),
    ("lulucf", "Make forests and land absorb 310 million tonnes of CO₂ a year by 2030",
     "CO₂ absorbed each year by EU forests and land, minus what they release",
     [("GHG", "CRF4")], 2020, None, "LULUCF Regulation (EU) 2018/841 as amended by Regulation (EU) 2023/839"),
    ("road", "Emissions from road transport", "Emissions from cars, vans, lorries and buses on EU roads",
     [("GHG", "CRF1A3B")], 1990, None, None),
    ("aviation", "Emissions from aviation", "Emissions from flights within the EU and flights leaving it",
     [("GHG", "CRF1A3A"), ("GHG", "CRF1D1A")], 1990, None, None),
    ("shipping", "Emissions from shipping", "Emissions from ships on EU routes and ships leaving EU ports",
     [("GHG", "CRF1A3D"), ("GHG", "CRF1D1B")], 1990, None, None),
    ("methane", "Methane emissions", "EU methane emissions, in CO₂ equivalent",
     [("CH4_CO2E", "TOTXMEMO")], 1990, None, None),
    ("fgas", "Emissions of fluorinated gases", "EU emissions of fluorinated gases (HFCs, PFCs, SF₆, NF₃), in CO₂ equivalent",
     [("HFC_CO2E", "TOTXMEMO"), ("PFC_CO2E", "TOTXMEMO"), ("HFC_PFC_NSP_CO2E", "TOTXMEMO"), ("SF6_CO2E", "TOTXMEMO"), ("NF3_CO2E", "TOTXMEMO")], 1990, None, None),
]
# which part of the economy a climate decision acts on: first match in its title wins, the rest keep the overall chart
VIEW_RULES = [("cars", r"2019/631|passenger cars|light commercial vehicles"),
              ("road", r"heavy-duty|2019/1242|alternative fuels infrastructure|transport services"),
              ("aviation", r"aviation|CORSIA|aircraft"),
              ("shipping", r"maritime|2015/757|waterborne|ships?\b"),
              ("methane", r"methane"),
              ("fgas", r"fluorinated"),
              ("lulucf", r"2018/841|land use|carbon removals|permanent carbon"),
              ("ets2", r"buildings, road transport|additional sectors|Social Climate Fund"),
              ("esr", r"2018/842|effort sharing"),
              ("ets1", r"2015/1814|2003/87|carbon border|2023/956|industrial emissions|industrial installations|2010/75")]


SHORT = {"ets1": "Power & industry \u221262% by 2030", "ets2": "Heating & road fuels \u221242% by 2030",
         "esr": "Transport, buildings, farming, waste \u221240% by 2030", "lulucf": "Land absorbs 310 Mt CO\u2082 by 2030",
         "road": "Road transport emissions", "aviation": "Aviation emissions", "shipping": "Shipping emissions",
         "methane": "Methane emissions", "fgas": "Fluorinated gas emissions"}


def climate_views():
    ids, cube = eurostat_cube("env_air_gge", geo="EU27_2020", unit="MIO_T",
                              airpol=sorted({a for v in CLIMATE_VIEWS for a, _ in v[3]}),
                              src_crf=sorted({c for v in CLIMATE_VIEWS for _, c in v[3]}))
    ai, si, ti = ids.index("airpol"), ids.index("src_crf"), ids.index("time")
    out = {}
    for vid, title, label, parts, start_year, change, basis in CLIMATE_VIEWS:
        years = None
        for a, c in parts:   # a year counts only when every part of the view has a figure
            ys = {int(k[ti]) for k in cube if k[ai] == a and k[si] == c}
            years = ys if years is None else years & ys
        series = {y: round(sum(v for k, v in cube.items() if int(k[ti]) == y and (k[ai], k[si]) in parts), 1) for y in sorted(years or [])}
        if not series:
            continue
        if vid == "lulucf":   # inventories count absorbed CO2 as negative emissions: show it as tonnes absorbed
            series = {y: -v for y, v in series.items()}
        v = {"id": vid, "title": title, "short": SHORT[vid], "label": label, "unit": "Mt CO₂e" if vid != "lulucf" else "Mt CO₂",
             "decimals": 0, "source": "Eurostat env_air_gge", "series": series, "start": series[start_year], "start_year": start_year,
             "goal_year": 2030, "later": [], "basis": basis, "parent": "ghg2030"}
        if vid == "lulucf":
            v.update(goal=310.0, display="value")
        elif change is not None:
            v.update(goal=round(series[start_year] * (1 + change / 100), 1), display="change")
        else:
            v.update(goal=None, display="change")
        out[vid] = v
    # new cars: average CO2 per km under the current test (WLTP), counted from 2021 when the test changed
    cars = {y: x for y, x in next(iter(eurostat("sdg_13_31", geo="EU27_2020").values())).items() if y >= 2021}
    if cars:
        out["cars"] = {"id": "cars", "short": "New cars \u221255% CO\u2082 by 2030", "title": "Cut CO₂ from new cars by 55% by 2030, to zero by 2035",
                       "label": "Average CO₂ emitted per km by new cars sold in the EU (WLTP test)", "unit": "g/km", "decimals": 1,
                       "source": "Eurostat sdg_13_31", "series": cars, "start": cars[2021], "start_year": 2021, "goal": 49.5,
                       "goal_year": 2030, "later": [{"year": 2035, "value": 0, "label": "Zero (2035)"}], "display": "value",
                       "basis": "CO₂ standards for cars, Regulation (EU) 2019/631 as amended by Regulation (EU) 2023/851", "parent": "ghg2030"}
    for v in out.values():
        if v["goal"] is not None:
            v.update(pace(v["series"], v["start"], v["goal"], 2030))
        else:   # no target: just the trend over the last decade
            ys = sorted(v["series"]); ly = ys[-1]; first = max(y for y in ys if y <= ly - 10) if ys[0] <= ly - 10 else ys[0]
            v.update(progress=None, last_year=ly, real_rate=round((v["series"][ly] - v["series"][first]) / max(1, ly - first), 3), need_rate=None)
    return out


def view_for(d):
    if not d.get("targets") or d["targets"][0] != "ghg2030":
        return None
    title = subject_of(d["title"])
    return next((vid for vid, rx in VIEW_RULES if re.search(rx, title, re.I)), None)


# ---------------------------------------------------------------- coming up (European Parliament open data)
EP_API = "https://data.europarl.europa.eu/api/v2/procedures"
# the five steps a law goes through after the Commission proposes it (ordinary legislative procedure)
STAGES = ["Proposed by the Commission", "In committee at the Parliament", "Parliament has voted its position",
          "Negotiating with EU governments", "Deal reached, final votes to come"]
STAGE_OF = {"REFERRAL": 0, "COMMITTEE_TABLING_AMENDMENT": 1, "COMMITTEE_ADOPTING_OPINION": 1, "COMMITTEE_TABLING_OPINION": 1,
            "COMMITTEE_ADOPTING_REPORT": 1, "COMMITTEE_TABLING_REPORT": 1, "TABLING_PLENARY": 1, "PLENARY_DEBATE": 1,
            "PLENARY_VOTE": 2, "PLENARY_ADOPT_POSITION": 2, "PLENARY_AMEND": 2, "PLENARY_AMEND_PROPOSAL": 2,
            "PLENARY_REFER_COMMITTEE_INTERINSTITUTIONAL_NEGOTIATIONS": 3, "PLENARY_ENDORSE_COMMITTEE_INTERINSTITUTIONAL_NEGOTIATIONS": 3,
            "INTERINSTITUTIONAL_NEGOTIATION": 3, "COMMITTEE_APPROVE_PROVISIONAL_AGREEMENT": 4, "PLENARY_AMEND_COUNCIL_POSITION": 4}


# lead committee of the European Parliament -> our section
COMMITTEE_SECTION = {"ENVI": "climate", "ITRE": "digital", "ECON": "economy", "BUDG": "economy", "CONT": "economy",
                     "JURI": "justice", "LIBE": "justice", "AFCO": "justice", "PETI": "justice", "IMCO": "health", "SANT": "health",
                     "TRAN": "transport", "AGRI": "farming", "PECH": "farming", "EMPL": "social", "REGI": "social",
                     "CULT": "social", "FEMM": "social", "AFET": "world", "INTA": "world", "DEVE": "world", "DROI": "world",
                     "SEDE": "defence"}


def tail(v):
    """last part of an EP code like 'def/ep-activities/PLENARY_VOTE' (some fields come as lists)."""
    v = v[0] if isinstance(v, list) and v else v
    return str(v or "").rsplit("/", 1)[-1]


def ep_json(url):
    return http_json(url, headers={"Accept": "application/ld+json", "User-Agent": "TheFollowThrough/0.3 (EU decisions tracker)"}, tries=3)


def parse_procedure(p, cfg):
    """One EP procedure -> a 'coming up' item, or None if it is already law, empty or stalled."""
    pid = p.get("process_id")
    events = sorted((str(a.get("activity_date", "")), tail(a.get("had_activity_type"))) for a in p.get("consists_of", []))
    kinds = {k for _, k in events}
    if kinds & {"SIGNATURE", "PUBLICATION_OFFICIAL_JOURNAL"} or not events:
        return None   # already law (it shows up in the decisions) or nothing happened yet
    title = (p.get("process_title") or {}).get("en")
    if not title:
        return None
    stage = max((STAGE_OF.get(k, 0) for _, k in events), default=0)
    last = events[-1][0]
    if stage < 4 and last < (TODAY - timedelta(days=730)).isoformat():
        return None   # stalled for two years
    nxt = sorted(str(a.get("activity_date", "")) for a in p.get("was_scheduled_in", [])
                 if str(a.get("activity_date", "")) >= TODAY.isoformat() and tail(a.get("had_activity_type")) == "PLENARY_VOTE")
    ref = p.get("label", pid)
    lead = [tail(x.get("participation_in_name_of")) for x in p.get("had_participation", [])
            if tail(x.get("participation_role")) == "RAPPORTEUR" and x.get("participation_in_name_of")]
    section = next((COMMITTEE_SECTION[c] for c in lead if c in COMMITTEE_SECTION), None) or classify(title, [], cfg)[0]
    hl = headline(title)
    return {"id": pid, "ref": ref, "title": title, "headline": hl, "section": section,
            "stage": stage, "stage_label": STAGES[stage], "started": events[0][0], "last": last,
            "next_vote": nxt[0] if nxt else None, "topic": topic_of(hl, title, cfg),
            "url": f"https://oeil.secure.europarl.europa.eu/oeil/en/procedure-file?reference={urllib.parse.quote(ref)}"}


def fetch_coming_up(cfg, first_year):
    """Laws still being negotiated (ordinary legislative procedure, not yet signed), with their stage and next vote."""
    out, seen = [], set()
    for year in range(first_year, TODAY.year + 1):
        ids = [x["process_id"] for x in ep_json(f"{EP_API}?process-type=COD&year={year}&format=application%2Fld%2Bjson&limit=500")["data"]]
        for pid in ids:
            if pid in seen:
                continue
            seen.add(pid)
            try:
                item = parse_procedure(ep_json(f"{EP_API}/{pid}?format=application%2Fld%2Bjson&language=en")["data"][0], cfg)
            except Exception as e:
                print("  skipped", pid, e)
                item = None
            if item:
                out.append(item)
            time.sleep(0.35)   # the Parliament's API limits the request rate
    out.sort(key=lambda x: (x["next_vote"] is None, x["next_vote"] or "", -x["stage"], x["last"]))
    return out


def targets_for(d, cfg, available):
    """Goals a decision feeds into: same section + a keyword in the title, best match first.
    Returns (goal ids, the keyword that made the link, shown to readers as "why this goal")."""
    if d["kind"].startswith("Foreign policy"):
        return [], None   # sanctions, missions and military aid are not tools for these targets
    low = subject_of(d["title"])
    if cfg.get("goal_skip") and re.search(cfg["goal_skip"], low, re.I):
        return [], None   # mandates to negotiate and positions in international bodies do not move these figures
    hits = []
    for i, t in enumerate(cfg["targets"]):
        # keywords are regular expressions, matched at the start of a word ("waste" must not match "wastewater")
        found = [m.group(0) for m in (re.search(r"\b" + k, low, re.I) for k in t["keywords"]) if m]
        if found and d["section"] == t["section"] and t["id"] in available:
            hits.append((-len(found), i, t["id"], found[0]))
    hits.sort()
    return [h[2] for h in hits], (hits[0][3] if hits else None)


# ---------------------------------------------------------------- 5. what happened next (countries, repeal, official summary)
EU27 = {"AUT": "AT", "BEL": "BE", "BGR": "BG", "HRV": "HR", "CYP": "CY", "CZE": "CZ", "DNK": "DK", "EST": "EE", "FIN": "FI",
        "FRA": "FR", "DEU": "DE", "GRC": "EL", "HUN": "HU", "IRL": "IE", "ITA": "IT", "LVA": "LV", "LTU": "LT", "LUX": "LU",
        "MLT": "MT", "NLD": "NL", "POL": "PL", "PRT": "PT", "ROU": "RO", "SVK": "SK", "SVN": "SI", "ESP": "ES", "SWE": "SE"}
COUNTRY_NAME = {"Austria": "AT", "Belgium": "BE", "Bulgaria": "BG", "Croatia": "HR", "Cyprus": "CY", "Czechia": "CZ",
                "Czech Republic": "CZ", "Denmark": "DK", "Estonia": "EE", "Finland": "FI", "France": "FR", "Germany": "DE",
                "Greece": "EL", "Hungary": "HU", "Ireland": "IE", "Italy": "IT", "Latvia": "LV", "Lithuania": "LT",
                "Luxembourg": "LU", "Malta": "MT", "Netherlands": "NL", "Poland": "PL", "Portugal": "PT", "Romania": "RO",
                "Slovakia": "SK", "Slovenia": "SI", "Spain": "ES", "Sweden": "SE"}
INFR_API = "https://ec.europa.eu/implementing-eu-law/search-infringement-decisions/api/infringements"


def _values(celexes):
    return " ".join(f'"{c}"^^xsd:string' for c in celexes)


def national_measures(celexes):
    """Directives only: which countries have notified national laws, and whether they declared them complete."""
    q = f"""SELECT ?parent ?c ?decl (COUNT(?n) AS ?k) (MAX(?nd) AS ?last) WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent .
  ?n cdm:measure_national_implementing_implements_resource_legal ?p ; cdm:measure_national_implementing_implemented_by_country ?c .
  OPTIONAL {{ ?n cdm:measure_national_implementing_declaration_transposition_member-state ?decl }}
  OPTIONAL {{ ?n cdm:work_date_document ?nd }}
}} GROUP BY ?parent ?c ?decl"""
    return sparql(q)


def transposition_dates(celexes):
    q = f"""SELECT ?parent (MIN(?t) AS ?due) WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent ; cdm:directive_date_transposition ?t .
  FILTER(STR(?t) > "1950")   # EUR-Lex uses 1001-01-01 for "no date"
}} GROUP BY ?parent"""
    return {r["parent"]: r["due"][:10] for r in sparql(q)}


def validity(celexes):
    """Whether each act is still in force and, if not, which act repealed it."""
    q = f"""SELECT ?parent ?inforce ?eov ?rep ?rdate ?rtitle WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent .
  OPTIONAL {{ ?p cdm:resource_legal_in-force ?inforce }}
  OPTIONAL {{ ?p cdm:resource_legal_date_end-of-validity ?eov }}
  OPTIONAL {{ ?w cdm:resource_legal_repeals_resource_legal ?p ; cdm:resource_legal_id_celex ?rep ; cdm:work_date_document ?rdate .
             FILTER(!CONTAINS(?rep, "("))
             OPTIONAL {{ ?re cdm:expression_belongs_to_work ?w ; cdm:expression_title ?rtitle ; cdm:expression_uses_language {ENG} }} }}
}}"""
    return sparql(q)


def eu_summaries(celexes):
    """The EU's own plain-language summaries ("Summaries of EU legislation"), where one exists."""
    q = f"""SELECT ?parent ?sid ?t ?m WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent .
  ?s cdm:summary_legislation_eu_summarizes_resource_legal ?p ; cdm:summary_legislation_eu_id_legissum ?sid .
  FILTER NOT EXISTS {{ ?s cdm:summary_legislation_eu_obsolete ?ob . FILTER(STR(?ob) = "1") }}
  ?e cdm:expression_belongs_to_work ?s ; cdm:expression_uses_language {ENG} ; cdm:expression_title ?t .
  ?m cdm:manifestation_manifests_expression ?e ; cdm:manifestation_type ?mt . FILTER(STR(?mt) = "xhtml5")
}}"""
    return sparql(q)


def summary_aim(manifestation):
    """First section of an official summary ("What is the aim of ...?"), as plain text."""
    req = urllib.request.Request(manifestation + "/DOC_1", headers={"User-Agent": "TheFollowThrough/0.3 (EU decisions tracker)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        h = r.read().decode("utf-8", "ignore")
    h = re.sub(r"(?s)<(script|style)[^>]*>.*?</\1>", " ", h)
    m = re.search(r"(?is)WHAT IS THE AIM[^<]*</[^>]+>(.*?)(?:<[^>]+>\s*KEY POINTS|<[^>]+>\s*FROM WHEN)", h)
    if not m:
        return None
    body = re.sub(r"(?is)<sup[^>]*>.*?</sup>", "", m.group(1))              # footnote numbers
    body = re.sub(r"(?i)</?(?:a|strong|em|b|i|span|abbr)\b[^>]*>", "", body)  # inline tags: no extra space
    paras = [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", x)).strip() for x in re.findall(r"(?is)<(?:p|li)[^>]*>(.*?)</(?:p|li)>", body)]
    paras = [re.sub(r"\s+([,.;:)])", r"\1", re.sub(r"\(\s+", "(", x)) for x in paras if x]
    text = " ".join(paras)
    return text[:900].rsplit(" ", 1)[0] + "…" if len(text) > 900 else text or None


def eurovoc(celexes):
    """Official subject keywords (EuroVoc thesaurus) of each act, in English."""
    q = f"""PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
SELECT ?parent ?l WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent ; cdm:work_is_about_concept_eurovoc ?c .
  ?c skos:prefLabel ?l . FILTER(lang(?l) = "en")
}}"""
    return sparql(q)


def act_manifestations(celexes):
    """English XHTML version of each act (the text itself), to read what the act does."""
    q = f"""SELECT ?parent (SAMPLE(?m) AS ?m) WHERE {{
  VALUES ?parent {{ {_values(celexes)} }}
  ?p cdm:resource_legal_id_celex ?parent .
  ?e cdm:expression_belongs_to_work ?p ; cdm:expression_uses_language {ENG} .
  ?m cdm:manifestation_manifests_expression ?e ; cdm:manifestation_type ?mt . FILTER(STR(?mt) = "xhtml")
}} GROUP BY ?parent"""
    return {r["parent"]: r["m"] for r in sparql(q)}


AMENDS = re.compile(r"is (?:hereby )?amended|(?:is|are) replaced by|(?:is|are) inserted|(?:is|are) deleted|shall be replaced|"
                    r"(?:is|are) added|is corrected|(?:is|are) amended in accordance", re.I)


def _text_lines(h):
    h = re.sub(r"(?is)<(script|style|head)\b.*?</\1>", "", h)
    h = re.sub(r"(?is)<sup\b.*?</sup>", "", h)
    h = re.sub(r"(?i)</?(?:p|div|tr|td|h\d|li|br|table)\b[^>]*>", "\n", h)
    h = html.unescape(re.sub(r"<[^>]+>", "", h)).replace("\xa0", " ")
    return [re.sub(r"\s+", " ", x).strip() for x in h.split("\n") if x.strip()]


def _clip(t, n=650):
    if len(t) <= n:
        return t
    cut = t[:n]
    k = max(cut.rfind(". "), cut.rfind("; "))
    return cut[:k + 1] if k > 250 else cut.rsplit(" ", 1)[0] + "…"


def act_gist(manifestation):
    """What the act does, in its own words: Article 1 ("Subject matter") or, for acts that only
    amend others, the aim stated in the recitals ("Since the objective of this Regulation, namely to ...")."""
    req = urllib.request.Request(manifestation + "/DOC_1", headers={"User-Agent": "TheFollowThrough/0.3 (EU decisions tracker)"})
    with urllib.request.urlopen(req, timeout=90) as r:
        lines = _text_lines(r.read().decode("utf-8", "ignore"))
    start = next((i for i, x in enumerate(lines) if re.search(r"(?:HAVE|HAS) ADOPTED TH", x)), 0)
    a = next((i for i in range(start, len(lines)) if lines[i] == "Article 1"), None)
    if a is not None:
        b = next((i for i in range(a + 1, len(lines)) if re.fullmatch(r"Article 2|ANNEX.*|Done at .*", lines[i])), min(a + 40, len(lines)))
        body = lines[a + 1:b]
        if body and not re.search(r"[.:;]$", body[0]) and len(body[0]) < 90:
            body = body[1:]          # the article's own heading
        paras = [re.sub(r"^\d+\.\s+", "", x) for x in body
                 if not re.fullmatch(r"\(?\d+\)?\.?|\([a-z]+\)", x)
                 and not re.match(r"(?:This|These) .{0,40}shall not (?:affect|apply|prejudice)", x)]
        text = re.sub(r"\s*\((?:the )?[‘'][^)]{1,40}[’']\)", "", " ".join(paras))
        if text and len(text) > 60 and not AMENDS.search(text):
            return {"text": _clip(text), "src": "art1"}
    m = re.search(r"objectives? of this (?:Regulation|Directive|Decision),? namely,? (.{10,400}?),? (?:cannot|can not|could not)", " ".join(lines))
    if m:
        aim = m.group(1).strip(" ,")
        return {"text": "Its aim: " + aim + ("" if aim.endswith(".") else "."), "src": "aim"}
    return {}


def infringements(celex):
    """Commission infringement cases that name this act as their legal basis."""
    body = json.dumps({"langCode": "EN", "page": 0, "size": 100, "legalBasis": celex, "order": "asc", "sortColumns": "leadDg"}).encode()
    d = http_json(INFR_API, data=body, headers={"Content-Type": "application/json", "Accept": "application/json",
                                                 "User-Agent": "TheFollowThrough/0.3 (EU decisions tracker)"}, tries=2)
    out = []
    for r in d.get("records", []):
        cc = COUNTRY_NAME.get(r.get("memberState", ""))
        steps = []
        for x in r.get("decisions") or []:
            try:
                dd, mm, yy = x["decisionDate"].split("/")
                steps.append((f"{yy}-{int(mm):02d}-{int(dd):02d}", x.get("decisionType", "")))
            except Exception:
                pass
        if not cc or not steps:
            continue
        steps.sort()
        stage = steps[-1][1]
        low = stage.lower()
        label = ("Closed" if "closing" in low else "Referred to the Court" if "referral" in low
                 else "Reasoned opinion" if "reasoned" in low else "Letter of formal notice" if "formal notice" in low else stage)
        out.append({"c": cc, "open": r.get("activeInfringementCase") == "Yes", "stage": label, "since": steps[0][0],
                    "last": steps[-1][0], "type": "late" if r.get("nonCommunicationCase") == "Yes" else "wrong",
                    "no": r.get("infringementNumber")})
    return out


def follow_through(decisions, cache):
    """Adds to each decision: national laws by country (directives), infringement cases, repeal, official summary."""
    by_id = {d["id"]: d for d in decisions}
    acts = [d["id"] for d in decisions if not d["kind"].startswith("Foreign policy")]
    dirs = [c for c in acts if c[5] == "L"]
    print(f"EUR-Lex: national laws for {len(dirs)} directives, validity and summaries for {len(acts)} acts")
    nat = {c: {} for c in dirs}
    due = {}
    for i in range(0, len(dirs), 40):
        part = dirs[i:i + 40]
        due.update(transposition_dates(part))
        for r in national_measures(part):
            cc = EU27.get(r["c"].rsplit("/", 1)[-1])
            if not cc:
                continue
            x = nat[r["parent"]].setdefault(cc, {"n": 0, "full": False, "last": ""})
            x["n"] += int(r["k"])
            x["full"] = x["full"] or r.get("decl", "").endswith("_CPL")
            x["last"] = max(x["last"], (r.get("last") or "")[:10])
    for c in dirs:
        d = by_id[c]
        # countries rarely declare their transposition "complete" in this register, so we only show who notified laws
        d["nat"] = {"due": due.get(c), "countries": {k: {"n": v["n"], "last": v["last"]} for k, v in sorted(nat[c].items())}}
    for i in range(0, len(acts), 40):
        rep = {}
        for r in validity(acts[i:i + 40]):
            d = by_id[r["parent"]]
            end = (r.get("eov") or "")[:10]
            # "not in force" also covers laws that have not started yet, so we only trust a past end date
            if r.get("inforce") == "0" and end and end <= TODAY.isoformat():
                d["ended"] = {"date": end}
                if r.get("rep") and r["rep"] != r["parent"]:
                    rep.setdefault(r["parent"], []).append(r)
        for c, rs in rep.items():
            r = max(rs, key=lambda x: x["rdate"])
            by_id[c]["ended"].update({"by": r["rep"], "by_date": r["rdate"][:10],
                                      "by_label": headline(r["rtitle"]) if r.get("rtitle") else r["rep"],
                                      "by_ref": reference(r["rtitle"]) if r.get("rtitle") else r["rep"]})
    found = 0
    for i in range(0, len(acts), 40):
        for r in eu_summaries(acts[i:i + 40]):
            key = f"sum:{r['parent']}:{r['sid']}"
            if key not in cache:
                try:
                    cache[key] = {"aim": summary_aim(r["m"])}
                except Exception as e:
                    print("  summary skipped", r["parent"], e)
                    continue
                time.sleep(0.2)
            d = by_id[r["parent"]]
            if cache[key].get("aim") and "eu_summary" not in d:
                d["eu_summary"] = {"title": r["t"], "aim": cache[key]["aim"],
                                   "url": f"https://eur-lex.europa.eu/legal-content/EN/LSU/?uri=CELEX:{r['parent']}"}
                found += 1
    print(f"  {found} official summaries")
    # every other act: what it does, read from its own text (Article 1, or its stated aim); cached for good
    todo = [c for c in acts if "eu_summary" not in by_id[c] and f"gist:{c}" not in cache]
    todo.sort(key=lambda c: by_id[c]["date"], reverse=True)
    todo = todo[:150]   # spread the first fill over a few days
    for i in range(0, len(todo), 40):
        try:
            man = act_manifestations(todo[i:i + 40])
        except Exception as e:
            print("  act texts skipped", e)
            continue
        for c in todo[i:i + 40]:
            if c not in man:
                continue
            try:
                cache[f"gist:{c}"] = act_gist(man[c])
            except Exception as e:
                print("  act text skipped", c, e)
            time.sleep(0.3)
    g = 0
    for c in acts:
        x = cache.get(f"gist:{c}")
        if "eu_summary" not in by_id[c] and x and x.get("text"):
            by_id[c]["gist"] = x
            g += 1
    print(f"  {g} summaries from the acts' own text")
    # every decision gets its own photo, picked from its official subject keywords (EuroVoc)
    try:
        import photo_match
        need = [c for c in by_id if f"ev:{c}" not in cache]
        for i in range(0, len(need), 40):
            got = {}
            for r in eurovoc(need[i:i + 40]):
                got.setdefault(r["parent"], []).append(r["l"])
            for c in need[i:i + 40]:
                cache[f"ev:{c}"] = sorted(set(got.get(c, [])))
        ev = {c: cache.get(f"ev:{c}", []) for c in by_id}
        checked = json.load(open(os.path.join(HERE, "photos.json"))).get("pool")   # photos checked by hand
        photo_match.assign(sorted(decisions, key=lambda d: d["date"], reverse=True), ev, cache, limit=200, pool=checked)
        for d in decisions:
            if cache.get(f"photo:{d['id']}"):
                d["photo"] = {k: v for k, v in cache[f"photo:{d['id']}"].items() if k not in ("q", "qi")}
        # hand-picked photos (photos.json > decisions) for the stories that can lead the front page
        picked = json.load(open(os.path.join(HERE, "photos.json"))).get("decisions", {})
        for d in decisions:
            if d["id"] in picked:
                d["photo"] = {k: v for k, v in picked[d["id"]].items() if k != "ov"}
        unique_photos(decisions, picked, checked or {}, cache)
    except Exception as e:
        print("  photos skipped:", e)
    if os.environ.get("PHOTO_SEARCH"):   # off by default: Commons search is throttled from GitHub
        try:
            find_photo_candidates(decisions, cache)
        except Exception as e:
            print("  photo candidates skipped:", e)
    print("Commission: infringement cases")
    old = {}
    try:
        old = {d["id"]: d.get("infr") for d in json.load(open(os.path.join(HERE, "data.json")))["decisions"]}
    except Exception:
        pass
    n = 0
    for c in dirs:
        try:
            cases = infringements(c)
        except Exception as e:   # if the register is down, keep yesterday's cases
            print("  infringements skipped", c, e)
            cases = old.get(c) or []
        if cases:
            by_id[c]["infr"] = cases
            n += 1
        time.sleep(0.25)
    print(f"  cases found for {n} directives")


# ---------------------------------------------------------------- main
def main():
    cfg = json.load(open(os.path.join(HERE, "config.json"), encoding="utf-8"))
    start = TODAY.replace(year=TODAY.year - cfg["site"]["years_back"])   # default window (2 years)
    # sections can go further back ("since" in config.json), so that small sections are not nearly empty.
    # Foreign-policy decisions (sanctions, missions, military aid) always keep the default window.
    for s in cfg["sections"]:
        s["since"] = s.get("since") or start.isoformat()
    since = {s["id"]: s["since"] for s in cfg["sections"]}
    first = min(date.fromisoformat(v) for v in since.values())
    cache_path = os.path.join(HERE, "ai_cache.json")
    cache = json.load(open(cache_path)) if os.path.exists(cache_path) else {}
    hl_path = os.path.join(HERE, "headlines.json")
    if os.path.exists(hl_path):
        HAND_HEADLINES.update(json.load(open(hl_path)))

    print("EUR-Lex: decisions since", first)
    rows, cur = [], first
    while cur <= TODAY:
        nxt = min(cur + timedelta(days=120), TODAY + timedelta(days=1))
        part = fetch_decisions(cur.isoformat(), nxt.isoformat())
        print(f"  {cur} → {nxt}: {len(part)}")
        rows += part
        cur = nxt
    seen, decisions = set(), []
    for r in sorted(rows, key=lambda r: r["date"], reverse=True):
        c = r["celex"]
        if c in seen:
            continue
        seen.add(c)
        codes = r.get("codes", "").replace("http://publications.europa.eu/resource/authority/dir-eu-legal-act/", "").split()
        section, also = classify(r["title"], codes, cfg)
        d = {"id": c, "date": r["date"], "title": r["title"], "ref": reference(r["title"]), "kind": kind_of(r["title"]),
             "headline": HAND_HEADLINES.get(c) or headline(r["title"]), "summary": None, "section": section, "also": also,
             "in_force": sorted(x for x in set(r.get("eifs", "").split()) if x >= "1950"),     # 1001-01-01 = unknown
             "deadlines": sorted(x for x in set(r.get("deadlines", "").split()) if x >= "1950")}
        if c not in cache:
            ai = ai_enrich(d, cfg)
            if ai:
                cache[c] = ai
        if c in cache:
            d["headline"] = cache[c].get("headline") or d["headline"]
            d["summary"] = cache[c].get("summary")
            if cache[c].get("section") in {s["id"] for s in cfg["sections"]}:
                d["section"] = cache[c]["section"]
        d["topic"] = topic_of(d["headline"], d["title"], cfg)
        d["lead_hl"], d["lead_dek"] = lead_text(d)
        if not d["lead_hl"]:
            del d["lead_hl"], d["lead_dek"]
        if d["section"] and d["date"] >= since[d["section"]] and not (
                d["kind"].startswith("Foreign policy") and d["date"] < start.isoformat()):
            decisions.append(d)
    json.dump(cache, open(cache_path, "w"), ensure_ascii=False, indent=1)

    print("EUR-Lex: follow-up acts for", len(decisions), "decisions")
    by_id = {d["id"]: d for d in decisions}
    for d in decisions:
        d["links"] = {"based_on": [], "amended_by": [], "changes": []}
    ids = list(by_id)
    for i in range(0, len(ids), 40):
        for r in follow_ups(ids[i:i + 40]):
            d = by_id[r["parent"]]
            item = {"id": r["celex"], "date": r["date"], "title": r.get("title", "")}
            if item["id"] not in {x["id"] for x in d["links"][r["rel"]]}:
                d["links"][r["rel"]].append(item)
    for d in decisions:
        for k in d["links"]:
            d["links"][k].sort(key=lambda x: x["date"], reverse=True)
            for x in d["links"][k]:
                x["label"] = headline(x["title"]) if x["title"] else x["id"]
                x["ref"] = reference(x["title"]) if x["title"] else x["id"]
                x["type"] = "act" if x["id"].startswith("3") else "document"
                x.pop("title", None)   # the site shows the short label; dropping the long title keeps data.json light
        d["links_n"] = {k: len(v) for k, v in d["links"].items()}   # true counts, even when the lists are cut
        for k in d["links"]:
            d["links"][k] = d["links"][k][:40]

    follow_through(decisions, cache)
    json.dump(cache, open(cache_path, "w"), ensure_ascii=False, indent=1)

    print("Eurostat: targets")
    tdata = target_data(cfg["targets"])
    targets = [{**{k: v for k, v in t.items() if k not in ("data", "keywords")}, **tdata[t["id"]]}
               for t in cfg["targets"] if t["id"] in tdata]

    try:
        views = climate_views()
    except Exception as e:   # the overall chart still works without them
        print("  climate views skipped:", e)
        views = {}
    for d in decisions:
        d["targets"], d["target_why"] = targets_for(d, cfg, tdata)
        d["view"] = view_for(d) if view_for(d) in views else None
        if not d["view"]:
            d.pop("view")

    print("European Parliament: laws in negotiation")
    try:
        coming = fetch_coming_up(cfg, TODAY.year - 3)
        print(f"  {len(coming)} laws in negotiation")
    except Exception as e:   # if the Parliament's site is down, keep yesterday's list
        print("  coming up skipped:", e)
        old = os.path.join(HERE, "data.json")
        coming = json.load(open(old)).get("coming", []) if os.path.exists(old) else []
    photos = json.load(open(os.path.join(HERE, "photos.json"))) if os.path.exists(os.path.join(HERE, "photos.json")) else {}
    photos.pop("decisions", None)   # already applied to each decision
    photos.pop("pool", None)        # only used to pick photos for new decisions
    out = {"site": cfg["site"], "updated": TODAY.isoformat(), "since": first.isoformat(),
           "sections": [{k: s[k] for k in ("id", "name", "kicker", "about", "since") if k in s} for s in cfg["sections"]],
           "targets": targets, "views": views, "decisions": decisions, "photos": photos, "coming": coming}
    with open(os.path.join(HERE, "data.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    try:   # readable pages for Google and for sharing (decision/, section/, sitemap.xml)
        import pages
        pages.build(out, cfg)
    except Exception as e:
        print("  pages skipped:", e)
    per = {}
    for d in decisions:
        per[d["section"]] = per.get(d["section"], 0) + 1
    print(f"Done: {len(decisions)} decisions →", per)


if __name__ == "__main__":
    sys.exit(main())
