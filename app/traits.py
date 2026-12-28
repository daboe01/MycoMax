"""Kontrolliertes Merkmalsvokabular. Schluessel sind stabil, Texte frei aenderbar."""

# merkmal: (Titel, Gewicht, {wert: Beschriftung})
TRAITS = {
    "farbe": ("Koloniefarbe (Oberseite)", 0.6, {
        "weiss": "weiß", "creme": "creme", "beige": "beige/sandfarben", "gelb": "gelb",
        "orange": "orange/aprikose", "rosa": "rosa", "rot": "rot", "violett": "violett",
        "braun": "braun", "gruen": "grün/oliv", "grau": "grau", "schwarz": "schwarz"}),
    "textur": ("Koloniestruktur", 0.6, {
        "flaumig": "flaumig/wollig", "samtig": "samtig/wildlederartig", "pudrig": "pudrig/granulär",
        "wachsartig": "wachsartig/glatt", "hefeartig": "hefeartig/cremig"}),
    "relief": ("Kolonierelief", 0.4, {
        "flach": "flach", "radiaer": "radiär gefurcht", "gefaltet": "gefaltet/zerebriform",
        "knopf": "klein, knopfförmig"}),
    "rueckseite": ("Kolonierückseite", 0.8, {
        "farblos": "farblos/hell", "gelb": "gelb", "orange": "orange/aprikose", "rot": "rot/weinrot",
        "braun": "braun", "violett": "violett", "schwarz": "schwarz"}),
    "wachstum": ("Wachstum", 0.7, {
        "schnell": "schnell (< 7 Tage)", "mittel": "mittel (7–14 Tage)", "langsam": "langsam (> 14 Tage)"}),
    "mikro": ("Mikrokonidien", 1.1, {
        "keine": "keine/kaum", "tropfen": "tropfen-/keulenförmig, seitlich an der Hyphe",
        "rund_haufen": "rund, in dichten Haufen/Trauben", "variabel": "variable Größe, teils ballonförmig"}),
    "makro": ("Makrokonidien", 1.2, {
        "keine": "keine/kaum", "zigarre": "zigarrenförmig, glatt, dünnwandig",
        "spindel_dick": "spindelförmig, rau, dickwandig", "ellipsoid_duenn": "ellipsoid, rau, dünnwandig",
        "keule_gruppen": "keulenförmig, glatt, in Gruppen", "zylindrisch_dick": "zylindrisch, glatt, dickwandig, vielzellig",
        "klein_birne": "klein, birnenförmig, meist 2-zellig"}),
    "sonder": ("Besondere Strukturen", 1.2, {
        "spiralhyphen": "Spiralhyphen", "chlamydosporen": "Chlamydosporen", "favisch": "favische Kandelaber/Geweihhyphen",
        "kamm": "Kammhyphen", "bambus": "Bambushyphen", "nodular": "Nodularorgane",
        "rechtwinklig": "rechtwinklige/rückläufige Verzweigung", "arthrosporen": "Arthrosporen",
        "sprosszellen": "Sprosszellen", "pseudohyphen": "Pseudohyphen", "kapsel": "Kapsel",
        "aspergilluskopf": "Konidienköpfchen mit Vesikel", "pinsel": "Pinsel (Penicillus)",
        "raue_ketten": "raue, zitronenförmige Konidien in Ketten", "sichel": "sichelförmige Makrokonidien",
        "muriform": "mauerförmig septierte Konidien", "dunkle_hyphen": "dunkle (melanisierte) Hyphen",
        "sporangien": "Sporangien", "rosetten": "Konidien in Rosetten", "breite_hyphen": "breite, kaum septierte Hyphen"}),
    "urease": ("Urease", 1.0, {"pos": "positiv", "schwach": "schwach/verzögert", "neg": "negativ"}),
    "haarperf": ("Haarperforationstest", 1.0, {"pos": "positiv", "neg": "negativ"}),
    "thiamin": ("Thiaminabhängigkeit", 0.8, {"ja": "ja/teilweise", "nein": "nein"}),
    "cyclo": ("Wachstum auf Cycloheximid-Agar", 0.8, {"ja": "ja", "nein": "nein/gehemmt"}),
    "haar": ("Haarbefall", 1.0, {"endothrix": "Endothrix", "ektothrix": "Ektothrix", "favus": "Favus", "kein": "kein Haarbefall"}),
    "wood": ("Wood-Licht", 0.8, {"pos": "gelbgrüne Fluoreszenz", "neg": "keine Fluoreszenz"}),
    "quelle": ("Infektionsquelle", 1.0, {
        "mensch": "Mensch", "katze_hund": "Katze/Hund", "rind": "Rind", "meerschwein": "Meerschweinchen/Kaninchen",
        "maus": "Maus", "igel": "Igel", "pferd": "Pferd", "schwein": "Schwein", "gefluegel": "Geflügel", "boden": "Erde/Garten"}),
    "lok": ("Lokalisation", 0.6, {
        "kapillitium": "Kapillitium", "bart": "Bart", "gesicht": "Gesicht", "koerper": "Stamm/Extremitäten", "leiste": "Leiste/Gesäß/genital",
        "fuss": "Fuß", "hand": "Hand", "nagel": "Nagel", "intertrigo": "Intertrigo", "schleimhaut": "Schleimhaut", "subkutan": "subkutan/lymphogen"}),
    "region": ("Herkunft/Reise", 0.8, {
        "afrika": "Afrika", "suedasien": "Südasien", "ostasien": "Ost-/Südostasien", "nahost": "Naher Osten",
        "osteuropa": "Osteuropa", "lateinamerika": "Lateinamerika", "pazifik": "Pazifik"}),
}

KINDS = {
    "kultur": "Kultur Oberseite", "rueckseite": "Kultur Rückseite", "kultur_beide": "Kultur Ober- + Rückseite",
    "mikro": "Mikroskopie (Kultur)", "nativ": "Nativpräparat", "klinik": "Klinisches Bild", "unklar": "noch unklar",
}

# Welche Merkmale darf das Vision-Modell aus welcher Bildart ablesen?
KIND_TRAITS = {
    "kultur": ["farbe", "textur", "relief"],
    "rueckseite": ["rueckseite"],
    "kultur_beide": ["farbe", "textur", "relief", "rueckseite"],
    "mikro": ["mikro", "makro", "sonder"],
    "nativ": ["haar", "sonder"],
    "klinik": ["lok"],
}
# Bilder werden nur innerhalb einer Gruppe verglichen.
KIND_GROUP = {"kultur": "kultur", "kultur_beide": "kultur", "rueckseite": "rueckseite", "mikro": "mikro"}


def clean(traits: dict) -> dict:
    """Entfernt alles, was nicht im Vokabular steht (Modellausgaben sind nicht vertrauenswuerdig)."""
    out = {}
    if not isinstance(traits, dict):
        return out
    for k, vals in traits.items():
        if k in TRAITS:
            if isinstance(vals, str):
                vals = [vals]
            if isinstance(vals, list):
                keep = [v for v in dict.fromkeys(x for x in vals if isinstance(x, str)) if v in TRAITS[k][2]]
                if keep:
                    out[k] = keep
    return out


def json_schema(keys, extra=None):
    props = {k: {"type": "array", "items": {"type": "string", "enum": list(TRAITS[k][2])}} for k in keys}
    schema = {"type": "object", "properties": {"merkmale": {"type": "object", "properties": props, "required": list(keys)}},
              "required": ["merkmale"]}
    for k, v in (extra or {}).items():
        schema["properties"][k] = v
        schema["required"].append(k)
    return schema


def legend(keys):
    return "\n".join(f"- {k} ({TRAITS[k][0]}): " + "; ".join(f"{v} = {t}" for v, t in TRAITS[k][2].items()) for k in keys)
