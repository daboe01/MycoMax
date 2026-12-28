const main = document.getElementById("main"), dlg = document.getElementById("dlg"), jobBar = document.getElementById("job");
let META;

// ---------- Hilfen ----------
// Alle Texte gehen als Textknoten ins DOM, nie als HTML: Bildunterschriften stammen aus fremden Quellen.
function h(tag, props = {}, ...kids) {
  const [t, ...cls] = tag.split("."), el = document.createElement(t || "div");
  if (cls.length) el.className = cls.join(" ");
  for (const [k, v] of Object.entries(props || {})) {
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && k !== "list") el[k] = v;
    else if (v !== null && v !== undefined && v !== false) el.setAttribute(k, v);
  }
  el.append(...kids.flat(5).filter(x => x !== null && x !== undefined && x !== false && x !== ""));
  return el;
}
const put = (el, ...kids) => el.replaceChildren(...kids.flat(5).filter(x => x !== null && x !== undefined && x !== false && x !== ""));
const sp = n => h("i.sp", {}, n);
const safeUrl = u => /^https?:\/\//i.test(u || "") ? u : null;
const ext = (u, t) => safeUrl(u) ? h("a", { href: u, target: "_blank", rel: "noopener noreferrer" }, t) : t;

async function api(path, method = "GET", body) {
  const opt = { method };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers = { "content-type": "application/json" }; }
  let r;
  try { r = await fetch(path, opt); } catch { throw new Error("Der Server antwortet nicht. Läuft start.sh noch?"); }
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `Fehler ${r.status}`);
  return d;
}
const mmss = s => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
let balken = null;   // Elemente der laufenden Anzeige: werden fortgeschrieben statt neu gebaut, sonst ruckelt der Balken
function showBar(job) {
  const läuft = job.state === "läuft" || job.state === "wartet", warn = job.warn || [];
  const pct = läuft && job.total ? Math.min(100, Math.round(100 * (job.done || 0) / job.total)) : null;
  const rest = läuft && job.total && job.done > 0 && job.sekunden >= 10 ? job.sekunden * (job.total - job.done) / job.done : null;
  const zeile = [[job.title, job.text].filter(Boolean).join(": "), pct === null ? "" : `${pct} %`, job.sekunden ? mmss(job.sekunden) : "",
    rest === null ? "" : `noch etwa ${rest < 90 ? `${Math.max(5, Math.round(rest / 5) * 5)} s` : `${Math.round(rest / 60)} min`}`].filter(Boolean).join(" · ");
  jobBar.hidden = false; jobBar.className = läuft ? "läuft" : job.state || "fehler";
  if (läuft && balken?.id === job.id) {
    balken.text.textContent = zeile;
    balken.pbar.className = pct === null ? "pbar wandert" : "pbar";
    balken.fill.style.width = `${pct === null ? 100 : Math.max(2, pct)}%`;
    if (job.cancel) { balken.btn.disabled = true; balken.btn.textContent = "Wird beendet …"; }
    return;
  }
  const text = h("span", {}, zeile), fill = bar(pct === null ? 1 : pct / 100), pbar = h("div.pbar", { className: pct === null ? "pbar wandert" : "pbar" }, fill);
  const btn = läuft && job.id ? h("button", { disabled: job.cancel, onclick: e => { e.currentTarget.disabled = true; e.currentTarget.textContent = "Wird beendet …"; api(`/api/jobs/${job.id}/cancel`, "POST").catch(fail); } }, job.cancel ? "Wird beendet …" : "Abbrechen")
    : h("button", { onclick: () => jobBar.hidden = true }, "Schließen");
  balken = läuft && job.id ? { id: job.id, text, pbar, fill, btn } : null;
  put(jobBar, btn, text, läuft ? pbar : "",
    warn.length ? h("ul", {}, warn.slice(0, 6).map(w => h("li", {}, w)), warn.length > 6 ? h("li", {}, `… und ${warn.length - 6} weitere`) : "") : "");
}
const sag = text => showBar({ state: "fertig", text });
const fail = e => { console.error(e); showBar({ state: "fehler", text: e.message }); };
const act = fn => async ev => {
  const b = ev?.currentTarget; if (b?.tagName === "BUTTON") b.disabled = true;
  try { await fn(ev); } catch (e) { fail(e); } finally { if (b) b.disabled = false; }
};
let watching = null;
async function follow(job) {
  if (!job?.id) throw new Error("Interner Fehler: Diese Aktion liefert keine Aufgabe, die sich verfolgen lässt.");
  for (;;) {
    showBar(job);
    if (job.state === "fertig" || job.state === "fehler") return job;
    await new Promise(r => setTimeout(r, 800));
    try { job = await api(`/api/jobs/${job.id}`); }
    catch (e) { showBar({ state: "fehler", title: job.title, text: e.message }); return job; }
  }
}
// Es läuft höchstens eine Aufgabe sichtbar mit; onDone läuft erst, wenn sie fertig ist.
let beobachtet = null;
function watch(job, onDone) {
  if (watching && beobachtet === job.id) return watching;
  const w = (watching || Promise.resolve()).then(() => { beobachtet = job.id; return follow(job); }).then(j => onDone?.(j)).catch(fail)
    .finally(() => { if (watching === w) watching = beobachtet = null; });
  return watching = w;
}
// Nach Neuladen oder Seitenwechsel eine noch laufende Aufgabe wieder anzeigen
async function resume(key, onDone) {
  if (watching) return;
  const alle = (await api("/api/jobs").catch(() => [])).filter(x => !key || x.key === key);
  const j = alle.find(x => x.state === "läuft" || x.state === "wartet");
  if (j) return watch(j, onDone);
  // Während die Seite weg war, ist etwas fertig geworden: das jüngste Ergebnis einmal nachreichen
  const offen = alle.filter(x => x.alter !== null && !sessionStorage.getItem(`job${x.id}`));
  offen.forEach(x => sessionStorage.setItem(`job${x.id}`, "1"));   // ältere nicht später noch einmal zeigen
  const fertig = offen.pop();
  if (fertig && fertig.alter < 180) showBar(fertig);
}
const bildSrc = (im, klein) => `/bild/${im.id}?v=${im.v || 0}${klein ? "&klein=1" : ""}`;
function zoom(im, after) {
  put(dlg, h("img", { src: bildSrc(im), alt: im.caption || "" }),
    h("p.small", {}, im.species ? [sp(im.species), " · "] : "", META.kinds[im.kind], im.caption ? ` · ${im.caption}` : ""),
    im.author || im.license ? h("p.small.mute", {}, [im.author, im.license].filter(Boolean).join(" · "), " ", im.source_url ? ext(im.source_url, "Quelle") : "") : "",
    h("div.row", {}, h("button", { onclick: () => dlg.close() }, "Schließen"),
      after ? h("button", { onclick: () => crop(im, after) }, "Zuschneiden") : "",
      after && im.beschnitten ? h("button", { onclick: act(async () => { await api(`/api/images/${im.id}/crop`, "DELETE"); dlg.close(); await after(); }) }, "Ganzes Bild zurückholen") : ""));
  dlg.showModal();
}
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// Zuschneiden: ziehen zeichnet einen neuen Ausschnitt, ziehen im Ausschnitt verschiebt ihn.
async function crop(im, after) {
  let r = await api(`/api/images/${im.id}/crop-hint`).catch(() => ({ x: .05, y: .05, w: .9, h: .9 }));
  const img = h("img", { src: bildSrc(im), alt: "" });
  const sel = h("div.sel", {}, ["00", "10", "01", "11"].map(e => h("div.griff", { "data-ecke": e })));
  const wrap = h("div.crop", {}, img, sel);
  const draw = () => Object.assign(sel.style, { left: `${r.x * 100}%`, top: `${r.y * 100}%`, width: `${r.w * 100}%`, height: `${r.h * 100}%` });
  const rel = e => { const b = img.getBoundingClientRect(); return { x: clamp((e.clientX - b.left) / b.width, 0, 1), y: clamp((e.clientY - b.top) / b.height, 0, 1) }; };
  let mode = null, von = null, start = null;
  wrap.onpointerdown = e => {
    e.preventDefault(); start = { ...r };
    const ecke = e.target.dataset?.ecke;
    if (ecke) {   // am Griff ziehen: die gegenüberliegende Ecke bleibt stehen
      von = { x: ecke[0] === "1" ? r.x : r.x + r.w, y: ecke[1] === "1" ? r.y : r.y + r.h };
      mode = "neu";
    } else {
      von = rel(e);
      mode = von.x > r.x && von.x < r.x + r.w && von.y > r.y && von.y < r.y + r.h ? "schieben" : "neu";
      if (mode === "neu") { r = { x: von.x, y: von.y, w: 0, h: 0 }; draw(); }
    }
    wrap.setPointerCapture(e.pointerId);
  };
  wrap.onpointermove = e => {
    if (!mode) return;
    const p = rel(e);
    r = mode === "neu" ? { x: Math.min(p.x, von.x), y: Math.min(p.y, von.y), w: Math.abs(p.x - von.x), h: Math.abs(p.y - von.y) }
      : { ...start, x: clamp(start.x + p.x - von.x, 0, 1 - start.w), y: clamp(start.y + p.y - von.y, 0, 1 - start.h) };
    draw();
  };
  wrap.onpointerup = wrap.onpointercancel = () => { mode = null; };
  draw();
  let teile = 0;
  const art = kindSelect("unklar", () => {}), stand = h("span.small.mute", { role: "status" });
  const teil = act(async () => {
    try {
      await api(`/api/images/${im.id}/part`, "POST", { x: r.x, y: r.y, w: r.w, h: r.h, kind: art.value });
      stand.textContent = `${++teile} ${teile === 1 ? "Ausschnitt" : "Ausschnitte"} gespeichert. Für den nächsten den Rahmen verschieben.`;
    } catch (e) { stand.textContent = e.message; }   // der Balken läge hinter dem Dialog
  });
  dlg.addEventListener("close", () => { if (teile) after(); }, { once: true });
  put(dlg, h("h2", {}, "Zuschneiden"),
    h("p.small.mute", {}, r.gefunden ? "Vorgeschlagen ist das helle Gesichtsfeld. " : "", "An den Ecken ziehen ändert die Größe, im Rahmen ziehen verschiebt, außerhalb ziehen zeichnet neu. Das ganze Bild bleibt erhalten und lässt sich zurückholen."),
    wrap,
    h("div.row", { style: "margin-top:12px" },
      h("button.pri", { onclick: act(async () => { await api(`/api/images/${im.id}/crop`, "POST", { x: r.x, y: r.y, w: r.w, h: r.h }); teile = 0; dlg.close(); await after(); }) }, "Zuschneiden"),
      h("button", { onclick: () => dlg.close() }, "Schließen")),
    h("h3", { style: "margin-top:16px" }, "Mehrere Aufnahmen in einem Bild?"),
    h("p.small.mute", {}, "Rahmen um eine Aufnahme legen, Bildart wählen und als eigenes Bild speichern. Das Sammelbild danach entfernen oder verwerfen."),
    h("div.row", {}, art, h("button", { onclick: teil }, "Ausschnitt als eigenes Bild speichern"), stand));
  if (!dlg.open) dlg.showModal();
}
const pic = (im, after) => h("img", { src: bildSrc(im, true), alt: im.caption || META.kinds[im.kind], loading: "lazy", tabIndex: 0,
  onclick: () => zoom(im, after), onkeydown: e => e.key === "Enter" && zoom(im, after) });
const kindSelect = (val, on, skip = []) => h("select", { "aria-label": "Bildart", onchange: e => on(e.target.value) },
  Object.entries(META.kinds).filter(([k]) => !skip.includes(k)).map(([k, t]) => h("option", { value: k, selected: k === val }, t)));
function speciesSelect(list, val, on, empty = "– keine –") {
  const groups = Object.groupBy ? Object.groupBy(list, s => s.gruppe) : list.reduce((a, s) => ((a[s.gruppe] ??= []).push(s), a), {});
  return h("select", { onchange: e => on(e.target.value ? +e.target.value : null) }, h("option", { value: "" }, empty),
    Object.entries(groups).map(([g, ss]) => h("optgroup", { label: g }, ss.map(s => h("option", { value: s.id, selected: s.id === val }, s.name)))));
}
function dropzone(text, on) {
  const inp = h("input", { type: "file", multiple: true, accept: "image/*,.heic,.tif,.tiff", onchange: e => on([...e.target.files]) });
  return h("label.drop", { ondragover: e => { e.preventDefault(); e.currentTarget.classList.add("over"); },
    ondragleave: e => e.currentTarget.classList.remove("over"),
    ondrop: e => { e.preventDefault(); e.currentTarget.classList.remove("over"); on([...e.dataTransfer.files]); } }, text, inp);
}
const form = files => { const f = new FormData(); files.forEach(x => f.append("files", x, x.name || "eingefuegt.png")); return f; };

// ---------- Faelle ----------
async function viewCases() {
  const { cases, bilanz: b } = await api("/api/cases");
  const rounds = [...new Set(cases.map(c => c.runde))];
  put(main, 
    h("div.row.between.head", {}, h("h1", {}, "Fälle"), h("button.pri", { onclick: () => newCase(rounds) }, "Neuer Fall")),
    b.geloest ? h("p.mute", {}, `Bilanz aus ${b.geloest} aufgelösten Fällen: Lösung auf Platz 1 in ${b.top1}, unter den ersten drei in ${b.top3}. Deine Antwort stimmte in ${b.eigene}.`) : "",
    cases.length ? rounds.map(r => h("section.card", {}, h("h2", {}, r || "Ohne Ringversuch"), h("div.imgs", {}, cases.filter(c => c.runde === r).map(c =>
      h("figure", {}, h("a", { href: `#/fall/${c.id}` }, c.cover ? h("img", { src: `/bild/${c.cover}?v=${c.cover_v}&klein=1`, alt: "", loading: "lazy", style: "cursor:pointer" }) : ""),
        h("figcaption", {}, h("a", { href: `#/fall/${c.id}` }, c.title), h("div.mute", {}, c.solution ? ["Lösung: ", sp(c.solution), c.solution_rank ? ` (Platz ${c.solution_rank})` : ""]
          : c.answer ? ["Antwort: ", sp(c.answer)] : `${c.bilder} ${c.bilder === 1 ? "Bild" : "Bilder"}, offen`)))))))
      : h("section.card", {}, h("p", {}, "Noch keine Fälle. Lege für jede Vignette einen Fall an und ziehe die Bilder hinein."),
        h("p.mute", {}, "Beim ersten Start zuerst unter „System“ prüfen, ob Ollama verbunden ist, und unter „Referenz“ Bilder importieren.")));
}
function newCase(rounds) {
  const t = h("input", { name: "title", required: true, placeholder: "z. B. Probe 3" }), r = h("input", { name: "runde", value: rounds[0] || "", placeholder: "z. B. Frühjahr 2027" }), v = h("textarea", { name: "vignette" });
  put(dlg, h("form", { onsubmit: async e => { e.preventDefault(); try {
      const c = await api("/api/cases", "POST", { title: t.value, runde: r.value, vignette: v.value }); dlg.close(); location.hash = `#/fall/${c.id}`; } catch (x) { dlg.close(); fail(x); } } },
    h("h2", {}, "Neuer Fall"), h("label.f", {}, "Bezeichnung", t), h("label.f", {}, "Ringversuch", r), h("label.f", {}, "Text der Vignette", v),
    h("div.row", {}, h("button.pri", {}, "Anlegen"), h("button", { type: "button", onclick: () => dlg.close() }, "Abbrechen"))));
  dlg.showModal(); t.focus();
}

let pasteTarget = null;
document.addEventListener("paste", e => {
  const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith("image/"));
  if (pasteTarget && files.length) { e.preventDefault(); pasteTarget(files); }
});

async function viewCase(id) {
  const [c, species] = await Promise.all([api(`/api/cases/${id}`), api("/api/species")]);
  const reload = async () => {
    if (text.value !== c.vignette) await api(`/api/cases/${id}`, "PATCH", { vignette: text.value }).catch(fail);
    if (location.hash === `#/fall/${id}`) await viewCase(id).catch(fail);
  };
  const upload = async files => { if (!files.length) return; try { await api(`/api/cases/${id}/images`, "POST", form(files)); await reload(); } catch (e) { fail(e); } };
  pasteTarget = upload;
  const right = h("div"), traitsBox = h("div");
  const saveText = async e => { try { await api(`/api/cases/${id}`, "PATCH", { vignette: e.target.value }); c.vignette = e.target.value; } catch (x) { fail(x); } };
  const text = h("textarea", { value: c.vignette, onchange: saveText, "aria-label": "Text der Vignette", placeholder: "Anamnese, Lokalisation, Tierkontakt, Reise, Nährboden, Urease …" });
  const update = d => { c.traits = d.traits; c.match = d.match; drawTraits(); drawMatch(); };

  function drawTraits() {
    const src = { user: "von dir", text: "aus dem Text", bild: "aus dem Bild gelesen, bitte prüfen" };
    put(traitsBox, ...Object.entries(META.traits).map(([k, t]) => {
      const o = c.traits[k], vals = o?.values || [];
      return h("div.trait", {}, h("div.row.between", {}, h("h3", {}, t.titel, " ", o && (vals.length || o.src === "user") ? h(`span.src.${o.src}`, {}, vals.length ? src[o.src] : "nicht gewertet") : ""),
          o?.src === "user" ? h("button.link.small", { onclick: act(async () => update(await api(`/api/cases/${id}/traits/${k}`, "DELETE"))) }, "Zurücksetzen") : ""),
        h("div.chips", {}, Object.entries(t.werte).map(([v, l]) => h("button.chip", { "aria-pressed": String(vals.includes(v)), onclick: act(async () =>
          update(await api(`/api/cases/${id}/traits`, "PUT", { trait: k, values: vals.includes(v) ? vals.filter(x => x !== v) : [...vals, v] }))) }, l))));
    }));
  }
  function drawMatch() {
    const m = c.match, top = m.kandidaten.slice(0, 8), max = Math.max(top[0]?.punkte || 0, .01), open = new Set([...right.querySelectorAll("details.cand[open]")].map(d => +d.dataset.id));
    const lage = { duenn: "Erst wenige Merkmale erfasst. Die Reihenfolge ist noch nicht belastbar.", knapp: "Die ersten Plätze liegen dicht beieinander. Die Trennmerkmale unten entscheiden." }[m.lage];
    put(right, 
      h("section.card", {}, h("h2", {}, "Kandidaten"), lage ? h("p.note", {}, lage) : "",
        top.length ? top.map((k, i) => h("details.cand", { open: open.has(k.id) || (!open.size && i === 0), "data-id": k.id },
          h("summary", {}, h("span.mute.num", {}, i + 1), h("span.nm", {}, sp(k.name)), h("span.bar", {}, bar(k.punkte / max)), h("span.num.small", {}, fmt(k.punkte))),
          h("div.body", {},
            h("div.ev", {}, k.evidenz.map(e => [h("b.num", { className: "num " + (e.punkte > .05 ? "pos" : e.punkte < -.05 ? "neg" : "mute") }, fmt(e.punkte)),
                h("span", {}, `${e.titel}: ${e.beobachtet.join(", ")}`, h("span.mute", {}, e.urteil === "typisch" ? " · typisch" : ` · ${e.urteil}, erwartet: ${e.erwartet.join(", ")}`))]),
              Object.entries(k.bild).map(([g, v]) => [h("b.num", { className: "num " + (v > 0 ? "pos" : "neg") }, fmt(v)), h("span", {}, `Bildähnlichkeit ${META.kinds[g]}`)])),
            h("p.small.mute", {}, `${k.vergleichbar} von ${k.beobachtet} erfassten Merkmalen vergleichbar.`, k.vergleichbar || !k.beobachtet ? (k.beleg ? "" : " Artprofil nicht gegengeprüft.") : " Für diese Art gibt es noch kein Merkmalsprofil."),
            k.notes ? h("p.small", {}, k.notes) : "", h("a.small", { href: `#/art/${k.id}` }, "Artprofil und Referenzbilder"))))
          : h("p.mute", {}, "Noch nichts zu vergleichen. Lade Bilder hoch und starte die Auswertung, oder wähle links Merkmale von Hand."),
        top.length ? h("p.small.mute", { style: "margin-top:12px" }, "Punkte zeigen, wie gut die Merkmale passen. Sie sind keine Wahrscheinlichkeit.") : ""),
      m.trennung.some(t => t.tests.length) ? h("section.card", {}, h("h2", {}, "Was die ersten Plätze trennt"), m.trennung.filter(t => t.tests.length).map(t => h("div.scroll", { style: "margin-bottom:12px" },
        h("table.small", {}, h("tr", {}, h("th", {}, "Noch offen"), h("th", {}, sp(t.a)), h("th", {}, sp(t.b))), t.tests.map(x => h("tr", {}, h("td", {}, x.titel, x.sicher ? "" : h("span.mute", {}, " (trennt nicht immer)")), h("td", {}, x.a.join(", ")), h("td", {}, x.b.join(", ")))))))) : "",
      Object.values(m.aehnlich).some(v => v.length) ? h("section.card", {}, h("h2", {}, "Ähnlichste Referenzbilder"),
        c.images.filter(i => m.aehnlich[i.id]?.length).map(i => h("div.cmp", {}, h("div.small", {}, pic(i), "Dein Bild"),
          h("div.strip", {}, m.aehnlich[i.id].map(r => h("div", {}, pic(r), sp(r.species), h("span.mute", {}, ` ${r.sim.toFixed(2).replace(".", ",")}`)))))),
        m.bildvergleich ? "" : h("p.small.mute", {}, "Für Punkte aus der Bildähnlichkeit werden Referenzbilder von mindestens drei Arten je Bildart benötigt.")) : "",
      c.images.length && !Object.values(m.aehnlich).some(v => v.length) ? h("section.card", {}, h("h2", {}, "Bildähnlichkeit"),
        h("p.mute", {}, "Es gibt noch keine Referenzbilder zum Vergleichen. Unter ", h("a", { href: "#/arten" }, "Referenz"), " lassen sie sich mit einem Klick importieren.")) : "",
      h("section.card", {}, h("h2", {}, "Entscheidung"),
        h("label.f", {}, "Meine Antwort", speciesSelect(species, c.answer_id, v => decide({ answer_id: v }))),
        h("label.f", {}, "Offizielle Lösung (nach der Auflösung)", speciesSelect(species, c.solution_id, v => decide({ solution_id: v }), "– noch offen –")),
        c.solution_id ? h("div", {}, h("p", {}, c.solution_rank ? `Der Abgleich hatte die Lösung auf Platz ${c.solution_rank}.` : "Beim Eintragen gab es noch keinen Abgleich."),
          h("button", { onclick: act(async () => { const r = await api(`/api/cases/${id}/to-reference`, "POST"); sag(r.neu ? `${r.neu} ${r.neu === 1 ? "Bild" : "Bilder"} in die Referenz übernommen.` : "Die Bilder sind schon in der Referenz."); }) }, "Bilder in die Referenz übernehmen")) : ""));
  }
  const decide = async p => { try { Object.assign(c, p); Object.assign(c, await api(`/api/cases/${id}/decision`, "PUT", { answer_id: c.answer_id, solution_id: c.solution_id })); drawMatch(); } catch (e) { fail(e); reload(); } };

  const auswerten = neu => act(async () => {
    await api(`/api/cases/${id}`, "PATCH", { vignette: text.value });
    await watch(await api(`/api/cases/${id}/analyse${neu ? "?neu=true" : ""}`, "POST"), reload);
  });
  main.replaceChildren(
    h("div.row.between.head", {}, h("div", {}, h("h1", {}, c.title), h("span.mute", {}, c.runde)),
      h("div.row", {}, h("button", { onclick: act(async () => { if (confirm(`„${c.title}“ mit allen Bildern löschen?`)) { await api(`/api/cases/${id}`, "DELETE"); location.hash = "#/"; } }) }, "Fall löschen"),
        h("button", { onclick: auswerten(true), title: "Liest auch das, was schon gelesen wurde" }, "Alles neu lesen"),
        h("button.pri", { onclick: auswerten(false) }, "Bilder und Text auswerten"))),
    h("div.case", {}, h("div", {},
      h("section.card", {}, h("h2", {}, "Vignette"), text),
      h("section.card", {}, h("h2", {}, "Bilder"), c.images.some(i => i.kind === "unklar") ? h("p.note", {}, "Bei Bildern ohne Bildart erkennt die Auswertung sie selbst. Sicherer ist es, sie gleich hier zu wählen.") : "",
        h("div.imgs", {}, c.images.map(i => h("figure", {}, pic(i, reload), kindSelect(i.kind, async k => { try { await api(`/api/images/${i.id}`, "PATCH", { kind: k }); await reload(); } catch (e) { fail(e); } }),
          h("figcaption", {}, i.findings?.art_erkannt ? h("p.src.bild", {}, "Bildart vom Modell erkannt, bitte prüfen") : "",
            i.findings?.beschreibung ? h("p", {}, i.findings.beschreibung, i.findings.bildqualitaet === "schlecht" ? " (Bildqualität schlecht)" : "") : "",
            h("div.row", {}, h("button.link", { onclick: () => crop(i, reload) }, i.beschnitten ? "Zuschnitt ändern" : "Zuschneiden"),
              h("button.link", { onclick: act(async () => { await api(`/api/images/${i.id}`, "DELETE"); await reload(); }) }, "Entfernen")))))),
        dropzone("Bilder hierher ziehen, mit ⌘V einfügen oder klicken", upload)),
      h("section.card", {}, h("h2", {}, "Merkmale"), h("p.small.mute", {}, "Anklicken zum Ändern. Deine Angaben zählen mehr als die des Modells und bleiben bei neuer Auswertung erhalten."), traitsBox)), right));
  drawTraits(); drawMatch(); resume(null, reload);
}
const fmt = n => (n > 0 ? "+" : "") + n.toFixed(1).replace(".", ",").replace("-", "−");
// Breite per CSSOM, weil die CSP Inline-Styles im Markup sperrt
const bar = f => { const b = h("b"); b.style.width = `${Math.max(2, Math.min(100, f * 100))}%`; return b; };

// ---------- Referenz ----------
async function viewSpecies() {
  const [list, open] = await Promise.all([api("/api/species"), api("/api/review")]);
  const url = h("input", { placeholder: "https://…", value: "https://mycology.adelaide.edu.au/fungal-descriptions-and-antifungal-susceptibility/dermatophytes/trichophyton", "aria-label": "Adresse der Webseite" });
  const again = () => location.hash === "#/arten" ? viewSpecies().catch(fail) : null, sichern = [];
  const go = p => act(async () => { await watch(await p(), again); });
  resume(null, again);
  put(main, 
    h("div.row.between.head", {}, h("h1", {}, "Referenz"), h("div.row", {}, h("button", { onclick: () => editSpecies(null) }, "Art hinzufügen"),
      h("button.pri", { onclick: go(() => api("/api/reindex", "POST")) }, "Bildindex aktualisieren"))),
    open.length ? h("section.card", { id: "pruefen" }, h("h2", {}, `Bilder prüfen (${open.length}${open.length === 60 ? "+" : ""})`),
      h("p.mute", {}, "Importierte Bilder zählen erst, wenn du Art und Bildart bestätigst."),
      h("div.row", { style: "margin-bottom:12px" }, h("button", { onclick: act(async () => {
        await Promise.all(sichern);   // gerade geänderte Auswahl muss auf dem Server sein
        const { neu } = await api("/api/review/accept", "POST", open.map(i => i.id));
        if (!neu) return sag("Nichts übernommen: Bei den angezeigten Bildern fehlt noch die Art oder die Bildart.");
        await again(); sag(`${neu} ${neu === 1 ? "Bild" : "Bilder"} übernommen.`);
        await watch(await api("/api/reindex", "POST"), again);   // erst mit Index zählen sie im Vergleich
      }) }, "Alle mit Art und Bildart übernehmen"),
        open.some(i => i.kind === "unklar" || !i.species_id) ? h("span.mute.small", {}, "Bilder ohne Art oder Bildart bleiben in der Liste.") : ""),
      h("div.imgs", {}, open.map(i => {
        const fig = h("figure"), state = { kind: i.kind, species_id: i.species_id };
        // sofort sichern, damit die Auswahl auch die Sammelübernahme erreicht
        const keep = p => { Object.assign(state, p); sichern.push(api(`/api/images/${i.id}`, "PATCH", { ...state, status: "offen" }).catch(fail)); };
        const done = status => act(async () => { await api(`/api/images/${i.id}`, "PATCH", { ...state, status }); fig.remove(); });
        fig.append(pic(i, again), speciesSelect(list, i.species_id, v => keep({ species_id: v }), "– Art wählen –"), kindSelect(i.kind, v => keep({ kind: v })),
          h("figcaption", {}, h("p", {}, (i.caption || "").slice(0, 160)), h("p.mute", {}, [i.author, i.license].filter(Boolean).join(" · ").slice(0, 120), " ", i.source_url ? ext(i.source_url, "Quelle") : ""),
            h("div.row", {}, h("button", { onclick: done("referenz") }, "Übernehmen"), h("button", { onclick: done("verworfen") }, "Verwerfen")),
            h("button.link", { onclick: act(() => crop(i, again)) }, "Zuschneiden oder aufteilen")));
        return fig;
      }))) : "",
    h("section.card", {}, h("h2", {}, "Bilder importieren"),
      h("div.row", { style: "margin-bottom:14px" }, h("button", { onclick: go(() => api("/api/import/commons", "POST", { species_ids: [] })) }, "Wikimedia Commons für alle Arten"), h("span.mute.small", {}, "Frei lizenzierte Bilder, dauert einige Minuten.")),
      h("div.row", { style: "margin-bottom:14px" }, h("button.pri", { onclick: go(() => api("/api/import/labopart", "POST")) }, "Pilzgalerie von labopart"), h("span.mute.small", {}, "37 Dermatophyten mit deutschen Bildunterschriften. Urheberrechtlich geschützt: nur für den eigenen Gebrauch, nicht weitergeben.")),
      h("div.row", { style: "margin-bottom:14px" }, h("button", { onclick: go(() => api("/api/import/page", "POST", { url: "" })) }, "Alle Dermatophyten-Seiten von Mycology Online"), h("span.mute.small", {}, "Bilder unter CC BY-NC 4.0.")),
      h("div.row", {}, h("div", { style: "flex:1 1 320px" }, url), h("button", { onclick: go(() => api("/api/import/page", "POST", { url: url.value })) }, "Einzelne Webseite einlesen")),
      h("p.small.mute", { style: "margin-top:8px" }, "Bei anderen Webseiten bitte vorher die Nutzungsbedingungen prüfen.")),
    Object.entries(list.reduce((a, s) => ((a[s.gruppe] ??= []).push(s), a), {})).map(([g, ss]) => h("section.card", {}, h("h2", {}, { Dermatophyt: "Dermatophyten", Hefe: "Hefen", Schimmelpilz: "Schimmelpilze" }[g] || g), h("div.scroll", {}, h("table", {},
      h("tr", {}, h("th", {}, "Art"), h("th", {}, "Frühere Namen"), h("th", {}, "Bilder"), h("th", {}, "Profil")),
      ss.map(s => h("tr", {}, h("td", {}, h("a", { href: `#/art/${s.id}` }, sp(s.name))), h("td.small.mute", {}, s.synonyms.join(", ")), h("td.num", {}, s.refs || "–"),
        h("td.small", {}, s.edited ? "von dir bearbeitet" : s.beleg ? "abgeglichen" : h("span.src.bild", {}, Object.keys(s.traits).length ? "nicht gegengeprüft" : "Profil leer")))))))));
}

async function viewOne(id) {
  const s = await api(`/api/species/${id}`), mb = s.mycobank, state = { kind: "mikro" };
  const up = async files => { if (!files.length) return; try { const f = form(files); f.append("kind", state.kind); await api(`/api/species/${id}/images`, "POST", f); await viewOne(id); await watch(await api("/api/reindex", "POST")); } catch (e) { fail(e); } };
  put(main, 
    h("div.row.between.head", {}, h("div", {}, h("h1", {}, sp(s.name)), h("span.mute", {}, s.gruppe)), h("button", { onclick: () => editSpecies(s) }, "Profil bearbeiten")),
    !Object.keys(s.traits).length ? h("p.note", {}, "Für diese Art gibt es noch kein Merkmalsprofil. Sie zählt im Abgleich bisher nur über die Bildähnlichkeit. Über „Profil bearbeiten“ lässt es sich anlegen.")
    : !s.beleg && !s.edited ? h("p.note", {}, "Dieses Profil stammt aus allgemeinem Lehrbuchwissen und wurde nicht gegen eine Quelle geprüft. Bitte vor Gebrauch durchsehen.") : "",
    h("div.case", {}, h("section.card", {}, h("h2", {}, "Merkmale"), s.notes ? h("p", {}, s.notes) : "",
      h("table.small", {}, Object.entries(META.traits).filter(([k]) => s.traits[k]).map(([k, t]) => h("tr", {}, h("th", {}, t.titel), h("td", {}, s.traits[k].typ.map(v => t.werte[v]).join(", "),
        s.traits[k].mgl.length ? h("span.mute", {}, (s.traits[k].typ.length ? "; " : "") + "möglich: " + s.traits[k].mgl.map(v => t.werte[v]).join(", ")) : "")))),
      s.beleg ? h("p.small", { style: "margin-top:12px" }, "Abgeglichen mit ", ext(s.beleg, "Mycology Online")) : ""),
      h("div", {}, h("section.card", {}, h("h2", {}, "Name nach MycoBank"), mb ? [
          h("p", {}, "Aktueller Name: ", sp(mb.current), mb.current.toLowerCase() !== s.name.toLowerCase() ? h("span.src.bild", {}, " (weicht vom Namen hier ab)") : ""),
          h("p.small.mute", {}, [mb.authors, mb.year, mb.status, mb.mb && `MB ${mb.mb}`].filter(Boolean).join(" · "), " ", ext(mb.link, "Eintrag")),
          mb.syn.length ? h("p.small", {}, "Synonyme: ", mb.syn.join(", ")) : ""] : h("p.mute", {}, "Nicht gefunden oder MycoBank noch nicht importiert (siehe System).")),
        h("section.card", {}, h("h2", {}, "Referenzbilder"), h("div.imgs", {}, s.images.map(i => h("figure", {}, pic(i, async () => { await viewOne(id); await watch(await api("/api/reindex", "POST")); }), h("figcaption", {}, META.kinds[i.kind], h("p.mute", {}, [i.author, i.license].filter(Boolean).join(" · ").slice(0, 120)),
          h("button.link", { onclick: act(async () => { await api(`/api/images/${i.id}`, "DELETE"); await viewOne(id); }) }, "Entfernen"))))),
          h("div.row", { style: "margin-top:14px" }, h("span.small", {}, "Eigene Bilder als"), kindSelect("mikro", v => state.kind = v, ["unklar"])), dropzone("Bilder hierher ziehen oder klicken", up)))));
}

function editSpecies(s) {
  const tr = structuredClone(s?.traits || {});
  const name = h("input", { value: s?.name || "", required: true, disabled: !!s }), grp = h("select", {}, ["Dermatophyt", "Hefe", "Schimmelpilz"].map(g => h("option", { selected: s?.gruppe === g }, g))),
    syn = h("input", { value: (s?.synonyms || []).join(", ") }), notes = h("textarea", { value: s?.notes || "", style: "min-height:70px" }), box = h("div");
  const chip = (k, v, l) => {
    const p = tr[k] ??= { typ: [], mgl: [] }, st = p.typ.includes(v) ? "typ" : p.mgl.includes(v) ? "mgl" : "";
    const b = h("button.chip", { type: "button", "aria-pressed": String(st === "typ"), onclick: () => {
      p.typ = p.typ.filter(x => x !== v); p.mgl = p.mgl.filter(x => x !== v);
      if (!st) p.typ.push(v); else if (st === "typ") p.mgl.push(v);
      const n = chip(k, v, l); b.replaceWith(n); n.focus();
    } }, l, st === "mgl" ? " (möglich)" : "");
    if (st === "mgl") b.classList.add("mgl");
    return b;
  };
  box.append(...Object.entries(META.traits).map(([k, t]) => h("div.trait", {}, h("h3", {}, t.titel), h("div.chips", {}, Object.entries(t.werte).map(([v, l]) => chip(k, v, l))))));
  put(dlg, h("form", { onsubmit: async e => { e.preventDefault(); try {
      const d = { name: s?.name || name.value, gruppe: grp.value, synonyms: syn.value.split(","), notes: notes.value, traits: tr };
      const r = await api(s ? `/api/species/${s.id}` : "/api/species", s ? "PUT" : "POST", d); dlg.close(); s ? await viewOne(s.id) : location.hash = `#/art/${r.id}`; } catch (x) { dlg.close(); fail(x); } } },
    h("h2", {}, s ? "Profil bearbeiten" : "Art hinzufügen"), h("label.f", {}, "Name", name), h("label.f", {}, "Gruppe", grp), h("label.f", {}, "Frühere Namen (mit Komma trennen)", syn), h("label.f", {}, "Hinweis", notes),
    h("p.small.mute", {}, "Klicken wechselt: typisch, möglich, aus. Leere Merkmale zählen beim Abgleich nicht."), box,
    h("div.row", { style: "margin-top:14px" }, h("button.pri", {}, "Speichern"), h("button", { type: "button", onclick: () => dlg.close() }, "Abbrechen"))));
  dlg.showModal();
}

// ---------- MycoBank ----------
async function viewMyco() {
  const st = await api("/api/status"), n = st.db.mycobank, out = h("div.scroll");
  let timer, seq = 0;
  const inp = h("input", { type: "search", placeholder: "Name oder Teil davon, Tippfehler sind erlaubt", "aria-label": "MycoBank durchsuchen", oninput: () => { clearTimeout(timer); timer = setTimeout(async () => {
    const my = ++seq; try { const r = await api(`/api/mycobank?s=${encodeURIComponent(inp.value)}`); if (my !== seq) return;
      put(out, r.length ? h("table", {}, h("tr", {}, ["Name", "Aktueller Name", "Autor, Jahr", "Status", "MycoBank"].map(t => h("th", {}, t))),
        r.map(x => h("tr", {}, h("td", {}, sp(x.name)), h("td", {}, sp(x.current || "–")), h("td.small", {}, [x.authors, x.year].filter(Boolean).join(", ")), h("td.small", {}, x.status || ""), h("td.small", {}, ext(x.link, x.mb || "Eintrag"))))) : inp.value.length > 2 ? h("p.mute", {}, "Kein Treffer.") : ""); } catch (e) { fail(e); } }, 250); } });
  put(main, h("h1.head", {}, "MycoBank"), h("section.card", {}, n ? [h("p.mute", {}, `${n.toLocaleString("de-DE")} Namen lokal indexiert, Stand ${st.settings.mycobank_stand || "unbekannt"}.`), inp, out]
    : h("p", {}, "Die Namensliste ist noch nicht importiert. Das geht unter ", h("a", { href: "#/system" }, "System"), ".")));
  if (n) inp.focus();
}

// ---------- Modellvergleich ----------
async function viewBench() {
  const [b, s] = await Promise.all([api("/api/bench"), api("/api/status")]);
  const here = () => location.hash === "#/vergleich" ? viewBench().catch(fail) : null, o = s.ollama;
  const usable = o.models.filter(m => m.caps.includes("vision") && m.caps.includes("completion"));
  const picked = new Set(usable.length <= 3 ? usable.map(m => m.name) : usable.filter(m => m.name === s.settings.vision_model).map(m => m.name));
  const n = b.gewertet.length, ms = b.modelle.map(m => m.model);
  const detail = c => {
    const label = (k, vs) => vs?.length ? vs.map(v => META.traits[k].werte[v]).join(", ") : "–";
    put(dlg, h("h2", {}, c.title, " · Lösung: ", sp(c.solution)), h("div.scroll", {}, h("table.small", {}, h("tr", {}, h("th", {}, "Abgelesen"), ms.map(m => h("th", {}, m))),
      Object.entries(META.traits).filter(([k]) => ms.some(m => b.zellen[m][c.id]?.traits[k])).map(([k, t]) => h("tr", {}, h("td", {}, t.titel), ms.map(m => h("td", {}, label(k, b.zellen[m][c.id]?.traits[k]))))),
      h("tr", {}, h("td", {}, "Platz 1 im Abgleich"), ms.map(m => h("td", {}, b.zellen[m][c.id]?.erster ? sp(b.zellen[m][c.id].erster) : "–"))))),
      h("p", { style: "margin-top:12px" }, h("a", { href: `#/fall/${c.id}` }, "Fall öffnen")), h("button", { onclick: () => dlg.close() }, "Schließen"));
    dlg.showModal();
  };
  put(main, h("h1.head", {}, "Modellvergleich"),
    h("section.card", {}, h("p", {}, "Jedes Modell liest Bilder und Text deiner aufgelösten Fälle neu. Gezählt wird, auf welchem Platz die offizielle Lösung landet. Deine Korrekturen und die Bildähnlichkeit bleiben außen vor."),
      !b.cases.length ? h("p.note", {}, "Es gibt noch keinen aufgelösten Fall mit Bildern. Lege alte Vignetten als Fälle an, wähle die Bildarten und trage die offizielle Lösung ein. Auswerten musst du sie vorher nicht.")
        : h("p.mute", {}, `${b.cases.length} ${b.cases.length === 1 ? "aufgelöster Fall steht" : "aufgelöste Fälle stehen"} bereit.`),
      !o.ok ? h("p.note", {}, o.fehler) : usable.length ? h("div", { style: "margin-bottom:14px" }, usable.map(m => h("label.check", {}, h("input", { type: "checkbox", checked: picked.has(m.name), onchange: e => e.target.checked ? picked.add(m.name) : picked.delete(m.name) }), m.name, h("span.mute.small", {}, `${m.gb.toFixed(1).replace(".", ",")} GB`)))) : h("p.note", {}, "In Ollama ist noch kein Modell installiert, das Bilder lesen kann."),
      h("button.pri", { disabled: !b.cases.length || !usable.length || !!b.job, onclick: async e => { e.currentTarget.disabled = true; try { watch(await api("/api/bench", "POST", { models: [...picked] }), here); } catch (x) { fail(x); e.target.disabled = false; } } }, "Vergleich starten"),
      h("p.small.mute", { style: "margin-top:10px" }, "Fertige Ergebnisse werden wiederverwendet, nur Neues wird gerechnet. Solange der Vergleich läuft, warten andere Auswertungen.")),
    ms.length ? h("section.card", {}, h("h2", {}, "Ergebnis"),
      n < 10 ? h("p.note", {}, n ? `Gewertet: ${n} ${n === 1 ? "Fall" : "Fälle"}. Das ist zu wenig für ein belastbares Urteil, Unterschiede können Zufall sein.` : "Noch kein Fall wurde von allen Modellen vollständig gelesen.") : h("p.mute", {}, `Gewertet: ${n} Fälle, die alle lauffähigen Modelle vollständig gelesen haben. Ein Vorsprung von ein bis zwei Fällen kann Zufall sein.`),
      h("div.scroll", {}, h("table", {}, h("tr", {}, ["Modell", "Platz 1", "Platz 1 bis 3", "Zeit je Fall", "Lesefehler", ""].map(t => h("th", {}, t))), b.modelle.map(m => h("tr", {}, h("td", {}, m.model),
        h("td.num", {}, n && m.gewertet ? `${m.top1} von ${n}` : "–"), h("td.num", {}, n && m.gewertet ? `${m.top3} von ${n}` : "–"), h("td.num", {}, `${m.sekunden} s`), h("td.num", {}, m.fehler || "–"),
        h("td", {}, h("div.row", {}, m.model === s.settings.vision_model && m.model === s.settings.text_model ? h("span.mute", {}, "in Gebrauch") : h("button", { onclick: act(async () => { await api("/api/settings", "PUT", { vision_model: m.model, text_model: m.model }); await viewBench(); }) }, "Verwenden"),
          h("button.link", { onclick: act(async () => { await api(`/api/bench?model=${encodeURIComponent(m.model)}`, "DELETE"); await viewBench(); }) }, "Ergebnisse löschen")))))))) : "",
    ms.length ? h("section.card", {}, h("h2", {}, "Platz der Lösung je Fall"), h("div.scroll", {}, h("table", {}, h("tr", {}, h("th", {}, "Fall"), h("th", {}, "Lösung"), ms.map(m => h("th", {}, m))),
      b.cases.map(c => h("tr", {}, h("td", {}, h("button.link", { onclick: () => detail(c) }, c.title), h("div.small.mute", {}, c.runde)), h("td", {}, sp(c.solution)),
        ms.map(m => { const z = b.zellen[m][c.id]; return h("td.num", {}, !z ? h("span.mute", {}, "offen") : [z.rank ? h("span", { className: z.rank === 1 ? "pos" : "" }, z.rank) : "nichts erkannt", z.fehler ? h("span.neg.small", {}, " unvollständig") : ""]); })))))) : "");
  if (b.job) watch(b.job, here);
}

// ---------- System ----------
async function viewSystem() {
  const s = await api("/api/status"), o = s.ollama, again = () => location.hash === "#/system" && viewSystem();
  const go = p => act(async () => { await watch(await p(), again); });
  const neu = h("input", { placeholder: "z. B. medgemma2:26b", "aria-label": "Modellname", list: "vorschlaege" });
  const has = n => o.models.some(m => m.name === n || m.name === `${n}:latest`);
  const sel = (key, title, cap) => {
    const fit = o.models.filter(m => cap.every(c => m.caps.includes(c))).map(m => m.name), cur = s.settings[key], there = has(cur);
    return h("label.f", {}, title, h("select", { onchange: async e => { try { await api("/api/settings", "PUT", { [key]: e.target.value }); await viewSystem(); } catch (x) { fail(x); } } },
      [...new Set([cur, ...fit.filter(f => f !== `${cur}:latest`)])].map(n => h("option", { value: n, selected: n === cur }, n + (n === cur && !there ? " (nicht installiert)" : "")))),
      there || !o.ok ? "" : h("span.small.src.bild", {}, `Im Terminal: ollama pull ${cur}`));
  };
  const file = h("input", { type: "file", accept: ".zip,.xlsx", "aria-label": "MBList-Datei", onchange: async e => { const f = new FormData(); f.append("file", e.target.files[0]); try { await watch(await api("/api/mycobank/upload", "POST", f), again); } catch (x) { fail(x); } } });
  resume(null, again);
  put(main, h("h1.head", {}, "System"), h("div.case", {},
    h("section.card", {}, h("h2", {}, "Ollama"), o.ok ? h("p.mute", {}, `Verbunden, Version ${o.version}.`) : h("p.note", {}, o.fehler),
      sel("vision_model", "Bilder lesen", ["vision", "completion"]), sel("text_model", "Vignettentext lesen", ["completion"]), sel("embed_model", "Bildähnlichkeit", ["vision", "embedding"]),
      h("p.small.mute", {}, "Alle Modelle laufen lokal. Nach einem Wechsel des Ähnlichkeitsmodells bitte den Bildindex aktualisieren."),
      h("h3", { style: "margin-top:18px" }, "Modell installieren"),
      h("div.row", {}, h("div", { style: "flex:1 1 200px" }, neu), h("button", { onclick: go(() => api("/api/models/pull", "POST", { model: neu.value })) }, "Laden")),
      h("datalist", { id: "vorschlaege" }, ["medgemma2:26b", "medgemma2:e4b", "embeddinggemma-biomed", "qwen3-vl:8b", "qwen3-vl:4b"].filter(m => !has(m)).map(m => h("option", { value: m }))),
      h("p.small.mute", {}, "Für 32 GB Arbeitsspeicher passen medgemma2:26b zum Lesen und embeddinggemma-biomed für die Bildähnlichkeit.")),
    h("div", {}, h("section.card", {}, h("h2", {}, "MycoBank"), h("p", {}, s.db.mycobank ? `${s.db.mycobank.toLocaleString("de-DE")} Namen, Stand ${s.settings.mycobank_stand}.` : "Noch nicht importiert."),
        h("p", {}, h("button.pri", { onclick: go(() => api("/api/mycobank/download", "POST")) }, s.db.mycobank ? "Liste aktualisieren" : "Liste laden und indexieren")),
        h("label.f", {}, "Oder heruntergeladene Datei MBList.zip wählen", file),
        h("p.small.mute", {}, "MycoBank-Daten: CC BY-NC-ND, also nicht kommerziell und nicht verändert weitergeben.")),
      h("section.card", {}, h("h2", {}, "Bestand"), h("table", {}, [["Arten mit Profil", s.db.arten], ["Referenzbilder", s.db.refs], ["Arten mit Referenzbild", s.db.arten_mit_bild], ["Bilder zur Prüfung", s.db.offen], ["Noch nicht indexiert", s.db.ohne_index]].map(([a, b]) => h("tr", {}, h("td", {}, a), h("td.num", {}, b)))),
        s.db.ohne_index ? h("p", { style: "margin-top:12px" }, h("button", { onclick: go(() => api("/api/reindex", "POST")) }, "Bildindex aktualisieren")) : ""))));
}

// ---------- Navigation ----------
async function route() {
  pasteTarget = null; if (dlg.open) dlg.close();
  if (!watching) jobBar.hidden = true;
  const [, v, id] = location.hash.split("/");
  const tab = { fall: "#/", art: "#/arten" }[v] || `#/${v || ""}`;
  document.querySelectorAll("nav a").forEach(a => a.classList.toggle("on", a.getAttribute("href") === tab));
  try {
    META ??= await api("/api/meta");
    await ({ fall: () => viewCase(+id), arten: viewSpecies, art: () => viewOne(+id), mycobank: viewMyco, vergleich: viewBench, system: viewSystem }[v] || viewCases)();
    scrollTo(0, 0);
  } catch (e) { put(main, h("section.card", {}, h("h2", {}, "Das hat nicht geklappt"), h("p", {}, e.message), h("a", { href: "#/" }, "Zu den Fällen"))); }
}
addEventListener("hashchange", route);
route();
