"""Import von MycoBank (Namen) und offenen Referenzbildern. Laeuft nur auf Knopfdruck."""
import html
import ipaddress
import re
import socket
import time
import zipfile
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import httpx
import numpy as np
import openpyxl

MB_URL = "https://www.mycobank.org/images/MBList.zip"
COMMONS = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "MykoAbgleich/1.0 (lokale Lernanwendung; privater Gebrauch)"}
MAX_IMG = 40_000_000


# ---------- MycoBank ----------
def download_mycobank(dest, progress):
    hint = " Ersatzweise MBList.zip im Browser laden und unter „System“ auswählen."
    try:
        _download(dest, progress)
    except httpx.HTTPError as e:
        raise ValueError(f"MycoBank ist nicht erreichbar ({type(e).__name__}).{hint}") from e
    if not zipfile.is_zipfile(dest):
        raise ValueError(f"MycoBank hat statt der Liste etwas anderes geliefert.{hint}")


def _download(dest, progress):
    with httpx.stream("GET", MB_URL, headers=UA, follow_redirects=True, timeout=120) as r:
        r.raise_for_status()
        total, n = int(r.headers.get("content-length") or 0), 0
        with open(dest, "wb") as f:
            for chunk in r.iter_bytes(1 << 18):
                f.write(chunk)
                n += len(chunk)
                progress(f"Lade MycoBank-Liste: {n / 1e6:.0f}" + (f" von {total / 1e6:.0f}" if total else "") + " MB", n, total or None)


def _norm(s):
    return re.sub(r"[^a-z]", "", str(s or "").lower())


# Feld -> akzeptierte Spaltenkoepfe (normalisiert); MycoBank hat sie mehrfach umbenannt
COLS = {
    "name": ["taxonname", "name"], "authors": ["authors", "authorsabbreviated"], "rank": ["rank", "rankname"],
    "year": ["yearofeffectivepublication", "yearofpublication", "year"], "status": ["namestatus"],
    "mb": ["mycobank", "mycobanknumber", "mbnumber"], "link": ["hyperlink", "link"],
    "current": ["currentname", "currentnametaxonname"], "synonymy": ["synonymy", "synonyms"],
}


PREFIX = {"rank": "rank", "year": "year", "authors": "author", "current": "currentname", "synonymy": "synonym", "status": "namestatus", "link": "hyperlink"}


def mycobank_rows(path):
    """Liest MBList.zip oder .xlsx und liefert Tupel in Tabellenreihenfolge."""
    if zipfile.is_zipfile(path):
        z = zipfile.ZipFile(path)
        inner = [n for n in z.namelist() if n.lower().endswith(".xlsx")]
        src = z.open(inner[0]) if inner else path
    else:
        raise ValueError("Die Datei ist weder eine ZIP- noch eine Excel-Datei.")
    wb = openpyxl.load_workbook(src, read_only=True, data_only=True)
    try:
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            idx = None
            for _ in range(10):
                head = next(rows, None)
                if head is None:
                    break
                names = [_norm(h) for h in head]
                cand = {f: next((names.index(a) for a in al if a in names), None) for f, al in COLS.items()}
                for f, pre in PREFIX.items():   # MycoBank benennt Spalten gelegentlich um ("Rank.Rank name")
                    if cand[f] is None:
                        cand[f] = next((i for i, x in enumerate(names) if x.startswith(pre) and i not in cand.values()), None)
                if cand["name"] is not None and (cand["mb"] is not None or cand["current"] is not None):
                    idx = cand
                    break
            if not idx:
                continue

            def cell(row, f):
                i = idx[f]
                v = row[i] if i is not None and i < len(row) else None
                return None if v is None else str(v).replace("\x00", "").strip() or None

            for row in rows:
                if cell(row, "name"):
                    link = re.search(r"https?://[^\s\"'<>]+", cell(row, "link") or "")
                    yield (*(cell(row, f) for f in ("mb", "name", "authors", "rank", "year", "status", "current", "synonymy")), link and link.group(0))
            return
        raise ValueError("In der Datei wurde keine Tabelle mit den Spalten 'Taxon name' und 'MycoBank #' gefunden.")
    finally:
        wb.close()


# ---------- Bilder ----------
ADELAIDE = ["https://mycology.adelaide.edu.au/fungal-descriptions-and-antifungal-susceptibility/dermatophytes/" + g
            for g in ("trichophyton", "microsporum", "nannizzia", "epidermophyton", "arthroderma", "paraphyton", "lophophyton")]


def _strip(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def guess_kind(text):
    t = text.lower()
    if re.search(r"tinea|ringworm|patient|lesion|läsion|clinical|klinisch|onychomy[ck]|kerion|kopfhaut|clin\b", t):
        return "klinik"
    if re.search(r"micro(?!spor)|mikro(?!spor)|conidi|konidi|hypha|hyphe|spore|lactophenol|laktophenol|\bsem\b|magnif|vergr|präparat", t):
        return "mikro"
    if re.search(r"reverse|rückseite|unterseite", t):
        return "rueckseite"
    if re.search(r"cultur|kultur|colon|kolonie|thallus|agar|petri|sabouraud|\bsda\b", t):
        return "kultur"
    return "unklar"


def commons_images(name, limit=20):
    with httpx.Client(headers=UA, timeout=40, follow_redirects=True) as c:
        r = c.get(COMMONS, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": limit,
            "gsrsearch": f'"{name}" filetype:bitmap', "prop": "imageinfo",
            "iiprop": "url|mime|extmetadata", "iiurlwidth": 1280})
        r.raise_for_status()
        pages = sorted((r.json().get("query") or {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        if ii.get("mime") not in ("image/jpeg", "image/png", "image/tiff", "image/webp"):
            continue
        meta = {k: _strip(str(v.get("value", ""))) for k, v in (ii.get("extmetadata") or {}).items()}
        cap = f"{p['title'].removeprefix('File:')} – {meta.get('ImageDescription', '')}"[:600]
        yield {"url": ii.get("thumburl") or ii["url"], "caption": cap, "author": meta.get("Artist", "")[:200],
               "license": meta.get("LicenseShortName", ""), "source_url": ii.get("descriptionurl", ""), "kind": guess_kind(cap)}


def _public(url):
    """Nur oeffentliche http(s)-Adressen: die Import-Funktion soll nicht ins Kliniknetz greifen."""
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("Bitte eine vollständige Adresse mit https:// angeben.")
    try:
        infos = socket.getaddrinfo(u.hostname, None)
    except OSError as e:
        raise ValueError(f"Die Adresse {u.hostname} ist nicht erreichbar.") from e
    if any(not ipaddress.ip_address(i[4][0].split("%")[0]).is_global for i in infos):
        raise ValueError("Adressen im internen Netz werden nicht importiert.")


def fetch(url, limit=MAX_IMG):
    with httpx.Client(headers=UA, timeout=60) as c:
        for _ in range(5):
            _public(url)
            with c.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers["location"])
                    continue
                r.raise_for_status()
                buf = bytearray()
                for chunk in r.iter_bytes():
                    buf += chunk
                    if len(buf) > limit:
                        raise ValueError("Datei zu groß.")
                return bytes(buf), url, r.headers.get("content-type", "")
    raise ValueError("Zu viele Weiterleitungen.")


class _Page(HTMLParser):
    """Sammelt Bilder und ordnet sie der zuletzt genannten bekannten Art zu."""
    def __init__(self, base, names):
        super().__init__(convert_charrefs=True)
        self.base, self.names, self.items, self.last, self.head, self.skip = base, names, [], None, "", 0
        self.in_head, self.cap, self.nach = 0, None, False

    def species(self, text):
        low = re.sub(r"\s+", " ", text).lower()
        hits = [(low.rfind(n.lower()), n) for n in self.names if n.lower() in low]
        return max(hits, key=lambda h: (h[0], len(h[1])))[1] if hits else None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in ("script", "style", "nav", "footer"):
            self.skip += 1
        elif re.fullmatch(r"h[1-6]|summary|button", tag):
            self.in_head, self.head, self.nach = 1, "", False
        elif tag == "figcaption":
            self.cap = ""
        elif tag == "img" and not self.skip:
            src = a.get("data-src") or a.get("src") or ""
            if src.startswith("data:") or re.search(r"logo|icon|sprite|\.svg", src, re.I) or not src:
                return
            alt = _strip(a.get("alt") or a.get("title") or "")
            self.items.append({"url": urljoin(self.base, src), "caption": alt, "species": self.species(alt) or self.last, "nach": "", "sicher": bool(self.species(alt))})
            self.nach = True

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer") and self.skip:
            self.skip -= 1
        elif re.fullmatch(r"h[1-6]|summary|button", tag) and self.in_head:
            self.in_head = 0
            self.last = self.species(self.head) or self.last
        elif tag == "figcaption" and self.cap is not None:
            if self.items:
                it = self.items[-1]
                it["caption"] = _strip(f"{it['caption']} {self.cap}")
                if self.species(self.cap):
                    it["species"], it["sicher"] = self.species(self.cap), True
            self.cap, self.nach = None, False

    def handle_data(self, data):
        # Unterschriften stehen oft als gewoehnlicher Absatz direkt unter dem Bild
        if self.nach and not self.skip and self.cap is None and self.items:
            it = self.items[-1]
            it["nach"] = (it["nach"] + data)[:300]
            if len(it["nach"].strip()) > 160:
                self.nach = False
        if self.in_head:
            self.head += data
        if self.cap is not None:
            self.cap += data


def page_images(url, names):
    raw, final, _ = fetch(url, 8_000_000)
    p = _Page(final, names)
    p.feed(raw.decode("utf-8", "replace"))
    host = urlparse(final).hostname or ""
    ade = host == "mycology.adelaide.edu.au"
    seen = set()
    for it in p.items:
        if it["url"] in seen:
            continue
        seen.add(it["url"])
        nach = _strip(it.pop("nach", ""))
        if nach and nach.lower() not in it["caption"].lower():
            first = re.split(r"(?<=[.!?])\s", nach)[0][:200]   # nur der erste Satz ist die Unterschrift
            if not it["sicher"]:   # Alt-Text und Bildunterschrift gehen vor, die Ueberschrift ist nur Rueckfall
                it["species"] = p.species(first) or it["species"]
            it["caption"] = _strip(f"{it['caption']} – {first}") if it["caption"] else first
        cap = it["caption"]
        it.pop("sicher", None)
        yield {**it, "caption": cap[:600], "source_url": final,
               "kind": guess_kind(cap + " " + re.sub(r"cult(?=\W)", "culture", urlparse(it["url"]).path.rsplit("/", 1)[-1])),
               "author": "Mycology Online, Adelaide University" if ade else host,
               "license": "CC BY-NC 4.0 (sofern kein Dritter genannt)" if ade else "ungeklärt"}


def polite_pause():
    time.sleep(0.7)


def bright_field(im):
    """Findet das helle Gesichtsfeld eines Mikroskopfotos -> (x, y, w, h) als Anteile oder None."""
    im = im.convert("L")
    im.thumbnail((240, 240))
    a = np.asarray(im, dtype=np.float32)
    lo, hi = np.percentile(a, 5), np.percentile(a, 95)
    if hi - lo < 60:
        return None   # gleichmaessig hell: kein dunkler Rand
    m = a > (lo + hi) / 2
    cols, rows = np.where(m.mean(0) > .08)[0], np.where(m.mean(1) > .08)[0]
    if not len(cols) or not len(rows):
        return None
    H, W = a.shape
    x, y, x2, y2 = cols[0] / W, rows[0] / H, (cols[-1] + 1) / W, (rows[-1] + 1) / H
    # nur vorschlagen, wenn der Bereich gut gefuellt ist und sich das Zuschneiden lohnt
    if m[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1].mean() < .6 or not .08 < (x2 - x) * (y2 - y) < .9:
        return None
    return round(float(x), 4), round(float(y), 4), round(float(x2 - x), 4), round(float(y2 - y), 4)


# ---------- Pilzgalerie von labopart ----------
LABOPART = "https://labopart.de/unser-labor/fachbereiche/mykologie/pilzgalerie/"


class _Gallery(HTMLParser):
    """Sammelt Links und Bilder samt Alt-Text."""
    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base, self.links, self.imgs = base, [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and a.get("href"):
            self.links.append(urljoin(self.base, a["href"]).split("#")[0])
        elif tag == "img":
            src = a.get("data-src") or a.get("src") or ""
            if src and not src.startswith("data:"):
                self.imgs.append((urljoin(self.base, src), _strip(a.get("alt") or "")))


def _original(url):
    """Vorschaubilder des Redaktionssystems auf die Originaldatei zurueckfuehren."""
    m = re.match(r"(.*/)filer_public_thumbnails/(filer_public/.+?\.\w+)__", url)
    return m.group(1) + m.group(2) if m else url


def labopart_pages():
    raw, final, _ = fetch(LABOPART, 8_000_000)
    p = _Gallery(final)
    p.feed(raw.decode("utf-8", "replace"))
    root = final.rstrip("/") + "/"
    out = []
    for u in p.links:
        slug = u.rstrip("/")[len(root):] if u.startswith(root) else ""
        if re.fullmatch(r"[a-z]+(-[a-z]+)+", slug) and slug not in dict(out):
            out.append((slug, root + slug))
    return out


def labopart_images(slug, url):
    """Bilder einer Artseite. Die Art steht in der Adresse, die Bildart in der Bildunterschrift."""
    name = slug.replace("-", " ").capitalize()
    genus = name.split()[0].lower()
    raw, final, _ = fetch(url, 8_000_000)
    p = _Gallery(final)
    p.feed(raw.decode("utf-8", "replace"))
    seen = set()
    for src, alt in p.imgs:
        src = _original(src)
        # Logo und Fusszeile tragen den Gattungsnamen nicht
        if "/filer_public/" not in src or genus not in alt.lower() or src in seen:
            continue
        seen.add(src)
        yield {"url": src, "species": name, "caption": alt[:600], "kind": guess_kind(re.sub(r"(?i)" + re.escape(name), "", alt)),
               "author": "labopart – Medizinische Laboratorien, Pilzgalerie", "license": "urheberrechtlich geschützt, nur eigener Gebrauch", "source_url": final}
