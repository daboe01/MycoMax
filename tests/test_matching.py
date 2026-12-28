"""Start: .venv/bin/python -m tests.test_matching"""
from app.importers import _Page, guess_kind
from app.matching import rank
from app.seed import species_rows
from app.traits import TRAITS, clean

SP = [dict(id=i, name=n, gruppe=g, notes=o, beleg=b, traits=t) for i, (n, g, s, b, o, t) in enumerate(species_rows())]

def obs(**kw):
    return {k: {"values": v.split(), "src": "user"} for k, v in kw.items()}

def top(n=3, **kw):
    return [k["name"] for k in rank(obs(**kw), SP, [], [])["kandidaten"][:n]]

def test_vocab():
    bad = [(s["name"], k, v) for s in SP for k, p in s["traits"].items() for v in p["typ"] + p["mgl"] if k not in TRAITS or v not in TRAITS[k][2]]
    assert not bad, bad
    assert len({s["name"] for s in SP}) == len(SP)

# Lehrbuchfaelle: (Beobachtung, erwarteter Name, hoechster zulaessiger Platz)
FAELLE = [
    (dict(farbe="weiss", textur="flaumig", rueckseite="rot", mikro="tropfen", urease="neg", haarperf="neg", lok="fuss"), "Trichophyton rubrum", 1),
    (dict(farbe="weiss", textur="flaumig", rueckseite="gelb", makro="spindel_dick", quelle="katze_hund", wood="pos", lok="kapillitium"), "Microsporum canis", 1),
    (dict(farbe="weiss", textur="pudrig", rueckseite="gelb", mikro="tropfen", quelle="igel", urease="neg"), "Trichophyton erinacei", 1),
    (dict(farbe="gelb", rueckseite="gelb", quelle="meerschwein", lok="koerper"), "Trichophyton benhamiae", 1),
    (dict(farbe="weiss", textur="pudrig", mikro="rund_haufen", sonder="spiralhyphen", urease="pos", lok="fuss"), "Trichophyton interdigitale", 1),
    (dict(farbe="weiss", textur="pudrig", mikro="rund_haufen", sonder="spiralhyphen", urease="neg", lok="leiste", region="suedasien"), "Trichophyton indotineae", 1),
    (dict(farbe="gelb gruen", mikro="keine", makro="keule_gruppen", lok="leiste"), "Epidermophyton floccosum", 1),
    (dict(farbe="violett", textur="wachsartig", wachstum="langsam", haar="endothrix", region="afrika"), "Trichophyton violaceum", 1),
    (dict(farbe="orange", rueckseite="orange", sonder="rechtwinklig", haar="endothrix", region="afrika"), "Trichophyton soudanense", 1),
    (dict(textur="samtig", relief="knopf", wachstum="langsam", sonder="chlamydosporen", quelle="rind", lok="bart"), "Trichophyton verrucosum", 1),
    (dict(farbe="beige", textur="pudrig", makro="ellipsoid_duenn", quelle="boden", haarperf="pos"), "Nannizzia gypsea", 1),
    (dict(mikro="variabel", haar="endothrix", thiamin="ja", urease="pos", lok="kapillitium"), "Trichophyton tonsurans", 1),
    (dict(farbe="weiss", mikro="keine", makro="keine", sonder="kamm chlamydosporen", haar="ektothrix", wood="pos", quelle="mensch"), "Microsporum audouinii", 1),
    (dict(farbe="braun", textur="pudrig", sonder="raue_ketten", lok="nagel"), "Scopulariopsis brevicaulis", 1),
    (dict(farbe="grau schwarz", sonder="arthrosporen dunkle_hyphen", lok="nagel"), "Neoscytalidium dimidiatum", 1),
    (dict(textur="hefeartig", farbe="orange", sonder="sprosszellen"), "Rhodotorula mucilaginosa", 1),
    (dict(textur="hefeartig", sonder="sprosszellen pseudohyphen chlamydosporen", lok="intertrigo"), "Candida albicans", 1),
]

def test_faelle():
    for kw, want, k in FAELLE:
        t = top(8, **kw)
        assert want in t[:k], f"{want}: {t}"

def test_neutral():
    assert rank({}, SP, [], [])["lage"] == "leer"
    assert rank({"farbe": {"values": [], "src": "user"}}, SP, [], [])["kandidaten"] == []

def test_trennung():
    d = rank(obs(farbe="weiss", mikro="rund_haufen", sonder="spiralhyphen", lok="fuss leiste"), SP, [], [])["trennung"]
    assert any(x["merkmal"] == "urease" for t in d for x in t["tests"]), d

def test_bild():
    refs = [dict(id=i, species_id=i, kind="mikro", embedding=[1.0, i / 5], embed_model="m") for i in range(5)]
    ci = [dict(id=99, kind="mikro", embedding=[1.0, 0.0], embed_model="m")]
    r = rank({}, SP, ci, refs)
    assert r["kandidaten"][0]["id"] == 0 and r["aehnlich"][99][0][0] == 0
    assert not rank({}, SP, ci, refs[:2])["bildvergleich"]
    assert not rank({}, SP, [dict(ci[0], embed_model="x")], refs)["bildvergleich"]
    assert not rank({}, SP, [dict(ci[0], kind="kultur")], refs)["bildvergleich"]

def test_clean():
    assert clean({"farbe": ["weiss", "x", 3], "boese": ["y"], "urease": "pos"}) == {"farbe": ["weiss"], "urease": ["pos"]}
    assert clean("x") == {}

def test_seite():
    p = _Page("https://e.org/a/", ["Microsporum canis", "Microsporum audouinii"])
    p.feed('<h3>Microsporum canis</h3><img src="b.jpg" alt="culture"><figure><img src="/c.jpg" alt="x"><figcaption>Microsporum audouinii macroconidia</figcaption></figure><nav><img src="n.jpg"></nav><img src="logo.png">')
    assert [(i["url"], i["species"]) for i in p.items] == [("https://e.org/a/b.jpg", "Microsporum canis"), ("https://e.org/c.jpg", "Microsporum audouinii")]
    assert guess_kind("Microsporum canis culture") == "kultur" and guess_kind("Microsporum canis macroconidia") == "mikro"
    # Aufbau wie bei Mycology Online: Gattung im Alt-Text, Art erst im Absatz unter dem Bild oder in der Ueberschrift
    p = _Page("https://e.org/", ["Epidermophyton floccosum", "E. floccosum", "Microsporum canis"])
    p.feed('<h1>Epidermophyton</h1><img src="1.jpg" alt="Epidermophyton clinical"><p>Tinea pedis caused by <em>Epidermophyton floccosum</em>. More text.</p>'
           '<h2>Epidermophyton floccosum</h2><p>Intro.</p><img src="2.jpg" alt="Epidermophyton culture"><p>Culture.</p>'
           '<figure><img src="3.jpg" alt="x"><figcaption>Microsporum canis</figcaption></figure><p>Epidermophyton floccosum is common.</p>')
    assert [i["species"] for i in p.items] == [None, "Epidermophyton floccosum", "Microsporum canis"]
    assert "caused by Epidermophyton floccosum" in " ".join(p.items[0]["nach"].split()) and not p.items[2]["nach"]


def test_labopart():
    from app import importers as I
    seiten = {I.LABOPART: '<a href="/unser-labor/fachbereiche/mykologie/pilzgalerie/microsporum-canis">Weiterlesen</a><a href="/impressum/">x</a>'
                          '<a href="microsporum-canis/">noch einmal</a><a href="/unser-labor/fachbereiche/mykologie/">hoch</a><img src="/media/filer_public/a/b/microsporum_canis_teaser.jpg" alt="Microsporum canis - Kolonie">',
              I.LABOPART + "microsporum-canis": '<img src="/static/logo.png" alt="LABOPART"><h3>Microsporum canis Bodin 1902</h3>'
              '<img src="/media/filer_public/5a/cd/x/microsporum_canis_abb_1.jpg" alt="Abb. 1 Microsporum canis - Primärkultur auf Sabouraud-Glukose-Schrägagar im Reagenzglasröhrchen.">'
              '<img src="/media/filer_public_thumbnails/filer_public/95/76/y/microsporum_canis_abb_3.jpg__800x600_q85.jpg" alt="Abb. 3 Microsporum canis - Leuchtend gelbe Kolonierückseite auf Sabouraud-Glukose-Agar.">'
              '<img src="/media/filer_public/54/d2/z/microsporum_canis_abb_4a.jpg" alt="Abb. 4 a Microsporum canis - Spindelförmige Makrokonidien.">'
              '<img src="/media/filer_public/9/9/standorte.jpg" alt="Standorte labopart">'}
    alt, I.fetch = I.fetch, lambda url, limit=0: (seiten[url.rstrip("/") if url != I.LABOPART else url].encode(), url, "text/html")
    try:
        pages = I.labopart_pages()
        assert pages == [("microsporum-canis", I.LABOPART + "microsporum-canis")], pages
        got = [(i["species"], i["kind"], i["url"].rsplit("/", 1)[-1]) for i in I.labopart_images(*pages[0])]
    finally:
        I.fetch = alt
    assert got == [("Microsporum canis", "kultur", "microsporum_canis_abb_1.jpg"), ("Microsporum canis", "rueckseite", "microsporum_canis_abb_3.jpg"),
                   ("Microsporum canis", "mikro", "microsporum_canis_abb_4a.jpg")], got
    for text, kind in [("Weiße, flauschige Kolonie mit weißem Myzel auf diesem Agar", "kultur"), ("Detail einer Makrokonidie mit Quersepten", "mikro"),
                       ("Weiß-rötlicher, flauschiger Thallus", "kultur"), ("Septierte Hyphen und Chlamydosporen", "mikro"), ("Tinea capitis bei einem Kind", "klinik")]:
        assert I.guess_kind(text) == kind, (text, I.guess_kind(text))


def test_mycobank():
    import io, zipfile, tempfile, openpyxl
    from app.importers import mycobank_rows
    wb = openpyxl.Workbook(); ws = wb.active
    ws.append(["ID", "Taxon name", "Authors", "Rank.Rank name", "Year of effective publication", "Name status", "MycoBank #", "Hyperlink", "Classification", "Current name.Taxon name", "Synonymy"])
    ws.append([1, "Microsporum gypseum", "(E. Bodin) Guiart & Grigoraki", "sp.", 1928, "Legitimate", 277901, '<a href="https://www.mycobank.org/MB/277901">MB</a>', "Fungi", "Nannizzia gypsea", None])
    b = io.BytesIO(); wb.save(b)
    with tempfile.NamedTemporaryFile(suffix=".zip") as f:
        zipfile.ZipFile(f, "w").writestr("MBList.xlsx", b.getvalue()); f.flush()
        assert list(mycobank_rows(f.name)) == [("277901", "Microsporum gypseum", "(E. Bodin) Guiart & Grigoraki", "sp.", "1928", "Legitimate", "Nannizzia gypsea", None, "https://www.mycobank.org/MB/277901")]

if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f(); print("ok", n)
