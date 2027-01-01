"use strict";
const $ = (s, w = document) => w.querySelector(s);
const ZONE = "Europe/Vienna";
const fUhr = new Intl.DateTimeFormat("de-AT", { timeZone: ZONE, hour: "2-digit", minute: "2-digit" });
const fTag = new Intl.DateTimeFormat("de-AT", { timeZone: ZONE, weekday: "short", day: "numeric", month: "numeric" });
const fDatum = new Intl.DateTimeFormat("de-AT", { timeZone: ZONE, day: "numeric", month: "long", year: "numeric" });
const uhr = ts => fUhr.format(ts * 1000), tag = ts => fTag.format(ts * 1000);
const z = (x, n = 1) => x.toLocaleString("de-AT", { minimumFractionDigits: n, maximumFractionDigits: n });
const euro = ct => z(ct / 100, 2) + " €";
const datum = iso => fDatum.format(new Date(iso + "T12:00:00Z"));
const istMorgen = ts => tag(ts) !== tag(S.jetzt_ts);
let S = null;                      // letzter Stand vom Server
const offen = new Set();           // aufgeklappte Zeilen, damit sie beim Auffrischen offen bleiben
const ansicht = { thema: "preis", tag: 0 };
let A = null;                      // Werte der Seite „Anlage“, werden nur dort geholt

// Alles über textContent, nie über innerHTML: Namen und Werte kommen von außen.
function h(name, attr, ...kinder) {
  const el = document.createElement(name);
  for (const [k, v] of Object.entries(attr || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kinder.flat(9).filter(k => k != null && k !== false && k !== ""));
  return el;
}
function g(name, attr, ...kinder) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k, v] of Object.entries(attr)) el.setAttribute(k, v);
  el.append(...kinder);
  return el;
}
const SYMBOLE = {
  blitz: "M13 2 5 13.5h6L10 22l9-12h-6.500z", verlauf: "M4 20V11M10 20V5M16 20v-7M21 20H3", regler: "M4 7h9M19 7h1M4 17h1M11 17h9M16 4.500v5M8 14.500v5",
  pfeil: "M9 5l7 7-7 7", tarif: "M6 3h9l4 4v14H6zM9 12h6M9 16h6", netz: "M12 3 7 21M12 3l5 18M8.500 14h7M5 8h14", sonne: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8M12 2v2.500M12 19.500V22M2 12h2.500M19.500 12H22M5 5l1.700 1.700M17.300 17.300 19 19M19 5l-1.700 1.700M6.700 17.300 5 19",
  zaehler: "M12 4a9 9 0 0 0-7.500 14h15A9 9 0 0 0 12 4M12 14l4-4", auto: "M4 16v-4l2-5h12l2 5v4zM4 12h16M7 16v2.500M17 16v2.500", geraet: "M5 3h14v18H5zM5 7.500h14M12 10.500a4 4 0 1 0 0 8 4 4 0 0 0 0-8", haus: "M4 11.500 12 5l8 6.500M6 10v9h12v-9M10 19v-5h4v5", akku: "M3 8h15v9H3zM18 11h3v3h-3M7 11v3M11 11v3", glocke: "M6 17V11a6 6 0 0 1 12 0v6l1.500 1.500h-15zM10 21h4",
};
const symbol = (name, klasse = "") => g("svg", { viewBox: "0 0 24 24", class: "symbol " + klasse, "aria-hidden": "true" }, g("path", { d: SYMBOLE[name] }));

// --- Bewegung -----------------------------------------------------------------
const ruhig = matchMedia("(prefers-reduced-motion: reduce)");
const zuletzt = new Map();
// Lässt einen Wert von seinem letzten Stand zum neuen gleiten. zeige(wert) malt ihn.
function gleite(id, ziel, zeige) {
  const von = zuletzt.get(id) ?? 0, t0 = performance.now();
  zuletzt.set(id, ziel);
  if (ruhig.matches || Math.abs(ziel - von) < 1e-3) return zeige(ziel);
  const bild = t => { const k = Math.min(1, Math.max(0, (t - t0) / 800)); zeige(von + (ziel - von) * (1 - (1 - k) ** 3)); if (k < 1) requestAnimationFrame(bild); };
  zeige(von); requestAnimationFrame(bild);
}
const zahl = (id, wert, n = 1) => { const el = h("span", { class: "zahl" }); gleite(id, wert, v => el.textContent = z(v, n)); return el; };
// Endlose Bewegungen laufen nach der Uhr. So springen sie nicht, wenn die Seite neu gezeichnet wird.
function takt(el, sekunden) {
  el.style.animationDuration = sekunden + "s";
  el.style.animationDelay = -(performance.now() / 1000 % sekunden) + "s";
  return el;
}

async function sende(pfad, koerper) {
  const r = await fetch(pfad, { method: "POST", headers: { "X-Stromwaechter": "1" }, body: koerper });
  const d = await r.json();
  if (!r.ok) throw new Error(d.fehler || "Fehler " + r.status);
  return d;
}
let toastUhr;
function toast(text, lang) {
  const t = $("#toast");
  t.textContent = text; t.classList.add("an");
  clearTimeout(toastUhr); toastUhr = setTimeout(() => t.classList.remove("an"), lang ? 6000 : 1800);
}
async function speichere(teil) {
  try { await sende("/api/einstellungen", JSON.stringify(teil)); await hole(); toast("Gespeichert"); return true; }
  catch (x) { toast(x.message, true); return false; }
}

// --- Seite „Jetzt“ -----------------------------------------------------------
const GUT = ["sonne", "guenstig"];
function held() {
  const p = S.plan, j = p.jetzt;
  if (!j) return h("section", { class: "held" }, h("h1", {}, "Noch keine Strompreise"), h("p", {}, "Sie kommen, sobald das Handy Internet hat."));
  const ab = p.slots.filter(s => s.start > S.jetzt_ts);
  let unter = "";
  if (GUT.includes(j.stufe)) {
    const ende = ab.find(s => !GUT.includes(s.stufe));
    if (j.stufe === "sonne") unter = `${j.gemessen ? "" : "Laut Prognose "}${z(j.ueberschuss_kw)} kW. Gut zum Einschalten.`;
    else if (ende && ende.start - S.jetzt_ts < 12 * 3600) unter = `Noch bis ${uhr(ende.start)} Uhr.`;
  } else {
    const besser = ab.find(s => s.stufe === "sonne" || (s.stufe === "guenstig" && s.netz_ct < j.netz_ct - 1));
    if (besser) unter = (besser.stufe === "sonne" ? "Sonnenstrom gibt es " : "Günstiger wird es ") + (istMorgen(besser.start) ? "morgen " : "") + `ab ${uhr(besser.start)} Uhr.`;
    else if (j.stufe === "gleich") unter = "Der Preis bleibt fast gleich.";
  }
  const [zeichen, titel] = { sonne: ["☀", "Sonnenstrom übrig"], guenstig: ["✓", "Jetzt ist Strom günstig"], mittel: ["–", "Besser noch warten"], teuer: ["!", "Jetzt ist Strom teuer"], gleich: ["=", "Uhrzeit ist heute egal"] }[j.stufe];
  const rad = j.stufe === "sonne" && g("svg", { viewBox: "-50 -50 100 100", class: "sonnenrad", "aria-hidden": "true" }, g("circle", { r: 20 }),
    takt(g("g", {}, ...[...Array(12).keys()].map(i => g("path", { d: "M0-28V-42", transform: `rotate(${i * 30})` }))), 40));
  return h("section", { class: "held " + j.stufe }, rad, h("span", { class: "zeichen", "aria-hidden": "true" }, zeichen), h("h1", {}, titel), unter && h("p", {}, unter),
    h("p", { class: "preis" }, `Strom aus dem Netz kostet gerade ${p.tarif.ap_geschaetzt ? "rund " : ""}${z(j.netz_ct)}\u00a0ct/kWh.`));
}
// Woher der Strom gerade kommt und wohin er fließt
const RADIUS = 36, UMFANG = 2 * Math.PI * RADIUS;
function knoten(id, x, y, bild, kw, teile) {
  const wert = g("text", { y: 10, "text-anchor": "middle", class: "wert" }), ring = g("g", { transform: "rotate(-90)" });
  gleite("k:" + id, kw, v => wert.textContent = z(Math.abs(v)));
  let ab = 0;
  for (const [farbe, anteil] of teile) if (anteil > .02) {
    const c = g("circle", { r: RADIUS, class: "ring " + farbe }), von = ab; ab += anteil;
    gleite("r:" + id + farbe, Math.min(1, anteil), v => { c.setAttribute("stroke-dasharray", `${Math.max(0, v * UMFANG - (anteil < .98 ? 3 : 0))} ${UMFANG}`); c.setAttribute("stroke-dashoffset", -von * UMFANG); });
    ring.append(c);
  }
  return g("g", { transform: `translate(${x} ${y})` }, g("circle", { r: RADIUS, class: "knoten" }), ring, g("g", { class: "pikto", transform: "translate(-10 -28) scale(.84)" }, g("path", { d: SYMBOLE[bild] })), wert, g("text", { y: 24, "text-anchor": "middle", class: "einheit" }, "kW"));
}
// kw > 0: von (x1|y1) nach (x2|y2), kw < 0: zurück
function leitung(x1, y1, x2, y2, kw, farbe) {
  const teile = [g("path", { d: `M${x1} ${y1}L${x2} ${y2}`, class: "leitung" })];
  if (Math.abs(kw) >= .05) teile.push(takt(g("path", { d: kw > 0 ? `M${x1} ${y1}L${x2} ${y2}` : `M${x2} ${y2}L${x1} ${y1}`, class: "strom " + farbe }), Math.max(.5, 1.8 - Math.abs(kw) * .12)));
  return teile;
}
function fluss() {
  const l = S.live;
  if (!l) return null;
  const netz = l.netz_w / 1000, name = netz >= 0 ? "Aus dem Netz" : "Ins Netz";
  if (l.pv_w == null) return h("div", { class: "karte" }, name, " ", h("b", {}, zahl("netz", Math.abs(netz)), " kW"));
  const box = S.wallbox && S.wallbox.stand, dach = l.pv_w / 1000, akku = (l.akku_w || 0) / 1000, gesamt = Math.max(0, l.haus_w != null ? l.haus_w / 1000 : dach + netz + akku);
  const auto = box ? Math.min(gesamt, (l.auto_w || 0) / 1000) : 0, haus = gesamt - auto;
  const sonne = Math.min(1, Math.max(0, 1 - Math.max(0, netz) / Math.max(.01, haus + auto))), flaeche = S.einstellungen.pv_flaechen.reduce((n, f) => n + f.kwp, 0);
  const unten = [box && "auto", l.akku_w != null && "akku"].filter(Boolean), H = unten.length ? 286 : 194, M = 126, x = i => unten.length === 1 ? 164 : i ? 234 : 94;
  const beschriftung = (px, py, text, klasse = "") => g("text", { x: px, y: py, "text-anchor": "middle", class: klasse }, text);
  const bild = g("svg", { viewBox: `0 0 328 ${H}`, "aria-hidden": "true" },
    ...leitung(164, 77, 164, M, dach, "s2"), ...leitung(86, M, 164, M, netz, netz > 0 ? "s1" : "s2"), ...leitung(164, M, 242, M, haus, sonne >= .5 ? "s2" : "s1"),
    ...unten.flatMap((u, i) => leitung(164, M, x(i), 188, u === "auto" ? auto : -akku, u === "akku" && akku > 0 ? "s0" : sonne >= .5 ? "s2" : "s1")),
    g("circle", { cx: 164, cy: M, r: 5, class: "mitte" }),
    knoten("dach", 164, 40, "sonne", dach, [["s2", flaeche ? Math.min(1, dach / flaeche) : 0]]), beschriftung(238, 44, "Vom Dach"),
    knoten("netz", 47, M, "netz", netz, [[netz > 0 ? "s1" : "s2", Math.abs(netz) >= .05 ? 1 : 0]]), beschriftung(47, M + 56, name),
    knoten("haus", 281, M, "haus", haus, haus >= .05 ? [["s2", sonne], ["s1", 1 - sonne]] : []), beschriftung(281, M + 56, "Haus"),
    ...unten.flatMap((u, i) => [u === "auto" ? knoten("auto", x(i), 226, "auto", auto, auto >= .05 ? [["s2", sonne], ["s1", 1 - sonne]] : []) : knoten("akku", x(i), 226, "akku", akku, []),
      beschriftung(x(i), 279, u === "auto" ? auto >= .05 ? "Auto lädt" : { leer: "nicht angesteckt", steckt: "angesteckt" }[box.zustand] || "Auto" : akku > 0 ? "Akku gibt ab" : akku < 0 ? "Akku lädt" : "Akku")]));
  return h("a", { class: "karte fluss", href: "#anlage", "aria-label": `Vom Dach ${z(dach)} kW, ${name} ${z(Math.abs(netz))} kW, Haus ${z(haus)} kW${box ? `, Auto ${z(auto)} kW` : ""}. Mehr zur Anlage` }, bild,
    h("div", { class: "legende" }, h("span", {}, h("b", { class: "s2" }), "Sonnenstrom"), h("span", {}, h("b", {}), "Strom aus dem Netz")));
}
function spitzenwarnung() {
  const l = S.live;
  if (!l || !l.prognose) return null;
  const grenze = Math.max(S.plan.spitzen.aktuell_kw || 0, S.einstellungen.melden.spitze_ab_kw);
  return l.prognose.kw > grenze && h("div", { class: "hinweis krit" }, h("strong", {}, "Achtung, Stromspitze"),
    `Gerade läuft zu viel gleichzeitig (${z(l.prognose.kw)} kW). Schalte bitte etwas ab.`);
}
// Eine Zeile, die sich aufklappen lässt
function klappe(id, name, unter, zeit, inhalt) {
  const d = h("details", { open: offen.has(id) }, h("summary", { class: "zeile" }, h("div", { class: "text" }, h("b", {}, name), unter && h("span", { class: "unter" }, unter)), zeit, symbol("pfeil", "pfeil")), h("div", { class: "inhalt" }, inhalt));
  d.addEventListener("toggle", () => d.open ? offen.add(id) : offen.delete(id));
  return d;
}
function zeitfeldGross(start) {
  if (start == null) return h("div", { class: "zeit" }, "–");
  const jetzt = start <= S.jetzt_ts;
  return h("div", { class: "zeit" + (jetzt ? " jetzt" : "") }, !jetzt && istMorgen(start) && h("small", {}, "morgen"), jetzt ? "jetzt" : uhr(start));
}
function geraetezeile(d) {
  const heute = d.tage.find(t => t.tag === "heute"), morgen = d.tage.find(t => t.tag === "morgen"), p = heute || morgen;
  const text = t => t ? (t.start <= S.jetzt_ts ? "jetzt" : uhr(t.start)) + ` · ${euro(t.kosten_ct)}` + (t.pv_anteil >= .1 ? ` · ${z(t.pv_anteil * 100, 0)} % Sonne` : "") + (t.geschaetzt ? " · geschätzt" : "") : null;
  return klappe("g:" + d.id, d.name, p ? `kostet ${euro(p.kosten_ct)}` : "noch keine Preise", zeitfeldGross(p && p.start),
    h("dl", { class: "paare" }, h("dt", {}, "Heute"), h("dd", {}, text(heute) || "geht sich nicht mehr aus"), h("dt", {}, "Morgen"), h("dd", {}, text(morgen) || "noch keine Preise"),
      d.jetzt_ct != null && !(heute && heute.start <= S.jetzt_ts) && [h("dt", {}, "Sofort"), h("dd", {}, euro(d.jetzt_ct))]));
}
// Wattpilot von Hand schalten
async function schalte(was) {
  try { const d = await sende("/api/wallbox", JSON.stringify(was)); await hole(); if (S.wallbox) S.wallbox.stand = d.stand; zeichne(); }
  catch (x) { toast(x.message, true); }
}
function wattpilotschalter(w) {
  const b = w.stand, auto = S.einstellungen.wallbox.automatik, zwang = w.app_laedt ? 0 : b.zwang;
  const text = zwang === 2 ? "Lädt, bis das Auto voll ist." : zwang === 1 ? "Lädt nicht, bis du wieder umstellst oder absteckst."
    : auto ? w.app_laedt ? "Die App lädt gerade zur günstigsten Zeit." : "Die App startet zur günstigsten Zeit." : "Der Wattpilot entscheidet selbst.";
  return [h("div", { class: "reiter", role: "group", "aria-label": "Wattpilot" }, [[0, "Automatisch"], [2, "Laden"], [1, "Pause"]].map(([k, n]) => h("button", { type: "button", "aria-pressed": String(k === zwang), onclick: ev => { ev.target.parentNode.classList.add("wartet"); schalte({ zwang: k }); } }, n))), h("p", { class: "leise" }, text)];
}
function autozeile() {
  const a = S.plan.auto, w = S.wallbox, b = w && w.stand, im = b && (b.zustand === "laedt" || b.zustand === "steckt");
  if (!a) return null;
  const p = a.plan, spart = p && a.jetzt_ct != null ? a.jetzt_ct - p.kosten_ct : 0, fertig = im && a.kwh > 0 && a.kwh - b.kwh <= .1, vonHand = im && !w.app_laedt && b.zwang > 0;
  const f = h("form", { onsubmit: async ev => { ev.preventDefault(); document.activeElement.blur(); if (await speichere({ auto: { kwh: Number(f.kwh.value), fertig_bis: f.fertig_bis.value } })) zeichne(); } },
    h("div", { class: "zwei" }, h("label", {}, "So viel laden", h("span", { class: "mit-einheit" }, h("input", { name: "kwh", type: "number", min: 0, max: 200, step: 1, inputmode: "decimal", required: true, value: a.kwh }), h("i", {}, "kWh"))),
      h("label", {}, "Fertig bis", h("input", { name: "fertig_bis", type: "time", required: true, value: a.fertig_bis }))),
    h("button", { class: "breit" }, "Ladezeit berechnen"));
  const plan = p ? `${z(a.kwh, 0)} kWh · kostet ${euro(p.kosten_ct)}` : a.kwh > 0 ? "geht sich nicht aus" : "nichts zu laden";
  const unter = !b ? plan : b.zustand === "laedt" ? [zahl("auto-kw", b.kw), ` kW · `, zahl("auto-kwh", b.kwh), " kWh geladen"] : b.zustand === "fehler" ? "Wattpilot meldet einen Fehler"
    : fertig ? `fertig, ${z(b.kwh)} kWh geladen` : (b.zustand === "leer" ? "nicht angesteckt" : "angesteckt") + (p && !vonHand ? ` · kostet ${euro(p.kosten_ct)}` : "");
  let balken = null;
  if (im && a.kwh > 0 && (b.zustand === "laedt" || b.kwh > .1)) {
    const voll = h("i", {}); balken = h("div", { class: "balken" + (b.zustand === "laedt" ? " laedt" : ""), role: "img", "aria-label": `${z(b.kwh)} von ${z(a.kwh, 0)} kWh geladen` }, voll);
    gleite("auto-balken", Math.min(1, b.kwh / a.kwh), v => voll.style.width = v * 100 + "%");
  }
  const zeit = fertig ? h("div", { class: "zeit jetzt" }, "✓") : b && b.zustand === "laedt" ? h("div", { class: "zeit jetzt" }, "lädt") : vonHand && b.zwang === 1 ? h("div", { class: "zeit" }, "Pause") : zeitfeldGross(p && p.start);
  return klappe("auto", "Auto", [unter, balken], zeit, [
    b && wattpilotschalter(w),
    w && !b && h("p", { class: "leise" }, w.fehler ? `Wattpilot: ${w.fehler}. Das geht nur im WLAN zu Hause.` : "Wattpilot wird verbunden …"),
    vonHand ? null : p ? h("dl", { class: "paare" }, h("dt", {}, "Laden"), h("dd", {}, p.bloecke.map(b => `${uhr(b.start)}–${uhr(b.ende)}`).join(", ")),
      h("dt", {}, "Ladestrom"), h("dd", {}, p.ampere ? `${p.ampere} A (${z(p.kw)} kW)` : `bis ${z(p.kw)} kW`),
      p.pv_anteil >= .05 && [h("dt", {}, "Vom Dach"), h("dd", {}, z(p.pv_anteil * 100, 0) + " %")], spart > 5 && [h("dt", {}, "Ersparnis"), h("dd", {}, euro(spart))])
      : a.kwh > 0 && !fertig && h("p", {}, `Bis ${a.fertig_bis} Uhr reicht die Zeit nicht. Wähle weniger kWh oder eine spätere Uhrzeit.`),
    h("p", {}), f, !w && h("a", { class: "text", href: "#einstellungen/auto" }, "Wattpilot verbinden")]);
}
function seiteJetzt() {
  const e = S.einstellungen, f = S.fehler, zeilen = [autozeile(), ...S.plan.geraete.map(geraetezeile)].filter(Boolean);
  // Nur stören, wenn wirklich etwas fehlt. Kurze Ausfälle überbrücken die gespeicherten Daten.
  const stoerung = !S.plan.jetzt && f.preise || f.melden, ohneSonne = f.wetter && !S.plan.slots.some(s => s.pv_kw > 0);
  return [S.demo && h("div", { class: "hinweis" }, "Demo: Alle Werte sind erfunden."), spitzenwarnung(), held(), fluss(),
    stoerung && h("div", { class: "hinweis" }, stoerung),
    h("h2", {}, "Beste Startzeit"), zeilen.length ? h("div", { class: "liste" }, zeilen) : h("p", { class: "leise" }, "Noch keine Geräte angelegt."),
    ohneSonne && h("p", { class: "leise" }, "Die Sonnenprognose fehlt gerade. Die Zeiten sind ohne Sonne gerechnet."),
    e.zaehler.art !== "aus" && !S.live && h("p", { class: "leise" }, "Der Stromzähler ist gerade nicht erreichbar. Das geht nur im WLAN zu Hause.")];
}

// --- Seite „Verlauf“ ---------------------------------------------------------
const reiter = (klein, liste, wert, wahl) => h("div", { class: "reiter" + (klein ? " klein" : ""), role: "group" },
  liste.map(([k, n]) => h("button", { type: "button", "aria-pressed": String(k === wert), onclick: () => { wahl(k); zeichne("bild"); } }, n)));
function seiteVerlauf() {
  const t = ansicht.thema;
  return [h("h1", {}, "Verlauf"), reiter(false, [["preis", "Preis"], ["sonne", "Sonne"], ["spitzen", "Spitzen"]], t, k => ansicht.thema = k),
    ...(t === "spitzen" ? spitzen() : tagesbild(t))];
}
function stunden(slots) {
  const out = new Map();
  for (const s of slots) { const k = Math.floor(s.start / 3600) * 3600; out.set(k, [...(out.get(k) || []), s]); }
  const mittel = (a, f) => a.reduce((n, s) => n + f(s), 0) / a.length;
  return [...out].map(([start, a]) => ({ start, ct: mittel(a, s => s.netz_ct), pv: mittel(a, s => s.pv_kw), haus: mittel(a, s => s.last_kw),
    gut: a.filter(s => s.billig).length * 2 >= a.length, geschaetzt: a.some(s => s.geschaetzt) }));
}
function tagesbild(thema) {
  const alle = S.plan.slots, slots = alle.filter(s => istMorgen(s.start) === !!ansicht.tag);
  const kopf = reiter(true, [[0, "Heute"], [1, "Morgen"]], ansicht.tag, k => ansicht.tag = k);
  if (!slots.length) return [kopf, h("div", { class: "karte" }, "Die Preise für morgen kommen gegen 14 Uhr.")];
  const st = stunden(slots), bild = h("div", { class: "diagramm" });
  let text, legende;
  if (thema === "preis") {
    const min = st.reduce((a, b) => b.ct < a.ct ? b : a), max = st.reduce((a, b) => b.ct > a.ct ? b : a);
    text = max.ct - min.ct < 2 ? `Der Preis bleibt den ganzen Tag bei rund ${z(min.ct)} ct.` : `Am billigsten um ${uhr(min.start)} Uhr (${z(min.ct)} ct), am teuersten um ${uhr(max.start)} Uhr (${z(max.ct)} ct).`;
    if (st.some(s => s.geschaetzt)) text += " Die Preise sind noch geschätzt, die echten kommen gegen 14 Uhr.";
    legende = h("div", { class: "legende" }, h("span", {}, h("b", {}), "günstige Stunden"), h("span", {}, h("b", { class: "b" }), "übrige"), h("span", {}, "ct/kWh mit Netz und Steuern"));
    setTimeout(() => preisbild(bild, st, min, max));
  } else {
    const summe = st.reduce((n, s) => n + s.pv, 0);
    text = `${ansicht.tag ? "Morgen" : "Heute"} kommen voraussichtlich ${z(summe, 0)} kWh vom Dach.`;
    legende = h("div", { class: "legende" }, h("span", {}, h("b", { class: "s2" }), "vom Dach"), h("span", {}, h("b", { class: "s3" }), "Verbrauch im Haus ohne Auto"), h("span", {}, "in kW"));
    setTimeout(() => sonnenbild(bild, slots));
  }
  const id = "t:" + thema, liste = h("details", { class: "mehr", open: offen.has(id) }, h("summary", {}, "Alle Stunden als Liste"), h("div", { class: "karte tabelle" }, tabelle(["Uhrzeit", "Preis", "Dach", "Haus"],
    st.map(s => [uhr(s.start), z(s.ct) + " ct", z(s.pv) + " kW", z(s.haus) + " kW"]))));
  liste.addEventListener("toggle", () => liste.open ? offen.add(id) : offen.delete(id));
  return [kopf, h("section", { class: "karte" }, h("p", {}, text), bild, legende), liste];
}
const tabelle = (kopf, zeilen) => h("table", {}, h("thead", {}, h("tr", {}, kopf.map(k => h("th", { scope: "col" }, k)))),
  h("tbody", {}, zeilen.map(r => h("tr", {}, r.map(c => h("td", {}, c))))));

const schritt = max => [1, 2, 5, 10, 20, 50].find(s => max / s <= 5) || 100;
function rahmen(ziel, t0, t1, maxWert, minWert, name) {
  const B = ziel.clientWidth || 320, H = 210, L = 26, R = 2, O = 20, U = 24;
  const svg = g("svg", { viewBox: `0 0 ${B} ${H}`, height: H, tabindex: 0, role: "img", "aria-label": name + " Mit den Pfeiltasten durchgehen, Werte auch in der Liste darunter." });
  const x = t => L + (t - t0) / (t1 - t0) * (B - L - R), s = schritt(maxWert - minWert);
  const oben = Math.ceil(maxWert / s) * s || s, tief = Math.floor(minWert / s) * s, y = v => O + (oben - v) / (oben - tief) * (H - O - U);
  for (let v = tief; v <= oben + 1e-9; v += s) svg.append(g("line", { x1: L, x2: B - R, y1: y(v), y2: y(v), class: v === 0 ? "achse" : "gitter" }), g("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, z(v, 0)));
  for (let t = t0; t < t1; t += 3600) { const st = Number(uhr(t).split(":")[0]); if (st % 6 === 0) svg.append(g("text", { x: x(t), y: H - 6, "text-anchor": t === t0 ? "start" : "middle" }, st + " Uhr")); }
  return { svg, x, y, B, H, L, R, O, U, t0, t1, oben, tief };
}
function jetztlinie(r) {
  const j = S.jetzt_ts;
  if (j > r.t0 && j < r.t1) r.svg.append(g("line", { x1: r.x(j), x2: r.x(j), y1: r.O, y2: r.y(r.tief), class: "jetzt-linie", "stroke-dasharray": "3 3" }),
    g("text", { x: Math.min(r.B - 16, Math.max(r.L + 16, r.x(j))), y: 12, "text-anchor": "middle" }, "jetzt"));
}
function preisbild(ziel, st, min, max) {
  const r = rahmen(ziel, st[0].start, st[st.length - 1].start + 3600, max.ct, Math.min(0, min.ct), "Strompreis je Stunde."), w = Math.max(3, r.x(st[0].start + 3600) - r.x(st[0].start) - 2);
  for (const s of st) {
    const a = r.y(Math.max(0, s.ct)), hoch = Math.max(1, Math.abs(r.y(s.ct) - r.y(0))), e = Math.min(3, hoch, w / 2), x = r.x(s.start) + 1;
    r.svg.append(g("path", { class: "saeule " + (s.gut ? "f1" : "blass"), d: s.ct >= 0 ? `M${x},${a + hoch}v${-(hoch - e)}q0,${-e} ${e},${-e}h${w - 2 * e}q${e},0 ${e},${e}v${hoch - e}z` : `M${x},${a}h${w}v${hoch - e}q0,${e} ${-e},${e}h${-(w - 2 * e)}q${-e},0 ${-e},${-e}z` }));
  }
  jetztlinie(r);
  tipp(r, st, 1800, s => [[uhr(s.start) + "–" + uhr(s.start + 3600)], [z(s.ct) + " ct/kWh", s.geschaetzt ? "geschätzt" : ""]]);
  ziel.replaceChildren(r.svg);
}
// Ertrag von heute: gemessen und Prognose
function ertragsbild(ziel, gemessen) {
  const heute = S.plan.slots.filter(s => !istMorgen(s.start)), ist = new Map(gemessen), mitPrognose = heute.some(s => s.pv_kw > 0);
  if (!heute.length) return;
  const r = rahmen(ziel, heute[0].start, heute[heute.length - 1].start + 900, Math.max(1, ...heute.map(s => s.pv_kw), ...gemessen.map(m => m[1])), 0, "Ertrag vom Dach heute in kW.");
  const pfad = (l, t, w) => l.map((s, i) => `${i ? "L" : "M"}${r.x(t(s) + 450).toFixed(1)},${r.y(w(s)).toFixed(1)}`).join(""), d = pfad(gemessen, m => m[0], m => m[1]);
  if (mitPrognose) r.svg.append(g("path", { d: pfad(heute, s => s.start, s => s.pv_kw), class: "lp" }));
  r.svg.append(g("path", { d: `${d}V${r.y(0)}H${r.x(gemessen[0][0] + 450)}Z`, class: "f2 hauch" }), g("path", { d, class: "l2", pathLength: 1 }));
  jetztlinie(r);
  tipp(r, heute, 450, s => [[uhr(s.start) + " Uhr"], ist.has(s.start) && [z(ist.get(s.start)) + " kW", "gemessen"], mitPrognose && [z(s.pv_kw) + " kW", "Prognose"]].filter(Boolean));
  ziel.replaceChildren(r.svg);
}
function sonnenbild(ziel, slots) {
  const r = rahmen(ziel, slots[0].start, slots[slots.length - 1].start + 900, Math.max(1, ...slots.map(s => Math.max(s.pv_kw, s.last_kw))), 0, "Prognose für Dach und Haus in kW.");
  const linie = f => slots.map((s, i) => `${i ? "L" : "M"}${r.x(s.start + 450).toFixed(1)},${r.y(f(s)).toFixed(1)}`).join(""), pv = linie(s => s.pv_kw);
  r.svg.append(g("path", { d: `${pv}V${r.y(0)}H${r.x(slots[0].start + 450)}Z`, class: "f2 hauch" }), g("path", { d: pv, class: "l2", pathLength: 1 }), g("path", { d: linie(s => s.last_kw), class: "l3", pathLength: 1 }));
  jetztlinie(r);
  tipp(r, slots, 450, s => [[uhr(s.start) + " Uhr"], [z(s.pv_kw) + " kW", "Dach"], [z(s.last_kw) + " kW", "Haus"]]);
  ziel.replaceChildren(r.svg);
}
function tipp(r, punkte, mitte, zeilen) {
  const kreuz = g("line", { y1: r.O, y2: r.y(r.tief), class: "kreuz", visibility: "hidden" }), box = $("#tipp");
  r.svg.append(kreuz);
  let i = Math.max(0, punkte.findIndex(s => s.start + 2 * mitte > S.jetzt_ts));
  const zeige = () => {
    const s = punkte[i], rand = r.svg.getBoundingClientRect(), px = r.x(s.start + mitte);
    kreuz.setAttribute("x1", px); kreuz.setAttribute("x2", px); kreuz.setAttribute("visibility", "visible");
    box.replaceChildren(...zeilen(s).map(([w, n]) => h("div", {}, h("b", {}, w), n)));
    box.hidden = false;
    box.style.left = Math.max(8, Math.min(innerWidth - box.offsetWidth - 8, rand.left + px - box.offsetWidth / 2)) + "px";
    box.style.top = Math.max(8, rand.top - box.offsetHeight - 2) + "px";
  };
  const weg = () => { box.hidden = true; kreuz.setAttribute("visibility", "hidden"); };
  const zu = e => { const t = r.t0 + (e.clientX - r.svg.getBoundingClientRect().left - r.L) / (r.B - r.L - r.R) * (r.t1 - r.t0);
    i = punkte.reduce((b, s, k) => Math.abs(s.start + mitte - t) < Math.abs(punkte[b].start + mitte - t) ? k : b, 0); zeige(); };
  r.svg.addEventListener("pointerdown", zu); r.svg.addEventListener("pointermove", zu);
  r.svg.addEventListener("pointerleave", weg); r.svg.addEventListener("blur", weg);
  r.svg.addEventListener("focus", () => { if (r.svg.matches(":focus-visible")) zeige(); });
  r.svg.addEventListener("keydown", e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault(); i = Math.max(0, Math.min(punkte.length - 1, i + (e.key === "ArrowLeft" ? -1 : 1))); zeige();
  });
}
function spitzen() {
  const t = S.plan.tarif, sp = S.plan.spitzen, m = sp.monate.slice(-6), bild = h("div", { class: "diagramm" });
  const regel = (t.lp_aktiv ? "Du zahlst jeden Monat auch für deine höchste Stromspitze. " : `Ab ${datum(t.lp_ab)} zahlst du voraussichtlich jeden Monat auch für deine höchste Stromspitze. `)
    + "Wer nicht alles gleichzeitig einschaltet, spart.";
  if (m.length) setTimeout(() => spitzenbild(bild, m));
  const letzte = sp.monate[sp.monate.length - 1];
  const datei = h("input", { type: "file", accept: ".csv,text/csv,text/plain", onchange: async () => {
    if (!datei.files[0]) return;
    toast("Wird eingelesen …", true);
    try { const d = await sende("/api/import", datei.files[0]); await hole(); zeichne(); toast(`${d.anzahl.toLocaleString("de-AT")} Werte eingelesen (${tag(d.von)} bis ${tag(d.bis)}).`, true); }
    catch (x) { toast(x.message, true); }
  } });
  return [h("section", { class: "karte" }, h("p", {}, regel),
      m.length ? [sp.aktuell_kw != null && h("p", {}, "Diesen Monat bisher: ", h("b", {}, z(sp.aktuell_kw) + " kW"), ` am ${tag(sp.aktuell_start)} um ${uhr(sp.aktuell_start)} Uhr.`), bild, h("div", { class: "legende" }, h("span", {}, h("b", {}), "höchste Viertelstunde im Monat, in kW"))]
        : h("p", { class: "leise" }, "Noch keine Messwerte. Verbinde in den Einstellungen deinen Stromzähler.")),
    letzte && h("details", { class: "mehr" }, h("summary", {}, "Was das kostet"), h("div", { class: "karte" },
      h("p", { class: "leise" }, `Gerechnet mit ${z(t.lp_eur_kw, 2)} € je kW und Monat, netto${t.lp_geschaetzt ? " (angenommen, der echte Preis steht noch nicht fest)" : ""}.`),
      h("div", { class: "tabelle" }, tabelle(["Monat", "Spitze", "Kosten"], [...sp.monate].reverse().map(x => [x.monat.slice(5) + "/" + x.monat.slice(0, 4), z(x.kw) + " kW", z(x.kosten_eur, 2) + " €"]))))),
    h("details", { class: "mehr" }, h("summary", {}, "Werte vom Netzbetreiber einlesen"), h("div", { class: "karte" }, h("label", {}, "CSV-Datei mit 15-Minuten-Werten aus dem Kundenportal", datei)))];
}
function spitzenbild(ziel, m) {
  const B = ziel.clientWidth || 320, H = 180, L = 26, O = 20, U = 24, max = Math.max(...m.map(x => x.kw), 2), s = schritt(max), oben = Math.ceil(max / s) * s;
  const svg = g("svg", { viewBox: `0 0 ${B} ${H}`, height: H, role: "img", "aria-label": "Höchste Viertelstunde je Monat in kW" });
  const y = v => O + (oben - v) / oben * (H - O - U), br = (B - L) / m.length, w = Math.min(32, br - 8);
  for (let v = 0; v <= oben + 1e-9; v += s) svg.append(g("line", { x1: L, x2: B, y1: y(v), y2: y(v), class: v ? "gitter" : "achse" }), g("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, z(v, 0)));
  m.forEach((x, i) => {
    const cx = L + br * (i + .5), a = Math.max(1, y(0) - y(x.kw)), e = Math.min(4, a);
    svg.append(g("path", { class: "saeule f1", d: `M${cx - w / 2},${y(0)}v${-(a - e)}q0,${-e} ${e},${-e}h${w - 2 * e}q${e},0 ${e},${e}v${a - e}z` }),
      g("text", { x: cx, y: H - 6, "text-anchor": "middle" }, x.monat.slice(5) + "/" + x.monat.slice(2, 4)), g("text", { x: cx, y: y(x.kw) - 5, "text-anchor": "middle", class: "stark" }, z(x.kw)));
  });
  ziel.replaceChildren(svg);
}

// --- Seite „Anlage“ ----------------------------------------------------------
const hatAnlage = () => S.einstellungen.zaehler.art === "fronius" || !!S.wallbox;
const menge = wh => wh >= 1e7 ? [wh / 1e6, 1, "MWh"] : [wh / 1000, wh >= 1e5 ? 0 : 1, "kWh"];
const mengentext = wh => { const [w, n, e] = menge(wh); return `${z(w, n)}\u00a0${e}`; };
// Bogen von links nach rechts, wie ein Tacho
function tacho(kw, max) {
  const B = Math.PI * 100, bogen = "M20 120A100 100 0 0 1 220 120", voll = g("path", { d: bogen, class: "bogen s2" }), wert = g("text", { x: 120, y: 102, "text-anchor": "middle", class: "gross" });
  gleite("tacho", kw, v => { wert.textContent = z(v); voll.setAttribute("stroke-dasharray", `${Math.min(1, Math.max(0, v / max)) * B} ${B * 2}`); voll.setAttribute("visibility", v > .02 ? "visible" : "hidden"); });
  return g("svg", { viewBox: "0 0 240 136", class: "tacho", role: "img", "aria-label": `Gerade ${z(kw)} von höchstens ${z(max)} kW vom Dach` }, g("path", { d: bogen, class: "bogen" }), voll, wert, g("text", { x: 120, y: 124, "text-anchor": "middle" }, `kW von ${z(max)}`));
}
function ringwert(id, prozent, farbe, name, text) {
  const U = 2 * Math.PI * 30, c = g("circle", { r: 30, class: "ring " + farbe, transform: "rotate(-90)" }), wert = g("text", { y: 5, "text-anchor": "middle", class: "wert" });
  gleite(id, prozent, v => { wert.textContent = z(v, 0) + " %"; c.setAttribute("stroke-dasharray", `${v / 100 * U} ${U}`); c.setAttribute("visibility", v > .5 ? "visible" : "hidden"); });
  return h("div", { class: "ringwert" }, g("svg", { viewBox: "-36 -36 72 72", "aria-hidden": "true" }, g("circle", { r: 30, class: "ring" }), c, wert), h("div", {}, h("b", {}, name), h("span", {}, text)));
}
const paare = liste => h("dl", { class: "paare" }, liste.filter(([, w]) => w != null).map(([n, w]) => [h("dt", {}, n), h("dd", {}, w)]));
const messung = (w, einheit, n = 1) => w == null ? null : `${z(w, n)}\u00a0${einheit}`;
function phasenbild(phasen) {
  const max = Math.max(1000, ...phasen.map(p => Math.abs(p.w)));
  return karte(h("h2", {}, "Netzanschluss"), h("div", { class: "phasen" }, h("span", { class: "kopf" }, h("i", {}, "ins Netz"), h("i", {}, "aus dem Netz")),
    phasen.map((p, i) => { const b = h("i", { class: p.w < 0 ? "raus" : "" }); gleite("ph" + i, p.w, v => b.style.width = Math.abs(v) / max * 50 + "%"); return [h("b", {}, "Phase " + (i + 1)), h("div", { class: "spur" }, b), h("span", {}, z(Math.abs(p.w) / 1000, 2) + " kW")]; })));
}
function wallboxzeile() {
  const w = S.wallbox, b = w.stand, name = S.einstellungen.wallbox.name || "Wattpilot";
  if (!b) return klappe("wb", name, w.fehler || "wird verbunden …", h("div", { class: "zeit" }, "–"), h("p", { class: "leise" }, "Der Wattpilot ist nur im WLAN zu Hause erreichbar."));
  const aend = (k, liste, wert) => { const s = h("select", { onchange: () => { s.blur(); schalte({ [k]: Number(s.value) }); } }, liste.map(([v, n]) => h("option", { value: v }, n))); s.value = String(wert); return s; };
  const stufen = [6, 8, 10, 13, 16, 20, 24, 32].filter(a => a <= (b.ampere_max || 16)); if (!stufen.includes(b.ampere)) stufen.push(b.ampere);
  return klappe("wb", name, { leer: "kein Auto angesteckt", steckt: "Auto angesteckt", laedt: "Auto lädt", fehler: "meldet einen Fehler" }[b.zustand], h("div", { class: "zeit" }, zahl("wb-kw", b.kw), " kW"), [
    wattpilotschalter(w),
    h("div", { class: "zwei" }, h("label", {}, "Betriebsart", aend("modus", [[3, "Standard"], [4, "Eco"], [5, "Next Trip"]], b.modus)), h("label", {}, "Ladestrom", aend("ampere", stufen.sort((x, y) => x - y).map(a => [a, a + " A"]), b.ampere))),
    paare([["Seit dem Anstecken", messung(b.kwh, "kWh")], ["Ladung auf", b.zustand === "laedt" ? b.phasen + (b.phasen === 1 ? " Phase" : " Phasen") : null], ["Insgesamt geladen", mengentext(b.gesamt_kwh * 1000)]])]);
}
function seiteAnlage() {
  const l = S.live, d = A && !A.fehler ? A : null, e = S.einstellungen, max = e.pv_flaechen.reduce((n, f) => n + f.kwp, 0), fronius = e.zaehler.art === "fronius";
  const geraete = d ? d.wechselrichter : [], summe = k => geraete.some(w => w[k] != null) ? geraete.reduce((n, w) => n + (w[k] || 0), 0) : l && l[k];
  const ertrag = [["Heute", "heute_wh"], ["Dieses Jahr", "jahr_wh"], ["Insgesamt", "gesamt_wh"]].map(([n, k]) => [n, k, summe(k)]).filter(x => x[2] != null), bild = h("div", { class: "diagramm" });
  if (d && d.verlauf.length > 1) setTimeout(() => ertragsbild(bild, d.verlauf));
  return [h("h1", {}, "Anlage"),
    !fronius ? h("div", { class: "karte" }, h("p", {}, "Verbinde deinen Fronius, dann siehst du hier die Werte vom Wechselrichter."), h("a", { class: "text", href: "#einstellungen/zaehler" }, "Fronius verbinden"))
      : !l && (!A || A.fehler) ? h("div", { class: "karte" }, A && A.fehler ? [h("p", {}, A.fehler + "."), h("p", { class: "leise" }, "Das geht nur im WLAN zu Hause.")] : h("span", { class: "warte" }, "Wird abgefragt …"))
      : [l && l.pv_w != null && h("section", { class: "karte mittig" }, h("h2", {}, "Gerade vom Dach"), tacho(l.pv_w / 1000, Math.max(1, max)),
          ertrag.length > 0 && h("div", { class: "drei" }, ertrag.map(([n, k, wh]) => { const [w, st, ein] = menge(wh); return h("div", {}, h("span", {}, n), h("b", {}, zahl("e:" + k, w, st)), h("small", {}, ein)); }))),
        l && (l.autarkie != null || l.eigen != null) && h("section", { class: "karte" }, l.autarkie != null && ringwert("autarkie", l.autarkie, "s3", "Autarkie", "So viel von deinem Verbrauch kommt gerade vom Dach."),
          l.eigen != null && ringwert("eigen", l.eigen, "s2", "Eigenverbrauch", "So viel vom Sonnenstrom nutzt du gerade selbst.")),
        d && d.verlauf.length > 1 && karte(h("h2", {}, "Heute vom Dach"), bild, h("div", { class: "legende" }, h("span", {}, h("b", { class: "s2" }), "gemessen"), S.plan.slots.some(s => !istMorgen(s.start) && s.pv_kw > 0) && h("span", {}, h("b", { class: "lp" }), "Prognose"), h("span", {}, "in kW"))),
        d && d.zaehler && d.zaehler.phasen.length > 0 && phasenbild(d.zaehler.phasen)],
    (S.wallbox || geraete.length > 0 || d && d.zaehler) && [h("h2", {}, "Geräte"), h("div", { class: "liste" }, S.wallbox && wallboxzeile(),
      geraete.map((w, i) => klappe("wr" + i, w.name, [w.zustand, w.meldung && `Meldung ${w.meldung}`].filter(Boolean).join(", "), h("div", { class: "zeit" }, zahl("wr" + i, (w.w || 0) / 1000), " kW"),
        paare([["Akku", messung(w.akku_prozent, "%", 0)], ["Gleichstrom", w.dc_v == null ? null : messung(w.dc_v, "V", 0) + (w.dc_a == null ? "" : ", " + messung(w.dc_a, "A"))], ["Wechselstrom", w.ac_v == null ? null : messung(w.ac_v, "V", 0) + (w.ac_a == null ? "" : ", " + messung(w.ac_a, "A"))],
          ["Netzfrequenz", messung(w.hz, "Hz", 2)], ["Heute", w.heute_wh == null ? null : mengentext(w.heute_wh)], ["Dieses Jahr", w.jahr_wh == null ? null : mengentext(w.jahr_wh)], ["Insgesamt", w.gesamt_wh == null ? null : mengentext(w.gesamt_wh)]]))),
      d && d.zaehler && klappe("zl", "Smart Meter", "Zählerstände", null, paare([["Aus dem Netz bezogen", d.zaehler.bezug_wh == null ? null : mengentext(d.zaehler.bezug_wh)], ["Ins Netz geliefert", d.zaehler.lieferung_wh == null ? null : mengentext(d.zaehler.lieferung_wh)],
        ["Netzfrequenz", messung(d.zaehler.hz, "Hz", 2)], ...d.zaehler.phasen.map((p, i) => ["Spannung Phase " + (i + 1), messung(p.v, "V", 0)])])))],
    fronius && l && !A && h("p", { class: "leise" }, h("span", { class: "warte" }, "Weitere Werte werden abgefragt …")), fronius && l && A && A.fehler && h("p", { class: "leise" }, A.fehler + ".")];
}
let holtAnlage = false;
async function holeAnlage() {
  if (holtAnlage || S.einstellungen.zaehler.art !== "fronius") return;
  holtAnlage = true;
  try { const r = await fetch("/api/anlage"), d = await r.json(); A = r.ok ? d : { fehler: d.fehler }; } catch { A = { fehler: "Keine Werte vom Wechselrichter" }; }
  holtAnlage = false;
  if (ort()[0] === "anlage" && darfNeuZeichnen()) zeichne();
}

// --- Einstellungen: Bausteine ------------------------------------------------
const wertAn = pfad => pfad.split(".").reduce((o, k) => o[k], S.einstellungen);
const feld = (pfad, text, mehr = {}, wert = wertAn(pfad)) => {
  const { einheit, ...attr } = mehr;
  const ein = h("input", { "data-pfad": pfad, type: "number", step: "any", inputmode: "decimal", ...attr }); ein.value = wert ?? "";
  return h("label", {}, text, einheit ? h("span", { class: "mit-einheit" }, ein, h("i", {}, einheit)) : ein);
};
const textfeld = (p, t, m = {}, w) => feld(p, t, { type: "text", step: null, inputmode: null, autocomplete: "off", ...m }, w);
const zeitfeld = (p, t, w) => feld(p, t, { type: "time", step: null, inputmode: null }, w);
const wahl = (pfad, text, liste, wert = wertAn(pfad)) => { const s = h("select", { "data-pfad": pfad }, liste.map(([v, n]) => h("option", { value: v }, n))); s.value = String(wert ?? ""); return h("label", {}, text, s); };
const schalter = (pfad, text, unter, wert = wertAn(pfad)) => { const c = h("input", { "data-pfad": pfad, type: "checkbox" }); c.checked = !!wert; return h("label", { class: "schalter" }, h("span", {}, text, unter && h("small", {}, unter)), c); };
const mehr = (...kinder) => h("details", { class: "mehr" }, h("summary", {}, "Weitere Angaben"), h("div", { class: "karte" }, kinder));
const karte = (...kinder) => h("section", { class: "karte" }, kinder);

function lese(f) {
  const wert = el => el.type === "checkbox" ? el.checked : el.type === "number" ? (el.value === "" ? null : Number(el.value)) : el.value, out = {};
  for (const el of f.querySelectorAll("[data-pfad]")) {
    if (el.closest("[data-liste]")) continue;
    const [a, b] = el.dataset.pfad.split(".");
    if (b) (out[a] = out[a] || {})[b] = wert(el); else out[a] = wert(el);
  }
  for (const box of f.querySelectorAll("[data-sammlung]")) out[box.dataset.sammlung] = [...box.querySelectorAll("[data-liste]")].map(b => {
    const o = b.dataset.id ? { id: b.dataset.id } : {};
    for (const el of b.querySelectorAll("[data-pfad]")) o[el.dataset.pfad] = wert(el);
    return o;
  });
  return out;
}
// Änderungen werden sofort gespeichert, es gibt keinen Speichern-Knopf.
function formular(...kinder) {
  const f = h("form", { novalidate: true, onsubmit: ev => ev.preventDefault() }, kinder);
  f.addEventListener("change", ev => { const p = ev.target.dataset.pfad; if (p) speichere(lese(f)).then(ok => ok && ["netzbereich", "auto.aktiv", "wallbox.automatik"].includes(p) && zeichne()); });
  return f;
}
const netzliste = () => [["", "Bitte wählen"], ...Object.entries(S.netzbereiche).map(([k, v]) => [k, v.name])];
const RICHTUNGEN = [[0, "Süden"], [-45, "Südosten"], [45, "Südwesten"], [-90, "Osten"], [90, "Westen"], [-135, "Nordosten"], [135, "Nordwesten"], [180, "Norden"]];
const NEIGUNGEN = [[0, "flach"], [10, "10°"], [20, "20°"], [30, "30° (üblich)"], [45, "45° (steil)"], [90, "Fassade"]];
// Auswahl, die auch einen Wert behält, der nicht in der Liste steht
const zahlwahl = (pfad, text, liste, wert) => wahl(pfad, text, liste.some(([v]) => v === wert) ? liste : [...liste, [wert, `${z(wert, 0)}°`]], wert);
function flaechen() {
  const box = h("div", { "data-sammlung": "pv_flaechen" });
  const neu = (p, i) => { const b = h("section", { class: "karte", "data-liste": "" }, feld("kwp", "Leistung", { einheit: "kWp" }, p.kwp), h("div", { class: "zwei" }, zahlwahl("azimut", "Richtung", RICHTUNGEN, p.azimut), zahlwahl("neigung", "Dachneigung", NEIGUNGEN, p.neigung)),
    i > 0 && h("button", { type: "button", class: "text", onclick: () => { const f = box.closest("form"); b.remove(); speichere(lese(f)); } }, "Dachfläche entfernen")); return b; };
  box.append(...S.einstellungen.pv_flaechen.map(neu));
  return [box, h("button", { type: "button", class: "text", onclick: () => box.append(neu({ kwp: 5, neigung: 30, azimut: 90 }, box.children.length)) }, "+ Zweite Dachfläche")];
}
const standort = () => {
  const text = h("p", { class: "leise" }), zeige = () => text.textContent = `Gespeichert: ${z(S.einstellungen.breite, 2)} Nord, ${z(S.einstellungen.laenge, 2)} Ost`;
  zeige();
  const kann = window.isSecureContext && navigator.geolocation;
  return karte(h("b", {}, "Standort für die Sonnenprognose"), text, kann ? h("button", { type: "button", class: "zweit breit", onclick: () => navigator.geolocation.getCurrentPosition(
    async p => { if (await speichere({ breite: Number(p.coords.latitude.toFixed(2)), laenge: Number(p.coords.longitude.toFixed(2)) })) zeige(); },
    () => toast("Standort nicht verfügbar. Bitte am Handy den Standort einschalten.", true), { timeout: 20000, maximumAge: 3600000 }) }, "Standort vom Handy übernehmen")
    : h("div", { class: "zwei" }, feld("breite", "Breitengrad"), feld("laenge", "Längengrad")));
};

// Stromzähler: suchen und verbinden
function watt(w) { return `${w.netz_w >= 0 ? "Aus dem Netz" : "Ins Netz"}: ${z(Math.abs(w.netz_w) / 1000)} kW` + (w.pv_w != null ? `, vom Dach: ${z(w.pv_w / 1000)} kW` : ""); }
function suchkarte(zweit) {
  const antwort = h("div", { class: "antwort", role: "status" });
  const verbinde = async f => { setTimeout(auffrischen, 1500); if (await speichere({ zaehler: { art: "fronius", adresse: f.adresse, token: "", pfad_bezug: "", pfad_lieferung: "", pfad_pv: "" } })) { toast("Verbunden. " + watt(f), true); zeichne(); } };
  const knopf = h("button", { type: "button", class: "breit" + (zweit ? " zweit" : ""), onclick: async () => {
    knopf.disabled = true;
    antwort.replaceChildren(h("span", { class: "warte" }, "Suche läuft, das dauert bis zu 20 Sekunden …"));
    try {
      const { funde } = await sende("/api/zaehlersuche", "{}"), gut = funde.filter(f => f.netz_w != null);
      if (gut.length === 1) { antwort.replaceChildren(); await verbinde(gut[0]); }
      else if (gut.length) antwort.replaceChildren(h("p", {}, "Mehrere gefunden. Welcher misst am Netzanschluss?"), ...gut.map(f => h("button", { type: "button", class: "zweit breit", onclick: () => verbinde(f) }, watt(f))));
      else if (funde.length) antwort.replaceChildren(h("p", {}, `Ein Fronius wurde gefunden (${funde[0].adresse.replace("http://", "")}), aber: ${funde[0].fehler}.`));
      else antwort.replaceChildren(h("p", {}, h("b", {}, "Kein Fronius gefunden.")), h("p", {}, "Ist das Handy im selben WLAN wie der Wechselrichter? Ein Gäste-WLAN geht nicht."),
        h("p", { class: "leise" }, "Bei neueren Geräten (GEN24, Verto) muss am Wechselrichter unter „Kommunikation“ die „Solar API“ eingeschaltet sein."));
    } catch (x) { antwort.replaceChildren(h("p", {}, x.message)); }
    knopf.disabled = false;
  } }, zweit ? "Neu suchen" : "Fronius im WLAN suchen");
  return [knopf, antwort];
}

// Wattpilot: suchen, Passwort eingeben, verbinden
function wattpilotsuche(zweit) {
  const antwort = h("div", { class: "antwort", role: "status" }), alt = S.einstellungen.wallbox;
  const verbinde = async (f, passwort, knopf) => {
    if (knopf) { knopf.disabled = true; knopf.textContent = "Wird verbunden …"; }
    try { await sende("/api/wallbox/verbinden", JSON.stringify({ adresse: f.adresse, seriennr: f.seriennr || "", passwort })); await hole(); toast("Wattpilot verbunden", true); zeichne(); setTimeout(auffrischen, 1500); return true; }
    catch (x) { toast(x.message, true); if (knopf) { knopf.disabled = false; knopf.textContent = "Verbinden"; } return false; }
  };
  const frage = f => {
    const pw = h("input", { type: "password", autocomplete: "off", required: true }), knopf = h("button", { class: "breit" }, "Verbinden");
    antwort.replaceChildren(h("form", { onsubmit: ev => { ev.preventDefault(); pw.blur(); verbinde(f, pw.value, knopf); } }, h("p", {}, h("b", {}, `${f.name} gefunden.`)), h("label", {}, "Passwort des Wattpilot", pw),
      h("p", { class: "leise" }, "Das Passwort aus der Wattpilot-App. Es steht auch auf der Karte, die beim Gerät dabei war. Es ist nicht das Passwort von Solar.web."), knopf));
    pw.focus();
  };
  const knopf = h("button", { type: "button", class: "breit" + (zweit ? " zweit" : ""), onclick: async () => {
    knopf.disabled = true;
    antwort.replaceChildren(h("span", { class: "warte" }, "Suche läuft, das dauert bis zu 20 Sekunden …"));
    try {
      const { funde } = await sende("/api/wallboxsuche", "{}"), derselbe = zweit && funde.find(f => f.seriennr === alt.seriennr);
      if (derselbe) { antwort.replaceChildren(); await verbinde(derselbe, ""); }
      else if (funde.length === 1) frage(funde[0]);
      else if (funde.length) antwort.replaceChildren(h("p", {}, "Mehrere gefunden. Welcher ist es?"), ...funde.map(f => h("button", { type: "button", class: "zweit breit", onclick: () => frage(f) }, `${f.name} (${f.seriennr})`)));
      else antwort.replaceChildren(h("p", {}, h("b", {}, "Kein Wattpilot gefunden.")), h("p", {}, "Ist das Handy im selben WLAN wie der Wattpilot? Ein Gäste-WLAN geht nicht."));
    } catch (x) { antwort.replaceChildren(h("p", {}, x.message)); }
    knopf.disabled = false;
  } }, zweit ? "Neu suchen" : "Wattpilot im WLAN suchen");
  const adresse = h("input", { type: "text", inputmode: "url", placeholder: "192.168.0.60", autocomplete: "off" });
  return [knopf, antwort, !zweit && h("details", { class: "abstand" }, h("summary", { class: "leise" }, "Adresse von Hand eintragen"), h("p", {}), h("label", {}, "Adresse im Heimnetz", adresse), h("button", { type: "button", class: "zweit", onclick: () => adresse.value.trim() && frage({ adresse: adresse.value.trim(), name: "Adresse übernommen. Wattpilot" }) }, "Weiter"))];
}
function wattpilotkarte() {
  const w = S.wallbox, e = S.einstellungen.wallbox;
  if (!w) return karte(h("b", {}, "Fronius Wattpilot"), h("p", {}, "Mit dem Wattpilot siehst du, was das Auto lädt, und die App kann es zur günstigsten Zeit selbst einschalten."), wattpilotsuche());
  const b = w.stand;
  return [karte(h("b", {}, e.name), h("p", { class: "leise", "data-wallbox": "" }),
      formular(schalter("wallbox.automatik", "Zur günstigsten Zeit laden", "Die App schaltet den Wattpilot ein und danach wieder frei.")),
      e.automatik && [h("p", { class: "leise" }, "Das Handy muss zur Ladezeit zu Hause im WLAN sein. Sonst lädt der Wattpilot so, wie er eingestellt ist."),
        S.handy && h("p", { class: "leise" }, "Stell den Akku für diese App auf „Nicht eingeschränkt“, sonst verschläft das Handy den Start. ", h("a", { href: "/handy/einstellungen" }, "Einstellungen öffnen")),
        b && b.modus === 3 && h("div", { class: "hinweis" }, h("p", {}, "Der Wattpilot steht auf „Standard“. Da lädt er sofort nach dem Anstecken. Auf „Eco“ wartet er auf Sonnenstrom, und die App startet ihn zusätzlich zur günstigsten Zeit."), h("button", { type: "button", class: "breit", onclick: () => schalte({ modus: 4 }) }, "Auf Eco umstellen"))]),
    karte(wattpilotsuche(true), h("button", { type: "button", class: "text", onclick: async () => { try { await sende("/api/wallbox/trennen", "{}"); await hole(); zeichne(); } catch (x) { toast(x.message, true); } } }, "Wattpilot entfernen"))];
}

// --- Einstellungen: Unterseiten ----------------------------------------------
const ZAEHLER = [["aus", "keines"], ["fronius", "Fronius"], ["shelly", "Shelly Pro 3EM"], ["adapter", "Smart-Meter-Adapter (Kundenschnittstelle)"], ["homeassistant", "Home Assistant"], ["frei", "anderes (JSON-Adresse)"]];
const UNTERSEITEN = {
  tarif: ["Stromtarif", "tarif", e => e.tarifart === "fix" ? "Fixpreis" : e.preisraster === 60 ? "Stündlich (aWATTar HOURLY)" : "Viertelstündlich", () => {
    const e = S.einstellungen, fix = e.tarifart === "fix";
    const art = h("select", { onchange: async () => { const [a, r] = art.value.split(":"); if (await speichere({ tarifart: a, preisraster: Number(r) })) zeichne(); } },
      h("option", { value: "spot:60" }, "Stündlich (aWATTar HOURLY)"), h("option", { value: "spot:15" }, "Viertelstündlich"), h("option", { value: "fix:60" }, "Fixpreis"));
    art.value = fix ? "fix:60" : `spot:${e.preisraster}`;
    return [karte(h("label", {}, "Was hast du für einen Tarif?", art), fix && feld("fixpreis_ct", "Energiepreis netto", { einheit: "ct/kWh" }), feld("einspeise_ct", "Was bekommst du für eingespeisten Strom?", { inputmode: null, einheit: "ct/kWh" })),
      !fix && mehr(feld("aufschlag_ct", "Aufschlag des Anbieters, netto", { einheit: "ct/kWh" }), feld("aufschlag_prozent", "Aufschlag in Prozent", { einheit: "%" }))];
  }],
  netz: ["Netzbetreiber", "netz", e => e.netzbereich ? S.netzbereiche[e.netzbereich].name + (S.plan.tarif.ap_geschaetzt ? ", Preis geschätzt" : "") : ["Bitte wählen"], () => [
    karte(wahl("netzbereich", "In welchem Netzgebiet wohnst du?", netzliste()), h("p", { class: "leise" }, "Meist das Bundesland. Steht auf der Stromrechnung beim Netzbetreiber.")),
    karte(feld("netz_ap_ct", "Netzpreis laut Rechnung (Arbeitspreis, netto)", { placeholder: "automatisch", einheit: "ct/kWh" }),
      h("p", { class: "leise" }, S.plan.tarif.ap_geschaetzt ? "Für dein Gebiet kenne ich den Preis nicht und rechne mit 7 ct. Mit dem Wert von der Rechnung stimmen die Kosten genauer." : "Nur ausfüllen, wenn auf deiner Rechnung etwas anderes steht als hier verwendet.")),
    mehr(schalter("viertelstunden_optin", "Smart Meter misst Viertelstunden", "Nötig für die verbilligten Netzzeiten"), h("p", {}),
      feld("netz_verlust_ct", "Netzverlustentgelt", { placeholder: "automatisch", einheit: "ct/kWh" }), feld("lp_eur_kw", "Leistungspreis", { placeholder: "automatisch", einheit: "€/kW" }),
      feld("lp_ab", "Leistungspreis gilt ab", { type: "date", step: null, inputmode: null }), feld("elektrizitaetsabgabe_ct", "Elektrizitätsabgabe", { einheit: "ct/kWh" }),
      feld("foerderbeitrag_ct", "Erneuerbaren-Förderbeitrag", { einheit: "ct/kWh" }), feld("gebrauchsabgabe_prozent", "Gebrauchsabgabe (z. B. Wien)", { einheit: "%" }))]],
  pv: ["Photovoltaik", "sonne", e => z(e.pv_flaechen.reduce((n, f) => n + f.kwp, 0)) + " kWp", () => [flaechen(), standort(), mehr(feld("pv_wr_kw", "Leistung des Wechselrichters", { placeholder: "keine Grenze", einheit: "kW" }))]],
  zaehler: ["Stromzähler", "zaehler", e => e.zaehler.art === "aus" ? ["Noch nicht verbunden"] : ZAEHLER.find(a => a[0] === e.zaehler.art)[1] + (S.live ? ", verbunden" : ", gerade nicht erreichbar"), () => {
    const e = S.einstellungen.zaehler, an = e.art !== "aus", stand = h("p", { "data-live": "" }), test = h("p", { class: "antwort", role: "status" });
    const art = h("select", { "data-pfad": "zaehler.art" }, ZAEHLER.map(([v, n]) => h("option", { value: v }, n))); art.value = e.art;
    const hand = h("form", { onsubmit: async ev => { ev.preventDefault(); document.activeElement.blur(); if (await speichere(lese(hand))) zeichne(); } }, h("label", {}, "Gerät", art),
      textfeld("zaehler.adresse", "Adresse im Heimnetz", { placeholder: "192.168.0.50", inputmode: "url" }), textfeld("zaehler.token", "Token (falls nötig)", { type: "password", autocomplete: "new-password" }),
      h("details", {}, h("summary", { class: "leise" }, "Für Fachleute"), h("p", {}), textfeld("zaehler.pfad_bezug", "Pfad Netzleistung in W", { placeholder: "automatisch" }), textfeld("zaehler.pfad_lieferung", "Pfad Einspeisung in W", { placeholder: "automatisch" }),
        textfeld("zaehler.pfad_pv", "Pfad PV-Leistung in W", { placeholder: "automatisch" }), schalter("zaehler.tls_pruefen", "Zertifikat prüfen")),
      h("p", {}), h("div", { class: "zwei" }, h("button", { type: "button", class: "zweit", onclick: async () => { test.textContent = "Wird abgefragt …"; try { test.textContent = "Funktioniert. " + watt(await sende("/api/zaehlertest", JSON.stringify(lese(hand).zaehler))) + "."; } catch (x) { test.textContent = x.message; } } }, "Testen"), h("button", {}, "Speichern")), test);
    return [an ? karte(h("b", {}, ZAEHLER.find(a => a[0] === e.art)[1]), stand, suchkarte(true))
      : karte(h("p", {}, "Mit dem Stromzähler zeigt die App, was gerade vom Dach kommt, und warnt vor Stromspitzen."), suchkarte()),
      an && S.handy && karte(schalter("zaehler.hintergrund", "Auch überwachen, wenn die App zu ist", "Für die Warnung vor Stromspitzen. Braucht mehr Akku.")),
      h("details", { class: "mehr" }, h("summary", {}, "Anderes Gerät oder von Hand eintragen"), h("div", { class: "karte" }, hand))];
  }],
  auto: ["Auto und Wattpilot", "auto", e => !e.auto.aktiv ? "kein E-Auto" : S.wallbox ? "Wattpilot, " + (e.wallbox.automatik ? "lädt automatisch" : "verbunden") : `${e.auto.phasen}-phasig, ${e.auto.ampere_max} A`, () => [
    formular(karte(schalter("auto.aktiv", "Ich lade ein E-Auto zu Hause"))), S.einstellungen.auto.aktiv && wattpilotkarte(),
    S.einstellungen.auto.aktiv && formular(karte(h("div", { class: "zwei" }, wahl("auto.phasen", "Phasen", [["1", "1-phasig"], ["2", "2-phasig"], ["3", "3-phasig"]]), feld("auto.ampere_max", "Ladestrom", { einheit: "A" })),
      wahl("auto.lade_art", S.wallbox ? "Wie soll geladen werden?" : "Kann die Wallbox Pausen machen?", S.wallbox ? [["durchgehend", "In einem Stück"], ["flexibel", "Mit Pausen, noch billiger"]] : [["durchgehend", "Nein, in einem Stück laden"], ["flexibel", "Ja, mit Pausen"]])),
    mehr(h("p", {}, "Werktags nicht zu Hause:"), h("div", { class: "zwei" }, zeitfeld("auto.weg_von", "von"), zeitfeld("auto.weg_bis", "bis"))))]],
  geraete: ["Geräte", "geraet", e => e.geraete.map(g => g.name).join(", ") || "keine", () => {
    const box = h("div", { class: "liste", "data-sammlung": "geraete" });
    const neu = (p, auf) => {
      const name = h("b", {}, p.name), b = h("details", { "data-liste": "", "data-id": p.id || "", open: auf }, h("summary", { class: "zeile" }, h("div", { class: "text" }, name, h("span", {}, `${z(p.kwh)} kWh, ${p.dauer_min} Min.`)), symbol("pfeil", "pfeil")),
        h("div", { class: "inhalt" }, textfeld("name", "Name", { oninput: ev => name.textContent = ev.target.value }, p.name), h("div", { class: "zwei" }, feld("kwh", "Verbrauch", { einheit: "kWh" }, p.kwh), feld("dauer_min", "Dauer", { einheit: "Min." }, p.dauer_min)),
          h("div", { class: "zwei" }, zeitfeld("von", "Frühestens", p.von), zeitfeld("bis", "Fertig bis", p.bis)), schalter("melden", "Melden, wenn es am günstigsten ist", "", p.melden), schalter("heizt", "Heizt am Anfang", "z. B. Waschmaschine, Geschirrspüler", p.heizt),
          h("button", { type: "button", class: "text", onclick: () => { const f = box.closest("form"); b.remove(); speichere(lese(f)); } }, "Gerät entfernen")));
      return b;
    };
    box.append(...S.einstellungen.geraete.map(p => neu(p, false)));
    return [box, h("button", { type: "button", class: "zweit breit", onclick: async () => { const b = neu({ name: "Neues Gerät", kwh: 1, dauer_min: 60, von: "07:00", bis: "22:00", melden: true }, true); box.append(b); await speichere(lese(box.closest("form"))); const l = S.einstellungen.geraete; b.dataset.id = l[l.length - 1].id; $("input", b).select(); } }, "+ Gerät hinzufügen")];
  }],
  meldungen: ["Meldungen", "glocke", e => { const m = e.melden, n = [m.tagesvorschau, m.auto, m.spitze, m.ueberschuss].filter(Boolean).length; return n ? `${n} von 4 eingeschaltet` : "aus"; }, () => [
    !S.handy && karte(h("p", {}, "Installiere die kostenlose App „ntfy“ und abonniere dort dieses Thema. Wer es kennt, kann mitlesen."), textfeld("melden.thema", "Thema"), textfeld("melden.server", "Server")),
    karte(schalter("melden.tagesvorschau", "Beste Zeiten für morgen", "am Nachmittag, sobald die Preise da sind"), schalter("melden.auto", "Auto laden", "wenn es losgehen soll"),
      schalter("melden.spitze", "Warnung vor Stromspitzen", "braucht den Stromzähler"), schalter("melden.ueberschuss", "Sonnenstrom übrig", "braucht den Stromzähler")),
    S.handy && karte(h("p", {}, "Kommen Meldungen zu spät? Dann stell den Akku für diese App auf „Nicht eingeschränkt“."), h("a", { class: "text", href: "/handy/einstellungen" }, "Android-Einstellungen öffnen")),
    h("button", { type: "button", class: "zweit breit", onclick: async () => { try { await sende("/api/testmeldung", "{}"); toast("Testmeldung verschickt"); } catch (x) { toast(x.message, true); } } }, "Testmeldung schicken"), h("p", {}),
    mehr(h("div", { class: "zwei" }, zeitfeld("melden.ruhe_von", "Nachtruhe von"), zeitfeld("melden.ruhe_bis", "bis")), zeitfeld("melden.abend", "Nachtladung ankündigen um"),
      feld("melden.spitze_ab_kw", "Spitzenwarnung ab", { einheit: "kW" }), feld("melden.ueberschuss_ab_kw", "Sonnenstrom melden ab", { einheit: "kW" }))]],
  haushalt: ["Haushalt", "blitz", e => z(e.jahresverbrauch_kwh, 0) + " kWh im Jahr", () => [
    karte(feld("jahresverbrauch_kwh", "Stromverbrauch im Jahr ohne Auto", { einheit: "kWh" })),
    mehr(feld("grundspitze_kw", "Übliche Spitze beim Kochen usw.", { einheit: "kW" }), feld("max_bezug_kw", "Beim Laden nie mehr aus dem Netz als", { placeholder: "keine Grenze", einheit: "kW" }))]],
};
const link = (ziel, bild, name, unter) => { const warnt = Array.isArray(unter); return h("a", { class: "zeile", href: "#" + ziel }, symbol(bild), h("div", { class: "text" }, h("b", {}, name), h("span", { class: warnt ? "pruefen" : null }, warnt ? unter[0] : unter)), symbol("pfeil", "pfeil")); };
function seiteEinstellungen() {
  const e = S.einstellungen, l = (...ids) => h("div", { class: "liste" }, ids.map(id => link("einstellungen/" + id, UNTERSEITEN[id][1], UNTERSEITEN[id][0], UNTERSEITEN[id][2](e))));
  return [h("h1", {}, "Einstellungen"), l("zaehler", "pv", "auto", "geraete"), l("meldungen"), l("tarif", "netz", "haushalt"), h("a", { class: "text", href: "#einrichten/1" }, "Einrichtung noch einmal durchgehen")];
}

// --- Einrichtung in vier Schritten -------------------------------------------
function seiteEinrichten(schritt) {
  const n = Math.min(4, Math.max(1, Number(schritt) || 1)), e = S.einstellungen;
  const weiter = (text = "Weiter", zweit) => h("button", { type: "button", class: "breit" + (zweit ? " zweit" : ""), onclick: async () => {
    if (n === 1 && !S.einstellungen.netzbereich) return toast("Bitte wähle dein Netzgebiet.");
    if (n < 4) gehe("einrichten/" + (n + 1)); else if (await speichere({ eingerichtet: true })) gehe("");
  } }, text);
  const seite = {
    1: () => [h("h1", {}, "Wo wohnst du?"), karte(wahl("netzbereich", "Netzgebiet, meist das Bundesland", netzliste())), h("p", { class: "leise" }, "Als Tarif ist aWATTar HOURLY eingestellt. Ändern kannst du alles später."), weiter()],
    2: () => [h("h1", {}, "Deine PV-Anlage"), flaechen(), h("p", {}), karte(feld("einspeise_ct", "Was bekommst du für eingespeisten Strom?", { inputmode: null, einheit: "ct/kWh" })), standort(), weiter()],
    3: () => [h("h1", {}, "Stromzähler verbinden"), e.zaehler.art !== "aus" ? [karte(h("b", {}, "Verbunden"), h("p", { "data-live": "" })), weiter()]
      : [karte(h("p", {}, "Mit deinem Fronius sieht die App, was gerade vom Dach kommt, und warnt vor Stromspitzen. Das Handy muss dafür im WLAN zu Hause sein."), suchkarte()), weiter("Später verbinden", true)]],
    4: () => [h("h1", {}, "Meldungen"), karte(h("p", {}, "Die App meldet sich, wenn Strom günstig ist. Probier es aus:"), h("button", { type: "button", class: "zweit breit", onclick: async () => { try { await sende("/api/testmeldung", "{}"); toast("Testmeldung verschickt"); } catch (x) { toast(x.message, true); } } }, "Testmeldung schicken")),
      S.handy && karte(h("p", {}, "Damit nichts zu spät kommt: Stell bei „Akku“ die Option „Nicht eingeschränkt“ ein."), h("a", { class: "text", href: "/handy/einstellungen" }, "Android-Einstellungen öffnen")), weiter("Fertig")],
  }[n];
  return [n > 1 && h("a", { class: "zurueck", href: "#einrichten/" + (n - 1) }, symbol("pfeil"), "Zurück"), h("div", { class: "punkte", role: "img", "aria-label": `Schritt ${n} von 4` }, [1, 2, 3, 4].map(i => h("i", { class: i <= n ? "an" : null }))), formular(seite())];
}

// --- Ablauf ------------------------------------------------------------------
const LEISTE = [["", "blitz", "Jetzt"], ["anlage", "sonne", "Anlage"], ["verlauf", "verlauf", "Verlauf"], ["einstellungen", "regler", "Einstellungen"]];
const ort = () => decodeURIComponent(location.hash.slice(1)).split("/");
const gehe = ziel => { location.hash = ziel; };
// Zurück-Taste am Handy. false = App verlassen.
function zurueck() {
  const [a, b] = ort();
  if (a === "einstellungen" && b) gehe("einstellungen");
  else if (a === "einrichten" && Number(b) > 1) gehe("einrichten/" + (b - 1));
  else if (a && !(a === "einrichten" && !S.einstellungen.eingerichtet)) gehe("");
  else return false;
  return true;
}
window.zurueck = zurueck;
// neu: "seite" nach einem Seitenwechsel, "bild" nach dem Umschalten eines Diagramms.
// Beim Auffrischen bewegt sich nur, was sich geändert hat.
function zeichne(neu = "") {
  if (!S) return;
  let [a, b] = ort();
  if (!S.einstellungen.eingerichtet && !S.demo) a = "einrichten";
  const bauen = { verlauf: seiteVerlauf, anlage: seiteAnlage, einrichten: () => seiteEinrichten(b),
    einstellungen: () => UNTERSEITEN[b] ? [h("a", { class: "zurueck", href: "#einstellungen" }, symbol("pfeil"), "Einstellungen"), h("h1", {}, UNTERSEITEN[b][0]), ["zaehler", "auto"].includes(b) ? h("div", {}, UNTERSEITEN[b][3]()) : formular(UNTERSEITEN[b][3]())] : seiteEinstellungen() };
  $("#tipp").hidden = true;
  $("#seite").className = neu;
  $("#seite").replaceChildren(...(bauen[a] || seiteJetzt)().flat(9).filter(Boolean));
  const leiste = $("#leiste");
  leiste.hidden = a === "einrichten";
  leiste.replaceChildren(...LEISTE.filter(([ziel]) => ziel !== "anlage" || hatAnlage()).map(([ziel, bild, name]) => h("a", { href: "#" + ziel, "aria-current": (bauen[a] ? a : "") === ziel ? "page" : null }, symbol(bild), name)));
  // Die Zählerseite speichert nicht von selbst, nur der Schalter für den Hintergrund schon.
  const hg = $("[data-pfad='zaehler.hintergrund']");
  if (hg) hg.addEventListener("change", () => speichere({ zaehler: { hintergrund: hg.checked } }));
  livewerte();
}
function livewerte() {
  const el = $("[data-live]");
  if (el) el.textContent = S.live ? watt(S.live) : S.fehler.zaehler || "Wird abgefragt …";
  const w = S.wallbox, b = w && w.stand, wb = $("[data-wallbox]");
  if (wb) wb.textContent = b ? "Verbunden. " + { leer: "Kein Auto angesteckt.", steckt: "Auto angesteckt.", laedt: `Auto lädt mit ${z(b.kw)} kW.`, fehler: "Der Wattpilot meldet einen Fehler." }[b.zustand] : w.fehler ? `Gerade nicht erreichbar (${w.fehler}).` : "Wird verbunden …";
}
async function hole() {
  const r = await fetch("/api/status");
  if (!r.ok) throw new Error("Keine Verbindung");
  S = await r.json();
}
// Nicht neu bauen, während jemand tippt oder einen Wert im Diagramm ansieht.
const darfNeuZeichnen = () => { const [, b] = ort(), el = document.activeElement; return !b && ort()[0] !== "einrichten" && (S.einstellungen.eingerichtet || S.demo) && !(el && el.matches("input, select, .diagramm svg")) && $("#tipp").hidden; };
let gleich;
async function auffrischen() {
  try { await hole(); }
  catch { if (!S) $("#seite").replaceChildren(h("div", { class: "hinweis" }, "Keine Verbindung zum Stromwächter. Bitte die App neu starten.")); return; }
  const leer = !$("#seite").childElementCount;
  if (leer || darfNeuZeichnen()) zeichne(leer ? "seite" : ""); else livewerte();
  if (ort()[0] === "anlage") holeAnlage();
  // Der Wattpilot braucht nach dem Öffnen einen Moment. Dann nicht zehn Sekunden warten.
  clearTimeout(gleich);
  if (S.wallbox && !S.wallbox.stand && !S.wallbox.fehler) gleich = setTimeout(auffrischen, 1000);
}
addEventListener("hashchange", () => { zeichne("seite"); scrollTo(0, 0); if (S && ort()[0] === "anlage") holeAnlage(); });
let warte; addEventListener("resize", () => { clearTimeout(warte); warte = setTimeout(() => { if (["verlauf", "anlage"].includes(ort()[0]) && darfNeuZeichnen()) zeichne(); }, 150); });
auffrischen(); setInterval(() => { if (!document.hidden) auffrischen(); }, 10000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) auffrischen(); });
