import hashlib
import io
import os
import re
import tempfile
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool
from pydantic import BaseModel

from . import importers, matching, ollama
from .seed import species_rows
from .traits import KIND_GROUP, KIND_TRAITS, KINDS, TRAITS, clean

try:
    from pillow_heif import register_heif_opener
    register_heif_opener()
except ImportError:
    pass

HERE = Path(__file__).parent
DATA = Path(os.environ.get("MYKO_DATA", HERE.parent / "daten"))
IMG = DATA / "bilder"
DB_URL = os.environ.get("DATABASE_URL", "postgresql://localhost/mykoabgleich")
ALLOWED = set(os.environ.get("MYKO_HOSTS", "localhost,127.0.0.1").split(","))
DEFAULTS = {"vision_model": "qwen3-vl:8b", "text_model": "qwen3-vl:8b", "embed_model": "embeddinggemma-2"}

pool = ConnectionPool(DB_URL, min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row})
# Modelle laufen nacheinander, das schont den Arbeitsspeicher. Downloads laufen getrennt und blockieren sie nicht.
workers = {"modell": ThreadPoolExecutor(1), "netz": ThreadPoolExecutor(3)}
jobs, jobs_lock = {}, threading.Lock()


def q(sql, args=()):
    with pool.connection() as c:
        cur = c.execute(sql, args)
        return cur.fetchall() if cur.description else []


def one(sql, args=(), what="Eintrag"):
    r = q(sql, args)
    if not r:
        raise HTTPException(404, f"{what} nicht gefunden.")
    return r[0]


@asynccontextmanager
async def lifespan(_):
    IMG.mkdir(parents=True, exist_ok=True)
    pool.open(wait=True, timeout=15)
    with pool.connection() as c:
        c.execute((HERE / "schema.sql").read_text())
        for name, gruppe, syn, beleg, notes, tr in species_rows():
            # eigene Aenderungen (edited) bleiben bei Updates erhalten
            c.execute("""INSERT INTO species(name,gruppe,synonyms,beleg,notes,traits) VALUES (%s,%s,%s,%s,%s,%s)
                         ON CONFLICT (name) DO UPDATE SET gruppe=excluded.gruppe, synonyms=excluded.synonyms,
                           beleg=excluded.beleg, notes=excluded.notes, traits=excluded.traits
                         WHERE NOT species.edited""", (name, gruppe, syn, beleg, notes, Jsonb(tr)))
    yield
    for j in jobs.values():
        j["cancel"] = True   # sonst wartet Ctrl+C, bis das Modell fertig ist
    for w in workers.values():
        w.shutdown(wait=False, cancel_futures=True)
    ollama.client.close()
    pool.close()


app = FastAPI(title="Mykoabgleich", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def guard(request: Request, call_next):
    """Keine Anmeldung, daher: nur bekannte Hostnamen, und schreibende Aufrufe nur von der eigenen Seite."""
    host = (urlparse("//" + request.headers.get("host", "")).hostname or "")
    if host not in ALLOWED:
        return JSONResponse({"detail": "Unbekannter Hostname (siehe MYKO_HOSTS)."}, 403)
    origin = request.headers.get("origin")
    if request.method != "GET" and origin and urlparse(origin).netloc != request.headers.get("host"):
        return JSONResponse({"detail": "Fremde Herkunft abgelehnt."}, 403)
    resp = await call_next(request)
    resp.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    if not request.url.path.startswith("/bild/"):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def settings():
    return {**DEFAULTS, **{r["key"]: r["value"] for r in q("SELECT * FROM settings")}}


# ---------- Hintergrundaufgaben ----------
class Cancelled(Exception):
    pass


def start_job(title, fn, key=None, queue="modell"):
    with jobs_lock:
        for j in jobs.values():
            if key and j["key"] == key and j["state"] in ("wartet", "läuft"):
                return j
        jid = uuid.uuid4().hex[:12]
        job = jobs[jid] = {"id": jid, "key": key, "title": title, "state": "wartet", "text": "Wartet …", "warn": [], "cancel": False,
                           "done": None, "total": None, "start": None, "ende": None}
        for old in [k for k, j in jobs.items() if j["state"] in ("fertig", "fehler")][:-20]:
            del jobs[old]

    def progress(t, done=None, total=None):
        if job["cancel"]:
            raise Cancelled
        job.update(text=t, done=done, total=total)

    def run():
        if job["state"] != "wartet":
            return   # schon in der Warteschlange abgebrochen
        job.update(state="läuft", start=time.time())
        try:
            progress("Startet …")
            text = fn(progress, job["warn"]) or "Fertig."
            job.update(state="fertig", text=text)
        except Cancelled:
            job.update(state="fertig", text="Abgebrochen. Bereits Erledigtes bleibt erhalten.")
        except Exception as e:  # noqa: BLE001 - dem Nutzer melden statt still sterben
            if not isinstance(e, (RuntimeError, ollama.OllamaError)):   # erwartbare Meldungen gehoeren nicht ins Terminal
                traceback.print_exc()
            job.update(state="fehler", text=str(e)[:500] or type(e).__name__)
        finally:
            job["ende"] = time.time()
    workers[queue].submit(run)
    return job


def public(job):
    return {**job, "sekunden": round((job["ende"] or time.time()) - job["start"]) if job["start"] else 0,
            "alter": round(time.time() - job["ende"]) if job["ende"] else None}


@app.get("/api/jobs")
def list_jobs():
    return [public(j) for j in list(jobs.values())]


@app.get("/api/jobs/{jid}")
def get_job(jid: str):
    if jid not in jobs:
        raise HTTPException(404, "Aufgabe unbekannt (Server neu gestartet?).")
    return public(jobs[jid])


@app.post("/api/jobs/{jid}/cancel")
def cancel_job(jid: str):
    get_job(jid)
    job = jobs[jid]
    job["cancel"] = True
    with jobs_lock:
        if job["state"] == "wartet":
            job.update(state="fertig", text="Abgebrochen.")
    return public(job)


# ---------- Bilder ----------
def store_image(raw: bytes):
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA", "P"):
                im = im.convert("RGBA")
                bg = Image.new("RGBA", im.size, "white")
                im = Image.alpha_composite(bg, im)
            im = im.convert("RGB")
            im.thumbnail((4000, 4000), Image.LANCZOS)   # genug Reserve, um Konidien herauszuschneiden
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=93)   # ohne EXIF: Aufnahmedaten werden nicht uebernommen
    except Exception as e:
        raise HTTPException(400, "Die Datei ist kein lesbares Bild (JPG, PNG, TIFF, WebP oder HEIC).") from e
    sha = hashlib.sha256(buf.getvalue()).hexdigest()
    (IMG / f"{sha}.jpg").write_bytes(buf.getvalue())
    return f"{sha}.jpg", sha


def drop_file(name):
    if name and not q("SELECT 1 FROM images WHERE file=%s OR orig=%s LIMIT 1", (name, name)):
        (IMG / name).unlink(missing_ok=True)
        (IMG / "klein" / name).unlink(missing_ok=True)


# v aendert sich beim Zuschneiden und umgeht so den Browser-Cache
IMG_COLS = "id, case_id, species_id, status, kind, caption, author, license, source_url, findings, embed_model, left(sha256,8) AS v, orig IS NOT NULL AS beschnitten"


@app.get("/bild/{iid}")
def image_file(iid: int, klein: bool = False):
    r = one("SELECT file FROM images WHERE id=%s", (iid,), "Bild")
    if klein:
        small = IMG / "klein" / r["file"]
        if not small.exists():
            small.parent.mkdir(exist_ok=True)
            with Image.open(IMG / r["file"]) as im:
                im.thumbnail((640, 640), Image.LANCZOS)
                tmp = small.with_name(f"{uuid.uuid4().hex}.tmp")
                im.save(tmp, "JPEG", quality=85)
            tmp.replace(small)
        return FileResponse(small, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})
    return FileResponse(IMG / r["file"], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=86400"})


class Crop(BaseModel):
    x: float
    y: float
    w: float
    h: float


@app.get("/api/images/{iid}/crop-hint")
def crop_hint(iid: int):
    """Vorschlag: bei Mikroskopfotos das helle Gesichtsfeld ohne den dunklen Rand."""
    r = one("SELECT file,kind FROM images WHERE id=%s", (iid,), "Bild")
    if r["kind"] in ("mikro", "nativ"):
        with Image.open(IMG / r["file"]) as im:
            box = importers.bright_field(im)
        if box:
            return dict(zip("xywh", box), gefunden=True)
    return {"x": .05, "y": .05, "w": .9, "h": .9, "gefunden": False}


def _swap_file(im, name, sha, orig):
    q("UPDATE images SET file=%s, sha256=%s, orig=%s, findings=NULL, embedding=NULL, embed_model=NULL WHERE id=%s", (name, sha, orig, im["id"]))
    drop_file(im["file"])
    if im["case_id"]:
        rebuild_case_traits(im["case_id"])


def _cut(im, c: Crop):
    x, y = max(0, min(1, c.x)), max(0, min(1, c.y))
    x2, y2 = max(0, min(1, c.x + c.w)), max(0, min(1, c.y + c.h))
    with Image.open(IMG / im["file"]) as src:
        W, H = src.size
        box = (round(x * W), round(y * H), round(x2 * W), round(y2 * H))
        if box[2] - box[0] < 80 or box[3] - box[1] < 80:
            raise HTTPException(400, "Der Ausschnitt ist zu klein.")
        buf = io.BytesIO()
        src.crop(box).save(buf, "PNG")
    return store_image(buf.getvalue())


@app.post("/api/images/{iid}/crop")
def crop_image(iid: int, c: Crop):
    im = one("SELECT * FROM images WHERE id=%s", (iid,), "Bild")
    name, sha = _cut(im, c)
    _swap_file(im, name, sha, im["orig"] or im["file"])
    return {"ok": True}


class Part(Crop):
    kind: str


@app.post("/api/images/{iid}/part")
def add_part(iid: int, c: Part):
    """Ausschnitt als eigenes Bild: Atlasbilder zeigen oft Kultur und Mikroskopie nebeneinander."""
    im = one("SELECT * FROM images WHERE id=%s", (iid,), "Bild")
    if c.kind not in KINDS or c.kind == "unklar":
        raise HTTPException(400, "Bitte die Bildart des Ausschnitts wählen.")
    name, sha = _cut(im, c)
    if q("SELECT 1 FROM images WHERE sha256=%s AND case_id IS NOT DISTINCT FROM %s", (sha, im["case_id"])):
        raise HTTPException(409, "Diesen Ausschnitt gibt es schon.")
    return one("""INSERT INTO images(case_id,species_id,origin_case,status,kind,file,sha256,caption,author,license,source_url)
                  SELECT case_id,species_id,origin_case,status,%s,%s,%s,caption,author,license,source_url FROM images WHERE id=%s RETURNING id""",
               (c.kind, name, sha, iid))


@app.delete("/api/images/{iid}/crop")
def uncrop_image(iid: int):
    im = one("SELECT * FROM images WHERE id=%s", (iid,), "Bild")
    if im["orig"]:
        _swap_file(im, im["orig"], im["orig"].removesuffix(".jpg"), None)
    return {"ok": True}


class ImagePatch(BaseModel):
    kind: str | None = None
    species_id: int | None = None
    status: str | None = None


@app.patch("/api/images/{iid}")
def patch_image(iid: int, p: ImagePatch):
    im = one("SELECT * FROM images WHERE id=%s", (iid,), "Bild")
    kind = p.kind or im["kind"]
    if kind not in KINDS:
        raise HTTPException(400, "Unbekannte Bildart.")
    status, sid = p.status or im["status"], p.species_id or im["species_id"]
    if im["case_id"]:
        status, sid = "fall", None
        # Bildvektoren haengen nicht von der Bildart ab und bleiben erhalten
        q("UPDATE images SET kind=%s, findings=CASE WHEN kind=%s THEN findings END WHERE id=%s", (kind, kind, iid))
        rebuild_case_traits(im["case_id"])
    else:
        if status not in ("offen", "referenz", "verworfen"):
            raise HTTPException(400, "Unbekannter Status.")
        if status == "referenz" and (not sid or kind == "unklar"):
            raise HTTPException(400, "Zum Übernehmen werden Art und Bildart benötigt.")
        q("UPDATE images SET kind=%s, status=%s, species_id=%s WHERE id=%s", (kind, status, sid, iid))
    return one(f"SELECT {IMG_COLS} FROM images WHERE id=%s", (iid,))


@app.delete("/api/images/{iid}")
def delete_image(iid: int):
    im = one("DELETE FROM images WHERE id=%s RETURNING file, orig, case_id", (iid,), "Bild")
    drop_file(im["file"])
    drop_file(im["orig"])
    if im["case_id"]:
        rebuild_case_traits(im["case_id"])
    return {"ok": True}


# ---------- Faelle ----------
class CaseIn(BaseModel):
    title: str | None = None
    runde: str | None = None
    vignette: str | None = None


@app.get("/api/meta")
def meta():
    return {"traits": {k: {"titel": t, "werte": v} for k, (t, _, v) in TRAITS.items()}, "kinds": KINDS}


@app.get("/api/cases")
def list_cases():
    rows = q("""SELECT c.id, c.title, c.runde, c.created, c.solution_rank, a.name AS answer, s.name AS solution,
                  (SELECT count(*) FROM images i WHERE i.case_id=c.id) AS bilder,
                  (SELECT min(i.id) FROM images i WHERE i.case_id=c.id) AS cover,
                  (SELECT left(i.sha256,8) FROM images i WHERE i.case_id=c.id ORDER BY i.id LIMIT 1) AS cover_v
                FROM cases c LEFT JOIN species a ON a.id=c.answer_id LEFT JOIN species s ON s.id=c.solution_id
                ORDER BY c.runde DESC, c.id""")
    done = [r for r in rows if r["solution"]]
    ranks = [r["solution_rank"] for r in done if r["solution_rank"]]
    return {"cases": rows, "bilanz": {"geloest": len(done), "top1": sum(r == 1 for r in ranks), "top3": sum(r <= 3 for r in ranks),
                                      "eigene": sum(r["answer"] == r["solution"] for r in done)}}


@app.post("/api/cases")
def new_case(c: CaseIn):
    title = (c.title or "").strip()
    if not title:
        raise HTTPException(400, "Bitte eine Bezeichnung angeben.")
    return one("INSERT INTO cases(title,runde,vignette) VALUES (%s,%s,%s) RETURNING id", (title, (c.runde or "").strip(), c.vignette or ""))


@app.get("/api/cases/{cid}")
def get_case(cid: int):
    c = one("SELECT * FROM cases WHERE id=%s", (cid,), "Fall")
    c["images"] = q(f"SELECT {IMG_COLS} FROM images WHERE case_id=%s ORDER BY id", (cid,))
    c["match"] = do_match(c)
    return c


@app.patch("/api/cases/{cid}")
def patch_case(cid: int, p: CaseIn):
    c = one("SELECT * FROM cases WHERE id=%s", (cid,), "Fall")
    q("UPDATE cases SET title=%s, runde=%s, vignette=%s WHERE id=%s",
      ((p.title or "").strip() or c["title"], c["runde"] if p.runde is None else p.runde.strip(),
       c["vignette"] if p.vignette is None else p.vignette, cid))
    return {"ok": True}


@app.delete("/api/cases/{cid}")
def delete_case(cid: int):
    files = q("SELECT file FROM images WHERE case_id=%s UNION SELECT orig FROM images WHERE case_id=%s AND orig IS NOT NULL", (cid, cid))
    one("DELETE FROM cases WHERE id=%s RETURNING id", (cid,), "Fall")
    for f in files:
        drop_file(f["file"])
    return {"ok": True}


@app.post("/api/cases/{cid}/images")
def add_case_images(cid: int, files: list[UploadFile] = File(...), kind: str = Form("unklar")):
    one("SELECT id FROM cases WHERE id=%s", (cid,), "Fall")
    if kind not in KINDS:
        raise HTTPException(400, "Unbekannte Bildart.")
    ids = []
    for f in files:
        name, sha = store_image(f.file.read())
        k = kind if kind != "unklar" else importers.guess_kind((f.filename or "").replace("_", " ").replace("-", " "))
        if q("SELECT 1 FROM images WHERE case_id=%s AND (sha256=%s OR orig=%s)", (cid, sha, name)):
            continue
        ids.append(q("""INSERT INTO images(case_id,status,kind,file,sha256,caption) VALUES (%s,'fall',%s,%s,%s,%s) RETURNING id""",
                     (cid, k, name, sha, (f.filename or "")[:200]))[0]["id"])
    return {"ids": ids}


class TraitSet(BaseModel):
    trait: str
    values: list[str]


@app.put("/api/cases/{cid}/traits")
def set_trait(cid: int, t: TraitSet):
    """Handeingabe schlaegt immer das Modell. Eine leere Liste heisst: Merkmal bewusst nicht werten."""
    if t.trait not in TRAITS:
        raise HTTPException(400, "Unbekanntes Merkmal.")
    vals = clean({t.trait: t.values}).get(t.trait, [])
    r = one("UPDATE cases SET traits = traits || %s WHERE id=%s RETURNING *",
            (Jsonb({t.trait: {"values": vals, "src": "user"}}), cid), "Fall")
    return {"traits": r["traits"], "match": do_match(r)}


@app.delete("/api/cases/{cid}/traits/{trait}")
def reset_trait(cid: int, trait: str):
    one("UPDATE cases SET traits = traits - %s::text WHERE id=%s RETURNING id", (trait, cid), "Fall")
    rebuild_case_traits(cid)
    c = one("SELECT * FROM cases WHERE id=%s", (cid,))
    return {"traits": c["traits"], "match": do_match(c)}


def merge_findings(findings):
    img = {}
    for f in findings:
        for k, vals in clean(f.get("merkmale")).items():
            e = img.setdefault(k, {"values": [], "src": "bild"})
            e["values"] += [v for v in vals if v not in e["values"]]
    for e in img.values():   # "keine" auf einem Bild wird durch einen Fund auf einem anderen widerlegt
        if len(e["values"]) > 1 and "keine" in e["values"]:
            e["values"].remove("keine")
    return img


def rebuild_case_traits(cid, text_traits=None):
    """Handeingaben bleiben; Bildbefunde werden aus den aktuellen Bildern neu zusammengesetzt."""
    with pool.connection() as c:
        old = c.execute("SELECT traits FROM cases WHERE id=%s FOR UPDATE", (cid,)).fetchone()
        if not old:
            return
        old = old["traits"]
        keep = {k: v for k, v in old.items() if v.get("src") == "user"}
        txt = {k: {"values": v, "src": "text"} for k, v in text_traits.items()} if text_traits is not None \
            else {k: v for k, v in old.items() if v.get("src") == "text"}
        img = merge_findings(r["findings"] for r in c.execute(
            "SELECT findings FROM images WHERE case_id=%s AND findings IS NOT NULL ORDER BY id", (cid,)))
        c.execute("UPDATE cases SET traits=%s WHERE id=%s", (Jsonb({**img, **txt, **keep}), cid))


def do_match(case):
    species = q("SELECT id,name,gruppe,notes,beleg,traits FROM species")
    imgs = q("SELECT id,kind,embedding,embed_model FROM images WHERE case_id=%s AND embedding IS NOT NULL", (case["id"],))
    # Bilder aus demselben Fall nie als Referenz: sonst findet der Fall sich selbst
    refs = q("""SELECT id,species_id,kind,embedding,embed_model FROM images r WHERE status='referenz' AND embedding IS NOT NULL
                AND origin_case IS DISTINCT FROM %s
                AND NOT EXISTS (SELECT 1 FROM images f WHERE f.case_id=%s AND f.sha256=r.sha256)""", (case["id"], case["id"])) if imgs else []
    res = matching.rank(case["traits"], species, imgs, refs)
    ids = {rid for v in res["aehnlich"].values() for rid, _ in v}
    info = {r["id"]: r for r in q("""SELECT i.id,i.kind,i.caption,i.author,i.license,i.source_url,i.species_id,left(i.sha256,8) AS v,s.name AS species
                                     FROM images i JOIN species s ON s.id=i.species_id WHERE i.id=ANY(%s)""", (list(ids),))} if ids else {}
    res["aehnlich"] = {k: [{**info[r], "sim": round(s, 3)} for r, s in v if r in info] for k, v in res["aehnlich"].items()}
    return res


@app.post("/api/cases/{cid}/analyse")
def analyse(cid: int, neu: bool = False):
    """Liest nur, was sich seit dem letzten Mal geaendert hat; neu=true liest alles noch einmal."""
    c = one("SELECT * FROM cases WHERE id=%s", (cid,), "Fall")

    def run(progress, warn):
        st = settings()
        imgs = q("SELECT * FROM images WHERE case_id=%s ORDER BY id", (cid,))
        row = one("SELECT vignette,text_read FROM cases WHERE id=%s", (cid,), "Fall")
        if not imgs and not row["vignette"].strip():
            raise RuntimeError("Der Fall hat noch keine Bilder und keinen Text.")
        mark = hashlib.sha256(f"{st['text_model']}\n{row['vignette']}".encode()).hexdigest()
        read_text = bool(row["vignette"].strip()) and (neu or row["text_read"] != mark)
        fresh = lambda i: neu or (i["findings"] or {}).get("modell") != st["vision_model"]  # noqa: E731
        offen = [i for i in imgs if i["kind"] == "unklar"]
        n, ok = 0, 0
        total = 2 * len(offen) + sum(1 for i in imgs if i["kind"] in KIND_TRAITS and fresh(i)) + read_text + 1

        def step(label):
            return lambda s: progress(f"{label}: {s} …", n, total)
        # Fotos vom Handy heissen IMG_1234: die Bildart erkennt das Modell, der Mensch prueft sie
        erkannt = set()
        for i, im in enumerate(offen, 1):
            try:
                kind = ollama.classify_image(st["vision_model"], IMG / im["file"], step(f"Bildart {i} von {len(offen)}"))
                if kind != "unklar" and q("UPDATE images SET kind=%s, findings=%s WHERE id=%s AND kind='unklar' AND file=%s RETURNING id",
                                          (kind, Jsonb({"art_erkannt": True}), im["id"], im["file"])):
                    erkannt.add(im["id"])
                else:
                    warn.append(f"Bild {imgs.index(im) + 1}: Bildart nicht erkannt, bitte von Hand wählen.")
            except ollama.OllamaError as e:
                warn.append(f"Bildart: {e}")
                break   # derselbe Fehler kaeme bei jedem weiteren Bild
            n += 1
        if offen:
            imgs = q("SELECT * FROM images WHERE case_id=%s ORDER BY id", (cid,))
        todo = [i for i in imgs if i["kind"] in KIND_TRAITS and fresh(i)]
        total = n + len(todo) + read_text + 1
        text = None if row["vignette"].strip() else {}
        try:
            for i, im in enumerate(todo, 1):
                try:
                    f = ollama.read_image(st["vision_model"], IMG / im["file"], im["kind"], step(f"Bild {i} von {len(todo)} ({KINDS[im['kind']]})"))
                    f["art_erkannt"] = im["id"] in erkannt or bool((im["findings"] or {}).get("art_erkannt"))
                    # nur speichern, wenn Bildart und Ausschnitt inzwischen nicht geaendert wurden
                    q("UPDATE images SET findings=%s WHERE id=%s AND kind=%s AND file=%s", (Jsonb(f), im["id"], im["kind"], im["file"]))
                    ok += 1
                except ollama.OllamaError as e:
                    warn.append(f"Bild {i} ({KINDS[im['kind']]}): {e}")
                n += 1
            if read_text:
                try:
                    text = ollama.read_vignette(st["text_model"], row["vignette"], step("Vignettentext"))
                    q("UPDATE cases SET text_read=%s WHERE id=%s", (mark, cid))
                    ok += 1
                except ollama.OllamaError as e:
                    warn.append(f"Vignettentext: {e}")
                n += 1
        finally:   # auch nach einem Abbruch bleibt nutzbar, was schon gelesen wurde
            rebuild_case_traits(cid, text)
        progress("Bildähnlichkeit …", n, total)
        try:
            embed_missing("case_id=%s", (cid,), st, lambda t, *_: progress(t, n, total))
        except ollama.OllamaError as e:
            warn.append(f"Bildähnlichkeit: {e}")
        if (todo or read_text) and not ok:
            raise RuntimeError("Es konnte nichts ausgewertet werden.")
        return "Fertig." if todo or read_text else "Nichts Neues zu lesen. Für einen neuen Durchgang „Alles neu lesen“ wählen."
    return start_job(f"Auswertung „{c['title']}“", run, f"case{cid}")


def embed_missing(where, args, st, progress):
    kinds = list(KIND_GROUP)
    rows = q(f"SELECT id,file FROM images WHERE {where} AND kind=ANY(%s) AND (embedding IS NULL OR embed_model IS DISTINCT FROM %s) ORDER BY id",
             (*args, kinds, st["embed_model"]))
    for n, r in enumerate(rows, 1):
        progress(f"Indexiere Bild {n} von {len(rows)} …", n - 1, len(rows))
        q("UPDATE images SET embedding=%s, embed_model=%s WHERE id=%s",
          (ollama.embed_image(st["embed_model"], IMG / r["file"]), st["embed_model"], r["id"]))
    return len(rows)


class Decision(BaseModel):
    answer_id: int | None = None
    solution_id: int | None = None


@app.put("/api/cases/{cid}/decision")
def decide(cid: int, d: Decision):
    c = one("SELECT * FROM cases WHERE id=%s", (cid,), "Fall")
    for sid in (d.answer_id, d.solution_id):
        if sid:
            one("SELECT id FROM species WHERE id=%s", (sid,), "Art")
    rank = c["solution_rank"]
    if d.solution_id != c["solution_id"]:
        rank = None
        if d.solution_id:
            rank = next((i for i, k in enumerate(do_match(c)["kandidaten"], 1) if k["id"] == d.solution_id), None)
    q("UPDATE cases SET answer_id=%s, solution_id=%s, solution_rank=%s WHERE id=%s", (d.answer_id, d.solution_id, rank, cid))
    if not d.solution_id or d.solution_id != c["solution_id"]:
        # Loesung geaendert: bereits uebernommene Referenzen wuerden sonst die falsche Art tragen
        q("UPDATE images SET species_id=%s, status=CASE WHEN %s::int IS NULL THEN 'offen' ELSE status END WHERE origin_case=%s",
          (d.solution_id, d.solution_id, cid))
    return {"solution_rank": rank}


@app.post("/api/cases/{cid}/to-reference")
def to_reference(cid: int):
    c = one("SELECT * FROM cases WHERE id=%s", (cid,), "Fall")
    if not c["solution_id"]:
        raise HTTPException(400, "Bitte zuerst die offizielle Lösung eintragen.")
    n = q("""INSERT INTO images(species_id,origin_case,status,kind,file,sha256,caption,author,license,embedding,embed_model)
             SELECT %s,%s,'referenz',kind,file,sha256,%s,'eigener Ringversuch','nur eigener Gebrauch',embedding,embed_model
             FROM images i WHERE case_id=%s AND kind=ANY(%s)
             AND NOT EXISTS (SELECT 1 FROM images r WHERE r.case_id IS NULL AND r.sha256=i.sha256) RETURNING id""",
          (c["solution_id"], cid, f"{c['runde']} {c['title']}".strip(), cid, [k for k in KINDS if k != "unklar"]))
    return {"neu": len(n)}


# ---------- Modellvergleich ----------
def bench_cases():
    """Aufgeloeste Faelle mit Bildern, dazu ein Fingerabdruck der Eingaben: aendern sie sich, gilt ein altes Ergebnis nicht mehr."""
    out = []
    for c in q("""SELECT c.id,c.title,c.runde,c.vignette,c.solution_id,s.name AS solution FROM cases c
                  JOIN species s ON s.id=c.solution_id ORDER BY c.runde DESC, c.id"""):
        c["imgs"] = q("SELECT file,kind FROM images WHERE case_id=%s AND kind=ANY(%s) ORDER BY id", (c["id"], list(KIND_TRAITS)))
        if c["imgs"]:
            raw = "\n".join([c["vignette"], *(f"{i['file']}:{i['kind']}" for i in c["imgs"])])
            c["hash"] = hashlib.sha256(raw.encode()).hexdigest()
            out.append(c)
    return out


class BenchIn(BaseModel):
    models: list[str]


@app.post("/api/bench")
def run_bench(p: BenchIn):
    models = list(dict.fromkeys(m for m in p.models if m.strip()))
    if not models:
        raise HTTPException(400, "Bitte mindestens ein Modell auswählen.")

    def run(progress, warn):
        cases, done = bench_cases(), {(r["case_id"], r["model"], r["input_hash"]) for r in q("SELECT * FROM bench WHERE fehler=0")}
        # Modelle aussen, Faelle innen: jedes Modell wird nur einmal geladen
        todo = {m: [c for c in cases if (c["id"], m, c["hash"]) not in done] for m in models}
        steps = sum(len(c["imgs"]) + bool(c["vignette"].strip()) for cs in todo.values() for c in cs)
        if not steps:
            return "Alle Ergebnisse sind schon vorhanden."
        n = 0
        for m, cs in todo.items():
            if not cs:
                continue
            try:
                for i, c in enumerate(cs, 1):
                    findings, text, errs, t0 = [], {}, 0, time.monotonic()
                    for im in c["imgs"]:
                        n += 1
                        tick = lambda s, a=n - 1, t=f"{m}, Fall {i} von {len(cs)}": progress(f"{t}: {s} …", a, steps)  # noqa: E731
                        try:
                            findings.append(ollama.read_image(m, IMG / im["file"], im["kind"], tick))
                        except ollama.OllamaError as e:
                            errs += 1
                            warn.append(f"{m}, {c['title']}: {e}")
                    if c["vignette"].strip():
                        n += 1
                        tick = lambda s, a=n - 1, t=f"{m}, Fall {i} von {len(cs)}": progress(f"{t}: {s} …", a, steps)  # noqa: E731
                        try:
                            text = ollama.read_vignette(m, c["vignette"], tick)
                        except ollama.OllamaError as e:
                            errs += 1
                            warn.append(f"{m}, {c['title']}, Text: {e}")
                    traits = {**merge_findings(findings), **{k: {"values": v, "src": "text"} for k, v in text.items()}}
                    q("""INSERT INTO bench(case_id,model,input_hash,traits,seconds,fehler) VALUES (%s,%s,%s,%s,%s,%s)
                         ON CONFLICT (case_id,model) DO UPDATE SET input_hash=excluded.input_hash, traits=excluded.traits,
                           seconds=excluded.seconds, fehler=excluded.fehler, created=now()""",
                      (c["id"], m, c["hash"], Jsonb(traits), time.monotonic() - t0, errs))
            finally:
                ollama.unload(m)   # Speicher frei machen, bevor das naechste grosse Modell kommt
        return "Modellvergleich fertig."
    return start_job("Modellvergleich", run, "bench")


@app.get("/api/bench")
def get_bench():
    cases, species = bench_cases(), q("SELECT id,name,gruppe,notes,beleg,traits FROM species")
    cur = {c["id"]: c for c in cases}
    cells = {}
    for r in q("SELECT * FROM bench ORDER BY model"):
        c = cur.get(r["case_id"])
        if not c or c["hash"] != r["input_hash"]:
            continue
        # Nur Merkmale, keine Bildaehnlichkeit und keine Handeingaben: so zaehlt allein, was das Modell abliest
        ks = matching.rank(r["traits"], species, [], [])["kandidaten"]
        rank = next((i for i, k in enumerate(ks, 1) if k["id"] == c["solution_id"]), None)
        cells.setdefault(r["model"], {})[r["case_id"]] = {
            "rank": rank, "erster": ks[0]["name"] if ks else None, "seconds": round(r["seconds"], 1), "fehler": r["fehler"],
            "traits": {k: v["values"] for k, v in r["traits"].items()}}
    # Gewertet werden nur Faelle, die jedes Modell vollstaendig gelesen hat
    # (ein Modell ohne einen einzigen vollstaendigen Fall blockiert die Wertung der anderen nicht)
    valid = {m for m, cs in cells.items() if any(x["fehler"] == 0 for x in cs.values())}
    common = [c["id"] for c in cases if valid and all(cells[m].get(c["id"], {"fehler": 1})["fehler"] == 0 for m in valid)]
    summary = []
    for m, cs in cells.items():
        rk = [cs[i]["rank"] for i in common] if m in valid else []
        summary.append({"model": m, "gewertet": m in valid, "faelle": len(cs), "fehler": sum(x["fehler"] for x in cs.values()),
                        "top1": sum(r == 1 for r in rk), "top3": sum(bool(r) and r <= 3 for r in rk),
                        "mrr": sum(1 / r for r in rk if r) / len(rk) if rk else 0,
                        "sekunden": round(sum(x["seconds"] for x in cs.values()) / len(cs))})
    summary.sort(key=lambda s: (-s["top1"], -s["top3"], -s["mrr"], s["sekunden"]))
    job = next((j for j in jobs.values() if j["key"] == "bench" and j["state"] in ("wartet", "läuft")), None)
    return {"cases": [{k: c[k] for k in ("id", "title", "runde", "solution")} for c in cases], "gewertet": common,
            "modelle": summary, "zellen": cells, "job": public(job) if job else None}


@app.delete("/api/bench")
def drop_bench(model: str):
    q("DELETE FROM bench WHERE model=%s", (model,))
    return {"ok": True}


# ---------- Referenz ----------
@app.get("/api/species")
def list_species():
    return q("""SELECT s.id,s.name,s.gruppe,s.synonyms,s.notes,s.beleg,s.edited,s.traits,
                  (SELECT count(*) FROM images i WHERE i.species_id=s.id AND i.status='referenz') AS refs,
                  (SELECT count(*) FROM images i WHERE i.species_id=s.id AND i.status='offen') AS offen
                FROM species s ORDER BY s.gruppe, s.name""")


@app.get("/api/species/{sid}")
def get_species(sid: int):
    s = one("SELECT * FROM species WHERE id=%s", (sid,), "Art")
    s["images"] = q(f"SELECT {IMG_COLS}, embedding IS NOT NULL AS indexiert FROM images WHERE species_id=%s AND status='referenz' ORDER BY kind,id", (sid,))
    s["mycobank"] = mb_lookup(s["name"])
    return s


class SpeciesIn(BaseModel):
    name: str
    gruppe: str
    synonyms: list[str] = []
    notes: str = ""
    traits: dict = {}


def _species_vals(s: SpeciesIn):
    if not s.name.strip() or not s.gruppe.strip():
        raise HTTPException(400, "Name und Gruppe werden benötigt.")
    tr = {}
    for k, v in s.traits.items():
        if k in TRAITS and isinstance(v, dict):
            typ, mgl = clean({k: v.get("typ", [])}).get(k, []), clean({k: v.get("mgl", [])}).get(k, [])
            if typ or mgl:
                tr[k] = {"typ": typ, "mgl": [m for m in mgl if m not in typ]}
    return s.name.strip(), s.gruppe.strip(), [x.strip() for x in s.synonyms if x.strip()], s.notes.strip(), Jsonb(tr)


@app.post("/api/species")
def add_species(s: SpeciesIn):
    v = _species_vals(s)
    if q("SELECT 1 FROM species WHERE lower(name)=lower(%s)", (v[0],)):
        raise HTTPException(409, "Diese Art gibt es schon.")
    return one("INSERT INTO species(name,gruppe,synonyms,notes,traits,edited) VALUES (%s,%s,%s,%s,%s,true) RETURNING id", v)


@app.put("/api/species/{sid}")
def put_species(sid: int, s: SpeciesIn):
    name, *rest = _species_vals(s)
    # Der Name bleibt fest: ueber ihn laufen Aktualisierungen der mitgelieferten Tabelle
    return one("UPDATE species SET gruppe=%s,synonyms=%s,notes=%s,traits=%s,edited=true WHERE id=%s RETURNING id", (*rest, sid), "Art")


@app.post("/api/species/{sid}/images")
def add_ref_images(sid: int, files: list[UploadFile] = File(...), kind: str = Form(...), license: str = Form(""), source: str = Form("")):
    one("SELECT id FROM species WHERE id=%s", (sid,), "Art")
    if kind not in KINDS or kind == "unklar":
        raise HTTPException(400, "Bitte die Bildart angeben.")
    n = 0
    for f in files:
        n += save_ref(f.file.read(), dict(species_id=sid, kind=kind, caption=(f.filename or "")[:200], license=license or "eigenes Bild", author=source), "referenz")
    return {"neu": n}


def save_ref(raw, m, status="offen"):
    name, sha = store_image(raw)
    if q("SELECT 1 FROM images WHERE case_id IS NULL AND sha256=%s", (sha,)):
        return 0
    q("""INSERT INTO images(species_id,status,kind,file,sha256,caption,author,license,source_url,remote) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
      (m.get("species_id"), status, m["kind"], name, sha, m.get("caption", ""), m.get("author", ""), m.get("license", ""), m.get("source_url", ""), m.get("remote")))
    return 1


@app.get("/api/review")
def review():
    return q(f"SELECT {IMG_COLS} FROM images WHERE status='offen' ORDER BY species_id NULLS LAST, id LIMIT 60")


@app.post("/api/review/accept")
def accept_all(ids: list[int]):
    """Uebernimmt die angezeigten Bilder, bei denen Art und Bildart feststehen."""
    n = q("UPDATE images SET status='referenz' WHERE id=ANY(%s) AND status='offen' AND species_id IS NOT NULL AND kind<>'unklar' RETURNING id", (ids,))
    return {"neu": len(n)}


class CommonsIn(BaseModel):
    species_ids: list[int] = []


@app.post("/api/import/commons")
def import_commons(p: CommonsIn):
    def run(progress, warn):
        sp = q("SELECT id,name,synonyms FROM species WHERE %s OR id=ANY(%s) ORDER BY name", (not p.species_ids, p.species_ids))
        total = 0
        for n, s in enumerate(sp, 1):
            names = [s["name"].removesuffix(" sp.")] + s["synonyms"][:1]
            seen = set()
            for nm in names:
                progress(f"{s['name']} ({n} von {len(sp)}), bisher {total} neue Bilder …", n - 1, len(sp))
                try:
                    for im in importers.commons_images(nm, 12):
                        if im["source_url"] in seen or q("SELECT 1 FROM images WHERE source_url=%s AND source_url<>'' LIMIT 1", (im["source_url"],)):
                            continue
                        seen.add(im["source_url"])
                        importers.polite_pause()
                        raw, _, _ = importers.fetch(im["url"])
                        total += save_ref(raw, {**im, "species_id": s["id"]})
                except Exception as e:  # noqa: BLE001 - eine Art darf den Lauf nicht stoppen
                    warn.append(f"{nm}: {getattr(e, 'detail', None) or e}"[:200])
                importers.polite_pause()
        return f"{total} neue Bilder liegen zur Prüfung bereit."
    return start_job("Import aus Wikimedia Commons", run, "commons", "netz")


@app.post("/api/import/labopart")
def import_labopart():
    def run(progress, warn):
        progress("Lade die Übersicht …")
        pages = importers.labopart_pages()
        if not pages:
            raise RuntimeError("Auf der Übersichtsseite wurden keine Artseiten gefunden. Vermutlich wurde die Webseite umgebaut.")
        known = {}
        for s in q("SELECT id,name,synonyms FROM species"):
            for nm in [s["name"], *s["synonyms"]]:
                known.setdefault(nm.lower(), s["id"])
        total = neue = gefunden = 0
        for n, (slug, url) in enumerate(pages, 1):
            progress(f"Seite {n} von {len(pages)}, bisher {total} neue Bilder …", n - 1, len(pages))
            try:
                importers.polite_pause()
                for im in importers.labopart_images(slug, url):
                    gefunden += 1
                    if q("SELECT 1 FROM images WHERE case_id IS NULL AND remote=%s LIMIT 1", (im["url"],)):
                        continue
                    sid = known.get(im["species"].lower())
                    if not sid:   # Art fehlt in der Tabelle: ohne Merkmale anlegen, sie zaehlt dann ueber die Bildaehnlichkeit
                        sid = known[im["species"].lower()] = one(
                            "INSERT INTO species(name,gruppe,notes) VALUES (%s,'Dermatophyt',%s) RETURNING id",
                            (im["species"], "Aus der Pilzgalerie von labopart übernommen. Noch ohne Merkmalsprofil."))["id"]
                        neue += 1
                    importers.polite_pause()
                    raw, _, _ = importers.fetch(im["url"])
                    total += save_ref(raw, {**im, "remote": im["url"], "species_id": sid})
            except Exception as e:  # noqa: BLE001 - eine Seite darf die anderen nicht stoppen
                warn.append(f"{slug}: {getattr(e, 'detail', None) or e}"[:200])
        if not gefunden and not warn:
            raise RuntimeError("Die Artseiten enthielten keine erkennbaren Bilder. Vermutlich wurde die Webseite umgebaut.")
        return f"{total} neue Bilder liegen zur Prüfung bereit ({gefunden} gefunden)." + (f" {neue} {'Art' if neue == 1 else 'Arten'} neu angelegt (noch ohne Merkmalsprofil)." if neue else "")
    return start_job("Import Pilzgalerie labopart", run, "labopart", "netz")


class PageIn(BaseModel):
    url: str = ""   # leer = alle Dermatophyten-Seiten von Mycology Online


@app.post("/api/import/page")
def import_page(p: PageIn):
    def run(progress, warn):
        names = {}
        for s in q("SELECT id,name,synonyms FROM species"):
            g, _, e = s["name"].partition(" ")
            for nm in [s["name"], *s["synonyms"], f"{g[0]}. {e}"]:
                names.setdefault(nm, s["id"])
        urls, items = [p.url.strip()] if p.url.strip() else importers.ADELAIDE, []
        for i, u in enumerate(urls):
            progress(f"Lade Seite {i + 1} von {len(urls)} …", i, len(urls))
            try:
                items += importers.page_images(u, list(names))
            except Exception as e:  # noqa: BLE001 - eine Seite darf die anderen nicht stoppen
                if len(urls) == 1:
                    raise
                warn.append(f"{u.rsplit('/', 1)[-1]}: {e}"[:200])
        total = 0
        for n, im in enumerate(items, 1):
            progress(f"Bild {n} von {len(items)} …", n - 1, len(items))
            try:
                if q("SELECT 1 FROM images WHERE case_id IS NULL AND remote=%s LIMIT 1", (im["url"],)):
                    continue
                importers.polite_pause()
                raw, _, _ = importers.fetch(im["url"])
                total += save_ref(raw, {**im, "remote": im["url"], "species_id": names.get(im["species"])})
            except Exception as e:  # noqa: BLE001
                warn.append(f"{im['url'].rsplit('/', 1)[-1][:60]}: {getattr(e, 'detail', None) or e}"[:200])
        return f"{total} neue Bilder liegen zur Prüfung bereit ({len(items)} gefunden)."
    return start_job("Import von Webseite", run, "page", "netz")


@app.post("/api/reindex")
def reindex():
    def run(progress, _):
        n = embed_missing("status='referenz'", (), settings(), progress)
        return f"{n} Bilder neu indexiert." if n else "Der Index ist aktuell."
    return start_job("Bildindex", run, "index")


# ---------- MycoBank ----------
def load_mycobank(path, progress):
    # In eine neue Tabelle laden und erst am Ende tauschen: waehrenddessen bleibt der alte Stand durchsuchbar
    with pool.connection() as c:
        c.execute("CREATE TABLE mycobank_neu (LIKE mycobank)")
        n = 0
        with c.cursor().copy("COPY mycobank_neu(mb,name,authors,rank,year,status,current,synonymy,link) FROM STDIN") as cp:
            for row in importers.mycobank_rows(path):
                cp.write_row(row)
                n += 1
                if n % 5000 == 0:
                    progress(f"{n:,} Namen eingelesen …".replace(",", "."))
        if not n:
            raise ValueError("Die Datei enthält keine Namen.")
        progress("Baue den Suchindex …")
        for name, expr in (("name", "(lower(name))"), ("current", "(lower(current))"), ("trgm", "USING gin (name gin_trgm_ops)")):
            c.execute(f"CREATE INDEX mycobank_neu_{name} ON mycobank_neu {expr}")
        c.execute("ANALYZE mycobank_neu")
        c.execute("DROP TABLE mycobank")
        c.execute("ALTER TABLE mycobank_neu RENAME TO mycobank")
        for name in ("name", "current", "trgm"):
            c.execute(f"ALTER INDEX mycobank_neu_{name} RENAME TO mycobank_{name}")
        c.execute("INSERT INTO settings VALUES ('mycobank_stand', to_char(now(),'YYYY-MM-DD')) ON CONFLICT (key) DO UPDATE SET value=excluded.value")
    return f"{n:,} Namen aus MycoBank indexiert.".replace(",", ".")


@app.post("/api/mycobank/download")
def mb_download():
    def run(progress, _):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "MBList.zip"
            importers.download_mycobank(f, progress)
            progress("Lese die Tabelle …")
            return load_mycobank(f, progress)
    return start_job("MycoBank", run, "mycobank", "netz")


@app.post("/api/mycobank/upload")
def mb_upload(file: UploadFile = File(...)):
    fd, tmp = tempfile.mkstemp(suffix=".zip")
    with os.fdopen(fd, "wb") as f:
        while chunk := file.file.read(1 << 20):
            f.write(chunk)

    def run(progress, _):
        try:
            progress("Lese die Tabelle …")
            return load_mycobank(tmp, progress)
        finally:
            os.unlink(tmp)
    return start_job("MycoBank", run, "mycobank", "netz")


def mb_lookup(name):
    rows = q("SELECT * FROM mycobank WHERE lower(name)=lower(%s) ORDER BY (status ILIKE 'legit%%') DESC NULLS LAST LIMIT 3", (name,))
    if not rows:
        return None
    r = rows[0]
    cur = r["current"] or r["name"]
    syn = q("SELECT DISTINCT name FROM mycobank WHERE lower(current)=lower(%s) AND lower(name)<>lower(%s) ORDER BY name LIMIT 40", (cur, cur))
    return {**r, "current": cur, "syn": [s["name"] for s in syn]}


@app.get("/api/mycobank")
def mb_search(s: str = ""):
    s = s.strip()
    if len(s) < 3:
        return []
    like = s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return q("""SELECT mb,name,authors,rank,year,status,current,link FROM mycobank
                WHERE name ILIKE %s OR name %% %s
                ORDER BY (lower(name)=lower(%s)) DESC, (name ILIKE %s) DESC, similarity(name,%s) DESC, name LIMIT 40""",
             (f"%{like}%", s, s, f"{like}%", s))


# ---------- System ----------
@app.get("/api/status")
def status():
    out = {"settings": settings(), "db": q("""SELECT (SELECT count(*) FROM mycobank) AS mycobank, (SELECT count(*) FROM species) AS arten,
             (SELECT count(*) FROM images WHERE status='referenz') AS refs, (SELECT count(*) FROM images WHERE status='offen') AS offen,
             (SELECT count(DISTINCT species_id) FROM images WHERE status='referenz') AS arten_mit_bild""")[0]}
    out["db"]["ohne_index"] = q("""SELECT count(*) AS n FROM images WHERE status='referenz' AND kind=ANY(%s)
                                   AND (embedding IS NULL OR embed_model IS DISTINCT FROM %s)""",
                                (list(KIND_GROUP), out["settings"]["embed_model"]))[0]["n"]
    try:
        out["ollama"] = {"ok": True, "version": ollama.version(), "models": ollama.models()}
    except ollama.OllamaError as e:
        out["ollama"] = {"ok": False, "fehler": str(e), "models": []}
    return out


class PullIn(BaseModel):
    model: str


@app.post("/api/models/pull")
def pull_model(p: PullIn):
    m = p.model.strip()
    if not re.fullmatch(r"[A-Za-z0-9][\w.\-/]*(:[\w.\-]+)?", m):
        raise HTTPException(400, "Ungültiger Modellname.")

    def run(progress, _):
        progress("Verbinde …")
        ollama.pull(m, progress)
        return "Installiert."
    return start_job(f"Modell {m}", run, f"pull:{m}", "netz")


@app.put("/api/settings")
def put_settings(p: dict[str, str]):
    for k, v in p.items():
        if k in DEFAULTS and v.strip():
            q("INSERT INTO settings VALUES (%s,%s) ON CONFLICT (key) DO UPDATE SET value=excluded.value", (k, v.strip()))
    return settings()


app.mount("/", StaticFiles(directory=HERE / "static", html=True))
