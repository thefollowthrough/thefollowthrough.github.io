"""One photo per decision, matched to what the decision is about.

Each EU act comes with official subject keywords (EuroVoc thesaurus, e.g. "greenhouse gas", "medicinal product").
We turn the most specific keyword of each act into a picture search on Wikimedia Commons (free licences only),
and give every decision its own photo: no photo is used twice."""
import json, re, time, urllib.parse, urllib.request

UA = {"User-Agent": "TheFollowThrough/0.4 (EU decisions tracker; photo credits shown on site)"}
OK_LICENCES = ("CC BY", "CC0", "Public domain", "CC-BY", "PD")
BAD = re.compile(r"\b(u\.s|dhs|calexico|vacis|secretary of state|ambassador|1st class|2nd class|landing mat|elc after|apachesvspolicebastille|u\.? ?s\.? (customs|soldiers|army|air|navy|marines|military|mission)|cbp|new mexico|ontario|united states|home secretary|task force illini|U S Military|u\.s\. mission|texas|playing the|trumpet|army band|torah|usaraf|army\.mil|u\.s\. army|u\.s\. air|tennis|open 20\d\d|heritage monument|habitat in africa|rights are|make america|march organized|cathedral|church|mosque|monastery|basilica|chapel|temple|nave|zoo|meerkat|heron|fungus|wedding|sandal|protest|demonstration|demonstrators|oregon|national guard|U\.S\.|USS|US Navy|US Army|Marine Corps|corrected version|beach|lounge|ilocos|christchurch|san diego|olympique|football|maps|frieze|renaissance|subrealm|ornamental|abandoned|marathon club|negative image|kumquats?|snoopy|ditch|mappatura|theme park|amusement|grave|graves|cemetery|tomb|museum|museo|muzeum|toy|toys|game|rendering|confocal|misericord|stadium|funeral|memorial|exhibition|statue|pony|nude|naked|erotic|sex|porn|corpse|dead body|suicid\w*|poison|execution|blood|logo|map|diagram|chart|graph|coat of arms|"
                 r"seal of|emblem|signature|screenshot|template|icon|poster|stamp|drawing|painting|engraving|illustration|cartoon|"
                 r"plan of|scan|document|timeline|infographic|flowchart|page \d|1[0-8]\d\d|19[0-6]\ds?)\b", re.I)

# subject keyword -> picture searches (what a reader expects to see for that subject)
V = {}
def _add(keys, queries):
    for k in keys:
        V[k] = queries

_add(["Ukraine", "Russo-Ukrainian issue", "territorial dispute", "military occupation"], ["war damage Ukraine", "Kyiv", "Ukrainian army soldiers", "Kharkiv destroyed"])
_add(["Russia"], ["Moscow Kremlin", "Moscow skyline", "Russian oil tanker", "Saint Petersburg"])
_add(["Belarus"], ["Minsk"]); _add(["Iran"], ["Tehran"]); _add(["Moldova"], ["Chișinău"]); _add(["Syria"], ["Damascus"])
_add(["Libya"], ["Tripoli Libya"]); _add(["Sudan"], ["Khartoum", "Darfur"]); _add(["Mali"], ["Bamako"]); _add(["Haiti"], ["Port-au-Prince"])
_add(["Kosovo"], ["Pristina"]); _add(["Democratic Republic of the Congo"], ["Kinshasa", "Goma"]); _add(["Central African Republic"], ["Bangui"])
_add(["Palestine", "Palestine question"], ["Gaza", "Ramallah"]); _add(["Mauritania"], ["Nouakchott"]); _add(["Red Sea"], ["Red Sea container ship", "Bab-el-Mandeb"])
_add(["United Kingdom", "withdrawal from the EU"], ["London Westminster", "Port of Dover", "Channel Tunnel"])
_add(["Afghanistan"], ["Kabul"]); _add(["Myanmar"], ["Yangon"]); _add(["Venezuela"], ["Caracas"]); _add(["North Korea"], ["Pyongyang"])
_add(["Guatemala"], ["Guatemala City"]); _add(["Nicaragua"], ["Managua"]); _add(["Somalia"], ["Mogadishu"]); _add(["Yemen"], ["Sanaa"])
_add(["Iraq"], ["Baghdad"]); _add(["Lebanon"], ["Beirut"]); _add(["Tunisia"], ["Tunis"]); _add(["Bosnia and Herzegovina"], ["Sarajevo"])
_add(["Serbia"], ["Belgrade"]); _add(["Georgia"], ["Tbilisi"]); _add(["Armenia"], ["Yerevan"]); _add(["Niger"], ["Niamey"]); _add(["Burundi"], ["Bujumbura"])
_add(["Guinea"], ["Conakry"]); _add(["Zimbabwe"], ["Harare"]); _add(["Türkiye", "Turkey"], ["Istanbul", "Ankara"]); _add(["Egypt"], ["Cairo"])
_add(["Morocco"], ["Rabat", "Casablanca"]); _add(["Switzerland"], ["Bern", "Swiss Alps"]); _add(["Norway"], ["Oslo"]); _add(["Iceland"], ["Reykjavik"])
_add(["Japan"], ["Tokyo"]); _add(["China"], ["Shanghai skyline"]); _add(["United States"], ["Washington Capitol"]); _add(["Canada"], ["Ottawa", "Toronto skyline"])
_add(["Mexico"], ["Mexico City"]); _add(["India"], ["New Delhi"]); _add(["Australia"], ["Sydney"]); _add(["Singapore"], ["Singapore skyline"])
_add(["Belgium"], ["Brussels Grand Place", "Antwerp"]); _add(["France"], ["Paris", "Lyon"]); _add(["Spain"], ["Madrid", "Valencia"]); _add(["Italy"], ["Rome", "Milan"])
_add(["Germany"], ["Berlin", "Ruhr industry"]); _add(["Netherlands"], ["Amsterdam", "Rotterdam port"]); _add(["Greece"], ["Athens"]); _add(["Portugal"], ["Lisbon"])
_add(["Poland"], ["Warsaw"]); _add(["Romania"], ["Bucharest"]); _add(["Hungary"], ["Budapest"]); _add(["Czechia"], ["Prague"]); _add(["Slovakia"], ["Bratislava"])
_add(["Austria"], ["Vienna"]); _add(["Sweden"], ["Stockholm"]); _add(["Finland"], ["Helsinki"]); _add(["Denmark"], ["Copenhagen"]); _add(["Ireland"], ["Dublin"])
_add(["Estonia"], ["Tallinn"]); _add(["Latvia"], ["Riga"]); _add(["Lithuania"], ["Vilnius"]); _add(["Slovenia"], ["Ljubljana"]); _add(["Croatia"], ["Zagreb"])
_add(["Bulgaria"], ["Sofia"]); _add(["Cyprus"], ["Nicosia"]); _add(["Malta"], ["Valletta"]); _add(["Luxembourg"], ["Luxembourg city"])
_add(["fishing rights", "sea fishing", "catch quota", "fishing area", "conservation of fish stocks", "sea fish", "catch by species", "fishing vessel",
      "deep-sea fishing", "fishing agreement", "fishery product", "fish product", "crustacean", "sustainable fisheries", "fishing controls", "catch area",
      "fishing fleet", "fishing industry", "fishery management"], ["fishing trawler", "fishing boats harbour", "fish auction", "fishermen nets"])
_add(["general budget (EU)", "commitment of expenditure", "payment appropriation", "EU financing", "draft budget (EU)", "EU budget", "distribution of EU funding",
      "EU financing arrangements", "multiannual financial framework"], ["euro banknotes", "euro coins"])
_add(["epidemic", "coronavirus disease", "infectious disease", "vaccination", "vaccine"], ["COVID-19 vaccination", "COVID-19 hospital", "face mask 2020"])
_add(["military cooperation", "military equipment", "armed forces", "European Peace Facility", "military training", "EU military mission",
      "common security and defence policy", "European defence policy", "deterrent", "firearms and munitions", "arms trade", "defence industry",
      "military intervention", "peacekeeping", "European security", "regional security", "establishment of peace"],
     ["military exercise soldiers", "armoured vehicle", "soldiers training Europe", "frigate navy", "military helicopter"])
_add(["EU police mission", "EU civilian mission", "crisis management"], ["police training mission", "EU mission vehicles"])
_add(["information system", "data protection", "personal data", "data processing", "information security", "computer crime", "cybersecurity",
      "information technology", "data collection", "protection of privacy", "information warfare"], ["data center servers", "server room", "computer programming screen"])
_add(["tariff quota", "import (EU)", "CCT duties", "suspension of customs duties", "originating product", "common customs tariff", "Combined Nomenclature",
      "export (EU)", "surveillance concerning imports", "liberalisation of trade", "tariff preference", "trade restriction", "anti-dumping duty", "export monitoring",
      "intra-EU trade", "trade agreement (EU)"], ["container terminal", "container ship port", "customs trucks border"])
_add(["employment aid", "dismissal", "reintegration into working life", "globalisation", "European Globalisation Adjustment Fund", "job loss"],
     ["factory assembly line workers", "factory workers", "industrial plant workers"])
_add(["medicinal product", "pharmaceutical legislation", "pharmaceutical industry", "market approval"], ["pharmacy medicines", "medicine pills", "pharmaceutical laboratory"])
_add(["medical device", "public health", "health risk", "disease prevention", "health care", "hospital"], ["hospital medical equipment", "hospital ward", "doctor patient"])
_add(["public safety", "fight against crime", "terrorism", "organised crime", "illicit trade", "fraud", "offence", "money laundering"], ["police officers Europe", "police car"])
_add(["international waters", "maritime safety", "ship's flag", "maritime transport", "maritime shipping", "freedom of navigation", "piracy"], ["cargo ship at sea", "navy patrol ship"])
_add(["agricultural product", "aid to agriculture", "common agricultural policy", "EAFRD", "seed", "agricultural production", "farmer", "livestock"],
     ["wheat field harvest", "tractor field", "dairy cows farm"])
_add(["financial legislation", "investment company", "credit institution", "financial supervision", "banking supervision", "financial market", "capital market",
      "securities", "financial services", "financial institution", "European Securities and Markets Authority", "financial solvency", "financial risk",
      "investment", "financial transaction", "bank"], ["Frankfurt skyline banks", "stock exchange", "La Défense skyline"])
_add(["VAT", "tax harmonisation", "tax law", "tax offence", "excise duty", "taxpayer", "European tax cooperation", "tax evasion"], ["shopping street", "cash register receipt"])
_add(["reduction of gas emissions", "greenhouse gas", "pollution control measures", "carbon neutrality", "climate change", "EU Emissions Trading Scheme",
      "tradeable emission permit", "adaptation to climate change", "EU emission allowance", "climate change policy"],
     ["power station chimney smoke", "cooling towers power plant", "industrial chimney emissions", "steel plant smoke"])
_add(["renewable energy", "wind energy", "solar energy"], ["wind farm", "solar panels field", "offshore wind turbines"])
_add(["energy efficiency", "energy saving", "energy consumption", "energy performance of buildings"], ["building insulation", "heat pump", "building renovation scaffolding"])
_add(["natural gas", "gas supply", "liquefied natural gas"], ["LNG terminal", "gas pipeline construction"])
_add(["electricity supply", "price of energy", "energy crisis", "electrical energy", "energy market", "energy cooperation", "EU energy policy"], ["electricity pylons", "high voltage power lines"])
_add(["environmental protection", "environmental impact", "biodiversity", "nature conservation", "environmental monitoring", "prevention of pollution", "water pollution"],
     ["nature reserve", "wetland birds", "forest Europe"])
_add(["waste management", "circular economy", "recycling", "packaging"], ["recycling plant", "waste sorting", "plastic waste"])
_add(["motor vehicle", "motor vehicle pollution", "motor vehicle industry", "commercial vehicle", "electric vehicle"], ["car factory", "traffic jam cars", "electric car charging"])
_add(["road transport", "road safety"], ["motorway traffic", "trucks motorway"]); _add(["rail transport"], ["train railway Europe", "high speed train"])
_add(["air transport", "air safety", "airport"], ["airport aircraft", "airliner landing"]); _add(["carriage of passengers"], ["passengers railway station", "airport passengers"])
_add(["transport infrastructure", "trans-European network"], ["railway construction", "bridge construction"])
_add(["external border of the EU", "border control", "Schengen Agreement", "illegal migration", "EU migration policy", "right of asylum", "asylum seeker",
      "aid to refugees", "return migration", "residence permit", "EU visa policy", "free movement of persons", "stateless person", "removal"],
     ["border guards checkpoint", "migrants boat Mediterranean", "refugee camp", "passport control"])
_add(["human rights", "rule of law"], ["Palais des Nations Geneva", "United Nations Human Rights Council", "European Parliament plenary"])
_add(["judicial cooperation in criminal matters in the EU", "criminal proceedings", "judicial cooperation in civil matters in the EU", "court of justice"], ["courtroom", "court building"])
_add(["digital single market", "digitisation", "digital technology", "digital transformation", "Internet", "electronic commerce", "electronic government",
      "artificial intelligence", "telecommunications", "semiconductor"], ["smartphone", "fiber optic", "semiconductor chip", "laptop keyboard"])
_add(["innovation", "research and development", "space research", "research programme"], ["laboratory research", "scientist laboratory"])
_add(["emergency aid", "aid to disaster victims", "European Union Solidarity Fund", "natural disaster", "flood", "forest fire"], ["flood damage", "earthquake damage", "wildfire firefighters"])
_add(["humanitarian aid"], ["humanitarian aid delivery", "aid convoy trucks"])
_add(["macro-financial assistance", "EU loan", "economic recovery", "economic stabilisation", "financial aid", "economic reform"], ["euro banknotes", "central bank building"])
_add(["chemical weapon", "non-proliferation of arms", "disarmament", "arms control", "nuclear weapon"], ["missile", "weapons destruction"])
_add(["small and medium-sized enterprises"], ["small business workshop", "craftsman workshop"]); _add(["vocational training", "professional qualifications"], ["apprentice workshop", "vocational training"])
_add(["working conditions", "labour market", "employment"], ["office workers", "workers construction site"])
_add(["euro", "payment system", "virtual currency"], ["euro coins", "card payment terminal", "bitcoin"])
_add(["consumer protection", "consumer information", "labelling", "product safety", "marketing standard"], ["supermarket shelves", "shopping customers"])
_add(["chemical product", "chemical industry"], ["chemical plant", "chemical factory"])
_add(["Atlantic Ocean"], ["Atlantic Ocean waves"]); _add(["Mediterranean Sea"], ["Mediterranean sea coast"]); _add(["Baltic Sea"], ["Baltic Sea coast"])
_add(["Black Sea"], ["Black Sea coast"]); _add(["Indian Ocean"], ["Indian Ocean"])
_add(["regional development", "European Regional Development Fund", "economic and social cohesion", "cross-border cooperation"], ["EU funded project", "cross-border bridge"])
_add(["education", "higher education", "student mobility", "Erasmus+"], ["university lecture hall", "students campus"])
_add(["food safety", "foodstuff", "food additive"], ["food market", "food factory"]); _add(["wine"], ["vineyard"]); _add(["forestry", "deforestation"], ["forest logging"])
_add(["nuclear energy", "nuclear power station"], ["nuclear power plant"]); _add(["space policy", "satellite"], ["satellite launch", "Ariane rocket"])
_add(["European Parliament"], ["European Parliament Strasbourg hemicycle", "European Parliament Brussels"])
_add(["European Commission"], ["Berlaymont building Brussels"]); _add(["Court of Justice of the European Union"], ["Court of Justice of the European Union Luxembourg"])
_add(["Myanmar/Burma"], ["Yangon"]); _add(["Gulf States"], ["Dubai skyline", "Doha skyline"]); _add(["Central Asia"], ["Astana", "Tashkent"])
_add(["social security", "pension scheme"], ["elderly people park", "pensioners"]); _add(["free movement of workers", "integration into employment"], ["workers construction site", "office workers"])
_add(["drinking water", "water supply"], ["drinking water tap", "water treatment plant"]); _add(["water"], ["river"]); _add(["tobacco"], ["cigarettes"]); _add(["cosmetic product"], ["cosmetics"]); _add(["animal welfare", "animal health"], ["farm animals"])

ABSTRACT = re.compile(r"\b(policy|law|legislation|cooperation|measure|information|person|State|agreement|programme|criteria|standard|approval|control|"
                      r"instrument|procedure|Institutions|strategy|initiative|action|appointment|member|codification|application|formalities|management|"
                      r"supervision|eligibility|settlement|dispute|statistics|exchange|disclosure|reform|convergence|role|issue|question|international|"
                      r"representation|protocol|convention|fund|aid|competence|power|right|EU|harmonisation|specification|ratification|third country|"
                      r"production|supply|provision|services|goods)\b", re.I)


def commons(q, offset=0, n=50, qi=False):
    """qi: only Commons 'Quality images' (photos reviewed by other photographers for sharpness, light and framing)."""
    u = "https://commons.wikimedia.org/w/api.php?" + urllib.parse.urlencode(dict(
        action="query", format="json", generator="search", gsrnamespace=6, gsrlimit=n, gsroffset=offset,
        gsrsearch="filetype:bitmap " + ("incategory:Quality_images " if qi else "") + q,
        prop="imageinfo", iiprop="url|extmetadata|size", iiurlwidth=1280, iiextmetadatalanguage="en"))
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=UA), timeout=40) as r:
                pages = json.load(r).get("query", {}).get("pages", {}).values()
                return sorted(pages, key=lambda p: p.get("index", 0))
        except urllib.error.HTTPError as e:
            if e.code != 429:
                raise
            time.sleep(15 * (attempt + 1))
        except Exception:
            time.sleep(5)
    return []


def _clean(h):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", h or "")).strip()


JUNK = re.compile(r"\s*(-\s*geograph\.org\.uk\s*-\s*\d+|\(\d{6,}\)|\b(DSC|IMG|DSCF|P\d{3})[_ -]?\d+\b|\b\d{8}\b|\b\d{4}-\d{2}-\d{2}\b|\b\d{2,}-\d+\b|[_]+)", re.I)


def caption(desc, title):
    """One short sentence saying what the photo shows, from its Commons description or, failing that, its title."""
    def ok(t):
        return (len(t) >= 12 and sum(c.isupper() for c in t) < 0.4 * sum(c.isalpha() for c in t) and "..." not in t and sum(c.isascii() for c in t) > 0.9 * len(t) and len(re.findall(r"\d+", t)) < 3
                and not re.search(r"https?:|\{|\}|uploaded|camera|exif|heritage site|identified by|\bID\b", t, re.I))
    d = re.sub(r"^(English|en)\s*:\s*", "", desc or "").strip()
    d = re.sub(r"^(this|the) (photograph|photo|picture|image)( is intended to illustrate| shows| depicts| of)?\s*|^here is an? (hdr )?(photograph|photo|picture|image)( taken)?( from| of)?\s*|^(a )?(photo|picture|view) of (a |an |the )?(?=[a-z])", "", d, flags=re.I)
    d = re.sub(r"^\d+\s+", "", d)
    d = re.split(r"(?<=[a-z0-9)])\.\s|\s\|\s|\n", d)[0].strip(" .;:-")
    if not ok(d) or len(d) > 160:
        d = JUNK.sub(" ", title)
        d = re.sub(r"\s+", " ", re.sub(r"\s*[-–,]\s*$", "", d)).strip(" .-,")
        d = re.sub(r"\s+\d+$", "", re.sub(r"^\d+\s+", "", d))
        d = re.sub(r"\s*\(\d+\)|\b(?=\w*\d)(?=\w*[A-Za-z])\w{4,}\b|\s+[A-Z]{2}$", "", d).strip(" .-,")
    if not ok(d):
        return ""
    if len(d) > 100:     # a caption is one short line: cut at a comma if possible, else at a word
        cut = d[:100].rfind(", ")
        d = d[:cut] if cut > 45 else d[:100].rsplit(" ", 1)[0] + "…"
    return d[0].upper() + d[1:] + ("" if d.endswith(("…", ".", "!", "?")) else ".")


def author_name(a):
    """'Photo by Kim Hansen. Postprocessing (crop…) by X' -> 'Kim Hansen'."""
    a = re.sub(r"^(photo(graph)?|picture|image)\s+(by|:)\s*", "", a or "", flags=re.I)
    a = re.split(r"\.\s|\s\(|;|\s-\s|,\s(?=[a-z])|\s/\s", a)[0].strip(" .,")
    return a[:45] or "Wikimedia Commons"


def _words(q):
    return [w.lower()[:5] for w in re.findall(r"[A-Za-zÀ-ž]{4,}", q)]


class Finder:
    def __init__(self, used):
        self.used = set(used)       # Commons pages already given to a decision
        self.caps = set()           # captions already used: the same scene shot twice counts as a repeat
        self.pool = {}              # query -> [photos], loaded lazily, page by page
        self.offset = {}
        self.calls = 0

    def _more(self, q, max_off=200):
        """Loads the next page of results: Commons 'Quality images' first, then other large photos."""
        tier = "qi" if self.offset.get((q, "qi"), 0) is not None and self.offset.get((q, "qi"), 0) < 500 else "all"
        off = self.offset.get((q, tier), 0)
        if tier == "all" and (off is None or off >= max_off):
            return False
        res = commons(q, off, qi=(tier == "qi"))
        self.calls += 1
        time.sleep(1.0)
        self.offset[(q, tier)] = off + 50 if len(res) == 50 else None
        for p in res:
            ii = (p.get("imageinfo") or [{}])[0]
            m = ii.get("extmetadata", {})
            lic = _clean(m.get("LicenseShortName", {}).get("value"))
            title = p["title"].replace("File:", "").rsplit(".", 1)[0]
            desc = _clean(m.get("ImageDescription", {}).get("value"))[:400]
            min_w = 1200 if tier == "qi" else 2000      # outside reviewed photos, insist on a large original
            if not ii.get("thumburl") or ii.get("width", 0) < min_w or ii["width"] < ii.get("height", 1) * 1.25:
                continue
            if not lic.startswith(OK_LICENCES) or BAD.search(title) or BAD.search(desc[:160]):
                continue
            self.pool.setdefault(q, []).append({
                "url": ii["thumburl"].split("?")[0], "title": title, "caption": caption(desc, title),
                "author": author_name(_clean(m.get("Artist", {}).get("value"))),
                "licence": lic, "source": ii["descriptionurl"], "q": q, "qi": tier == "qi", "_text": (title + " " + desc).lower()})
        return True

    def take(self, q, strict=False):
        """Next unused photo for this search; strict = its title or description must mention the search words."""
        ws = _words(q)
        while True:
            for p in self.pool.get(q, []):
                if p["source"] in self.used:
                    continue
                if ws and not any(w in p["_text"] for w in ws):     # the photo must be about what was searched
                    continue
                if p["caption"] and p["caption"][:25] in self.caps:
                    continue
                self.used.add(p["source"]); self.caps.add(p["caption"][:25])
                return {k: v for k, v in p.items() if k != "_text"}
            if not self._more(q, 50 if strict else 150):
                return None


def queries_for(concepts, freq, fallback):
    """Picture searches for a decision, most specific subject first."""
    mapped = sorted({c for c in concepts if c in V}, key=lambda c: freq.get(c, 0))
    out = []
    for c in mapped:
        for q in V[c]:
            if (q, False) not in out:
                out.append((q, False))
    # raw keywords are not searched: "freezing of assets" brings back frozen lakes. Unmapped subjects use the section's pictures.
    out += [(q, False) for q in fallback]
    return out


SECTION_FALLBACK = {
    "climate": ["wind farm", "solar park"], "economy": ["euro banknotes", "European Central Bank Frankfurt"],
    "digital": ["data center server racks", "semiconductor wafer"], "world": ["container ship port", "container terminal"],
    "defence": ["military exercise soldiers", "armoured vehicle"], "justice": ["courtroom", "border guards"],
    "health": ["hospital ward", "pharmacy medicines"], "farming": ["wheat field harvest", "fishing boats harbour"],
    "transport": ["high speed train", "airliner landing"], "social": ["factory workers", "university lecture hall"],
}
INSTITUTION = ["Berlaymont building Brussels", "Europa building Brussels", "European Parliament Strasbourg", "European flags Brussels"]


def _h(s):
    h = 7
    for ch in s:
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return h


def assign(decisions, ev, cache, limit=150, log=print, every=None, pool=None):
    """Gives each decision without a photo a photo (cache key 'photo:<id>'). Returns how many were added.
    With pool (photos.json > pool: search -> photos checked by hand), photos only come from that pool:
    nothing is searched on Commons, so no unchecked picture can reach the site. A pool photo can
    illustrate several decisions, as agency pictures do in a newspaper; the least used one is taken."""
    freq = {}
    for cs in ev.values():
        for c in set(cs):
            freq[c] = freq.get(c, 0) + 1
    if pool is not None:
        uses = {}
        for k, x in cache.items():
            if k.startswith("photo:") and x:
                uses[x["source"]] = uses.get(x["source"], 0) + 1
        n = 0
        for d in decisions:
            key = f"photo:{d['id']}"
            if cache.get(key) or n >= limit:
                continue
            qs = [q for q, _ in queries_for(ev.get(d["id"], []), freq, SECTION_FALLBACK.get(d.get("section"), []) + INSTITUTION)]
            q = next((q for q in qs if pool.get(q)), None)
            if not q:
                continue
            cands = pool[q]
            k = _h(d["id"]) % len(cands)
            p = min(cands[k:] + cands[:k], key=lambda x: uses.get(x["source"], 0))
            uses[p["source"]] = uses.get(p["source"], 0) + 1
            cache[key] = {**p, "q": q}
            n += 1
        log(f"  photos: {n} new, from the checked pool")
        return n
    f = Finder(x["source"] for k, x in cache.items() if k.startswith("photo:") and x)
    n = 0
    for d in decisions:
        key = f"photo:{d['id']}"
        if cache.get(key) or n >= limit:
            continue
        qs = queries_for(ev.get(d["id"], []), freq, SECTION_FALLBACK.get(d.get("section"), []) + INSTITUTION)
        # rotate among the searches of the most specific subject, so similar decisions get varied pictures
        first = [q for q in qs if not q[1]][:1]
        if first:
            c = next((c for c in ev.get(d["id"], []) if c in V and first[0][0] in V[c]), None)
            if c:
                alts = V[c]
                k = _h(d["id"]) % len(alts)
                qs = [(q, False) for q in alts[k:] + alts[:k]] + [q for q in qs if q[0] not in alts]
        p = None
        for q, strict in qs:
            p = f.take(q, strict)
            if p:
                break
        if p:
            cache[key] = p
            n += 1
            if every and n % 50 == 0:
                every(n, f.calls)
    log(f"  photos: {n} new, {f.calls} searches")
    return n
