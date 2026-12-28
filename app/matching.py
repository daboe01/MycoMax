"""Nachvollziehbarer Abgleich: Merkmale gegen Artprofile, plus Bildaehnlichkeit.

Der Punktwert ist KEINE Wahrscheinlichkeit. Jeder Beitrag wird einzeln ausgewiesen.
"""
import math
from collections import defaultdict

import numpy as np

from .traits import KIND_GROUP, TRAITS

P_TYP, P_MGL, P_NEIN = 0.80, 0.35, 0.05
SRC_W = {"user": 1.0, "text": 0.8, "bild": 0.5}   # bestaetigt > Vignettentext > Bildmodell
IMG_W = {"kultur": 0.5, "rueckseite": 0.4, "mikro": 0.8}
MIN_SPECIES = 3   # darunter ist ein Bildranking bedeutungslos


def _p(profile, value):
    if value in profile["typ"]:
        return P_TYP
    if value in profile["mgl"]:
        return P_MGL
    return P_NEIN


def _has(profile):
    return bool(profile and (profile.get("typ") or profile.get("mgl")))


def trait_scores(observed, species):
    """-> {species_id: [Beitrag, ...]}"""
    out = {s["id"]: [] for s in species}
    for trait, obs in observed.items():
        if trait not in TRAITS or not obs.get("values"):
            continue
        title, weight, labels = TRAITS[trait]
        known = [s for s in species if _has(s["traits"].get(trait))]
        if not known:
            continue
        vals = [v for v in obs["values"] if v in labels]
        if not vals:
            continue
        bg = {v: sum(_p(s["traits"][trait], v) for s in known) / len(known) for v in vals}
        w = weight * SRC_W.get(obs.get("src"), 0.5)
        for s in known:
            prof = s["traits"][trait]
            pts = w * sum(math.log(_p(prof, v) / bg[v]) for v in vals) / len(vals)
            fits = [_p(prof, v) for v in vals]
            urteil = "typisch" if min(fits) == P_TYP else "untypisch" if max(fits) == P_NEIN else "möglich"
            out[s["id"]].append({
                "merkmal": trait, "titel": title, "punkte": round(pts, 2), "urteil": urteil, "src": obs.get("src"),
                "beobachtet": [labels[v] for v in vals], "erwartet": [labels[v] for v in prof["typ"] + prof["mgl"] if v in labels]})
    return out


def image_scores(case_imgs, refs):
    """case_imgs/refs: dicts mit id, kind, embedding, embed_model, (species_id).
    -> ({species_id: {gruppe: punkte}}, {case_img_id: [(ref_id, sim)...]})"""
    pts, near = defaultdict(lambda: defaultdict(list)), {}
    for ci in case_imgs:
        grp = KIND_GROUP.get(ci["kind"])
        if not grp or not ci["embedding"]:
            continue
        pool = [r for r in refs if KIND_GROUP.get(r["kind"]) == grp and r["embed_model"] == ci["embed_model"]
                and r["embedding"] and len(r["embedding"]) == len(ci["embedding"])]
        if not pool:
            continue
        m = np.asarray([r["embedding"] for r in pool], dtype=np.float32)
        q = np.asarray(ci["embedding"], dtype=np.float32)
        sims = m @ q / (np.linalg.norm(m, axis=1) * np.linalg.norm(q) + 1e-9)
        order = np.argsort(-sims)
        near[ci["id"]] = [(pool[i]["id"], float(sims[i])) for i in order[:12]]
        by = defaultdict(list)
        for i in order:
            by[pool[i]["species_id"]].append(float(sims[i]))
        if len(by) < MIN_SPECIES:
            continue
        best = {sid: sum(v[:2]) / len(v[:2]) for sid, v in by.items()}
        arr = np.array(list(best.values()))
        sd = arr.std()
        if sd < 1e-6:
            continue
        for sid, v in best.items():
            pts[sid][grp].append(float(np.clip((v - arr.mean()) / sd, -1.5, 2.0)) * IMG_W[grp])
    return {sid: {g: sum(v) / len(v) for g, v in d.items()} for sid, d in pts.items()}, near


def distinguishing(a, b, observed):
    """Noch nicht beobachtete Merkmale, die a und b laut Tabelle trennen."""
    out = []
    for t, (title, weight, labels) in TRAITS.items():
        if observed.get(t, {}).get("values"):
            continue
        pa, pb = a["traits"].get(t), b["traits"].get(t)
        if not (_has(pa) and _has(pb)) or not pa["typ"] or not pb["typ"]:
            continue
        if set(pa["typ"]) & set(pb["typ"]):
            continue
        # Ueberschneidet sich das Typische der einen Art mit dem Moeglichen der anderen, trennt das Merkmal nur meistens
        sicher = not (set(pa["typ"]) & set(pb["mgl"]) or set(pb["typ"]) & set(pa["mgl"]))
        out.append({"merkmal": t, "titel": title, "gewicht": weight, "sicher": sicher,
                    "a": [labels[v] for v in pa["typ"]], "b": [labels[v] for v in pb["typ"]]})
    return sorted(out, key=lambda x: (not x["sicher"], -x["gewicht"]))[:5]


def rank(observed, species, case_imgs, refs):
    ts = trait_scores(observed, species)
    ims, near = image_scores(case_imgs, refs)
    used = sum(1 for t, o in observed.items() if t in TRAITS and o.get("values"))
    rows = []
    for s in species:
        ev = sorted(ts[s["id"]], key=lambda e: -abs(e["punkte"]))
        img = ims.get(s["id"], {})
        tp, ip = sum(e["punkte"] for e in ev), sum(img.values())
        rows.append({"id": s["id"], "name": s["name"], "gruppe": s["gruppe"], "notes": s["notes"], "beleg": s["beleg"],
                     "punkte": round(tp + ip, 2), "merkmalpunkte": round(tp, 2), "bildpunkte": round(ip, 2),
                     "bild": {g: round(v, 2) for g, v in img.items()}, "evidenz": ev,
                     "vergleichbar": len(ev), "beobachtet": used})
    rows.sort(key=lambda r: (-r["punkte"], r["name"]))
    informative = used > 0 or bool(ims)
    by_id = {s["id"]: s for s in species}
    diff = []
    if informative:
        for r in rows[1:4]:
            d = distinguishing(by_id[rows[0]["id"]], by_id[r["id"]], observed)
            diff.append({"a": rows[0]["name"], "b": r["name"], "abstand": round(rows[0]["punkte"] - r["punkte"], 2), "tests": d})
    gap = rows[0]["punkte"] - rows[1]["punkte"] if len(rows) > 1 else 0
    lage = "leer" if not informative else "duenn" if used < 4 else "knapp" if gap < 0.7 else "abgesetzt"
    return {"kandidaten": rows if informative else [], "trennung": diff, "aehnlich": near, "lage": lage,
            "bildvergleich": bool(ims)}
