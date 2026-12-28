"""Ollama-Attrappe: prueft das Anfrageformat und liefert feste Antworten."""
import base64, io, json, os, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from PIL import Image
import numpy as np

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, d, code=200):
        b = json.dumps(d).encode(); self.send_response(code); self.send_header("content-length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        self.out({"version": "0.40.4"} if "version" in self.path else {"models": [{"name": "qwen3-vl:8b", "size": 6.2e9}, {"name": "schwach:4b", "size": 3.3e9}, {"name": "kaputt:1b", "size": 1e9}, {"name": "embeddinggemma-2:latest", "size": 1.3e9}]})
    def do_POST(self):
        d = json.loads(self.rfile.read(int(self.headers["content-length"])))
        if self.path == "/api/show":
            return self.out({"capabilities": ["completion", "vision"] if "embedding" not in d["model"] else ["embedding", "vision"]})
        if self.path == "/api/embed":
            im = Image.open(io.BytesIO(base64.b64decode(d["input"][0]["image"]))).convert("RGB").resize((8, 8))
            v = np.asarray(im, float).ravel() / 255 - .5
            return self.out({"embeddings": [(v + 1e-3).tolist()]})
        if self.path == "/api/pull":
            self.send_response(200); self.end_headers()
            for i in range(3):
                self.wfile.write(json.dumps({"digest": "a", "completed": i * 5e8, "total": 1e9}).encode() + b"\n"); self.wfile.flush(); time.sleep(.1)
            self.wfile.write(b'{"status":"success"}\n'); return
        if self.path == "/api/generate":
            print("entladen", d["model"], flush=True); return self.out({"done": True})
        time.sleep(float(os.environ.get("FAKE_DELAY", .25)))
        if "kaputt" in d["model"]: return self.out({"error": "out of memory"}, 500)
        m = d["messages"][-1]
        if "bildart" in d["format"]["properties"]:
            dunkel = sum(Image.open(io.BytesIO(base64.b64decode(m["images"][0]))).convert("RGB").getpixel((3, 3))) < 150
            a = {"bildart": "mikro" if dunkel else "kultur"}
            return self.stream(a) if d.get("stream") else self.out({"message": {"content": json.dumps(a)}})
        props = d["format"]["properties"]["merkmale"]["properties"]; r = {k: [] for k in props}
        if m.get("images"):
            if "farbe" in r: r.update(farbe=["weiss", "UNSINN"], textur=["pudrig"], relief=["flach"])
            if "rueckseite" in r: r.update(rueckseite=["gelb"])
            if "mikro" in r: r.update(mikro=["rund_haufen"], sonder=["spiralhyphen"])
            if "schwach" in d["model"]: r = {k: (["rot"] if k == "rueckseite" else ["tropfen"] if k == "mikro" else []) for k in r}
            a = {"merkmale": r, "beschreibung": "Testbeschreibung der sichtbaren Strukturen.", "bildqualitaet": "gut"}
        else:
            t = m["content"].split("<<<")[1]
            if "Fuß" in t: r["lok"] = ["fuss"]
            if "Urease positiv" in t: r["urease"] = ["pos"]
            a = {"merkmale": r}
        if not d.get("stream"):
            return self.out({"message": {"content": json.dumps(a)}})
        self.stream(a)

    def stream(self, a):
        self.send_response(200); self.end_headers()
        body = json.dumps(a)
        for i in range(0, len(body), 400):   # stueckweise, damit Abbruch waehrend der Antwort pruefbar ist
            self.wfile.write(json.dumps({"message": {"content": body[i:i + 400]}, "done": False}).encode() + b"\n"); self.wfile.flush(); time.sleep(.05)
        self.wfile.write(b'{"message":{"content":""},"done":true,"done_reason":"stop"}\n')

if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 11999), H).serve_forever()
