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
let S = null, formGebaut = false;

// Alles über textContent, nie über innerHTML: Namen und Werte kommen von außen.
function h(name, attr, ...kinder) {
  const el = document.createElement(name);
  for (const [k, v] of Object.entries(attr || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kinder.flat().filter(k => k != null && k !== false));
  return el;
}
function g(name, attr, text) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", name);
  for (const [k, v] of Object.entries(attr)) el.setAttribute(k, v);
  if (text != null) el.textContent = text;
  return el;
}
async function sende(pfad, koerper) {
  const r = await fetch(pfad, { method: "POST", headers: { "X-Stromwaechter": "1" }, body: koerper });
  const d = await r.json();
  if (!r.ok) throw new Error(d.fehler || "Fehler " + r.status);
  return d;
}

// --- Oben: jetzt -------------------------------------------------------------
const STUFEN = {
  sonne: ["☀", "Sonnenstrom übrig, jetzt einschalten"], guenstig: ["✓", "Jetzt günstig"],
  mittel: ["–", "Jetzt mittel"], teuer: ["!", "Jetzt teuer, wenn möglich warten"],
  gleich: ["=", "Netzpreis heute den ganzen Tag fast gleich"],
};
function zeigeJetzt() {
  const j = S.plan.jetzt, ziel = $("#jetzt");
  if (!j) { ziel.replaceChildren(h("h2", {}, "Strompreis jetzt"), h("p", {}, "Noch keine Preise vorhanden. Sie werden geladen, sobald eine Verbindung besteht.")); return; }
  const [zeichen, text] = STUFEN[j.stufe];
  const teile = [
    h("div", { class: "marke " + j.stufe }, h("i", { "aria-hidden": "true" }, zeichen), text),
    h("div", { class: "gross" }, z(j.netz_ct), " ", h("small", {}, "ct/kWh aus dem Netz")),
    h("p", { class: "leise" }, `Heute zwischen ${z(j.min_ct)} und ${z(j.max_ct)} ct.`
      + (j.ueberschuss_kw >= .5 ? ` ${j.gemessen ? "Gerade" : "Laut Prognose"} sind ${z(j.ueberschuss_kw)} kW Sonnenstrom übrig.` : "")),
  ];
  const l = S.live;
  if (l) {
    const kw = l.netz_w / 1000, sp = S.plan.spitzen.aktuell_kw || 0;
    const box = h("div", { class: "live" }, h("strong", {}, kw >= 0 ? `Bezug ${z(kw)} kW` : `Einspeisung ${z(-kw)} kW`),
      l.pv_w != null ? h("span", { class: "leise" }, `  ·  PV ${z(l.pv_w / 1000)} kW`) : null);
    if (l.prognose) {
      const grenze = Math.max(sp, S.einstellungen.melden.spitze_ab_kw), a = l.prognose.kw / grenze;
      const balken = h("b", {}); balken.style.width = Math.min(100, a * 100) + "%";
      box.append(h("div", { class: "messer" + (a > 1 ? " krit" : a > .8 ? " warn" : "") }, balken),
        h("div", { class: "leise" }, `Diese Viertelstunde läuft auf ${z(l.prognose.kw)} kW zu. Grenze: ${z(grenze)} kW`
          + (sp >= grenze ? " (höchste Spitze diesen Monat)." : " (deine Warnschwelle).") + (a > 1 ? " Zu hoch, bitte etwas abschalten." : "")));
    }
    teile.push(box);
  }
  ziel.replaceChildren(...teile);
}

// --- Empfehlungen ------------------------------------------------------------
function zeigeGeraete() {
  const zeilen = S.plan.geraete.map(d => {
    const spalte = (name, p) => h("div", {}, h("span", {}, name),
      p ? [h("b", {}, p.start <= S.jetzt_ts ? "jetzt" : uhr(p.start)), h("span", {}, euro(p.kosten_ct) + (p.pv_anteil >= .1 ? `, ${z(p.pv_anteil * 100, 0)} % Sonne` : "")
        + (p.geschaetzt ? " (geschätzt)" : ""))] : h("span", {}, name === "Heute" ? "geht sich heute nicht mehr aus" : "noch keine Preise"));
    const t = n => d.tage.find(x => x.tag === n);
    return h("div", { class: "geraet" }, h("strong", {}, d.name),
      h("div", { class: "zeiten" }, spalte("Heute", t("heute")), spalte("Morgen", t("morgen"))),
      d.jetzt_ct != null && !(t("heute") && t("heute").start <= S.jetzt_ts) ? h("span", { class: "leise" }, `Sofort einschalten: ${euro(d.jetzt_ct)}`) : null);
  });
  $("#geraete").replaceChildren(...(zeilen.length ? zeilen : [h("p", { class: "leise" }, "Keine Geräte angelegt. Das geht unten in den Einstellungen.")]));
}
function zeigeAuto() {
  const a = S.plan.auto, ziel = $("#auto");
  ziel.closest("section").hidden = !a;
  if (!a) return;
  const f = $("#autoform");
  if (!f.contains(document.activeElement)) { f.kwh.value = a.kwh; f.fertig_bis.value = a.fertig_bis; }
  if (!a.plan) {
    ziel.replaceChildren(h("p", { class: "ergebnis" }, a.kwh > 0 ? `Bis ${a.fertig_bis} geht sich das nicht aus. Weniger kWh oder eine spätere Uhrzeit wählen.` : "Nichts zu laden."));
    return;
  }
  const p = a.plan, spart = a.jetzt_ct != null ? a.jetzt_ct - p.kosten_ct : 0;
  ziel.replaceChildren(h("div", { class: "ergebnis" },
    h("b", {}, p.bloecke.map(b => `${uhr(b.start)}–${uhr(b.ende)}`).join(", ")), " ",
    h("span", {}, tag(p.start)),
    h("p", {}, p.ampere ? `Mit ${p.ampere} A laden (${z(p.kw)} kW).` : `Mit bis zu ${z(p.kw)} kW laden.`,
      ` Kostet ${euro(p.kosten_ct)}, das sind ${z(p.ct_kwh)} ct/kWh.`, p.pv_anteil >= .05 ? ` ${z(p.pv_anteil * 100, 0)} % davon kommen vom Dach.` : ""),
    h("p", { class: "leise" }, spart > 5 ? `Sofort mit voller Leistung: ${euro(a.jetzt_ct)}. Warten spart ${euro(spart)}. ` : "",
      `Höchster Netzbezug dabei: ${z(Math.max(0, p.netz_spitze_kw))} kW.`, p.geschaetzt ? " Ein Teil der Preise ist noch geschätzt, die echten kommen gegen 14 Uhr." : "")));
}

// --- Diagramme ---------------------------------------------------------------
const schritt = max => [1, 2, 5, 10, 20, 50].find(s => max / s <= 5) || 100;
function rahmen(ziel, hoehe, unten, maxWert, minWert, slots) {
  const B = ziel.clientWidth || 340, L = 34, R = 6, O = 10;
  const svg = g("svg", { viewBox: `0 0 ${B} ${hoehe}`, height: hoehe, tabindex: 0, role: "img" });
  const t0 = slots[0].start, t1 = slots[slots.length - 1].start + 900;
  const x = t => L + (t - t0) / (t1 - t0) * (B - L - R);
  const s = schritt(maxWert - minWert), oben = Math.ceil(maxWert / s) * s || s, tief = Math.floor(minWert / s) * s;
  const y = v => O + (oben - v) / (oben - tief) * (hoehe - unten - O);
  for (let v = tief; v <= oben + 1e-9; v += s) {
    svg.append(g("line", { x1: L, x2: B - R, y1: y(v), y2: y(v), class: v === 0 ? "achse" : "gitter" }),
      g("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, z(v, 0)));
  }
  const alle = B < 520 ? 6 : 3;
  for (const sl of slots) {
    const [st, mi] = uhr(sl.start).split(":").map(Number);
    if (mi || st % alle) continue;
    if (st === 0 && sl.start > t0) svg.append(g("line", { x1: x(sl.start), x2: x(sl.start), y1: O, y2: y(tief), class: "achse" }));
    svg.append(g("text", { x: x(sl.start), y: y(tief) + 16, "text-anchor": sl.start === t0 ? "start" : "middle" }, st === 0 ? tag(sl.start).split(",")[0].replace(".", "") : st));
  }
  const j = S.jetzt_ts;
  if (j > t0 && j < t1) svg.append(g("line", { x1: x(j), x2: x(j), y1: O, y2: y(tief), class: "jetzt" }),
    g("text", { x: x(j) + 4, y: O + 8, class: "stark" }, "jetzt"));
  return { svg, x, y, B, L, R, O, t0, t1, oben, tief };
}
function stufen(slots, x, y, f) {
  return slots.map((s, i) => `${i ? "L" : "M"}${x(s.start).toFixed(1)},${y(f(s)).toFixed(1)}H${x(s.start + 900).toFixed(1)}`).join("");
}
function linie(slots, x, y, f) {
  return slots.map((s, i) => `${i ? "L" : "M"}${x(s.start + 450).toFixed(1)},${y(f(s)).toFixed(1)}`).join("");
}
function tipp(r, slots, zeilen) {
  const kreuz = g("line", { y1: r.O, y2: r.y(r.tief), class: "kreuz", visibility: "hidden" }), box = $("#tipp");
  r.svg.append(kreuz);
  let i = slots.findIndex(s => s.start + 900 > S.jetzt_ts);
  const zeige = () => {
    const s = slots[i], rand = r.svg.getBoundingClientRect(), px = r.x(s.start + 450);
    kreuz.setAttribute("x1", px); kreuz.setAttribute("x2", px); kreuz.setAttribute("visibility", "visible");
    box.replaceChildren(h("div", {}, `${tag(s.start)} ${uhr(s.start)}`), ...zeilen(s).map(([w, n]) => h("div", {}, h("b", {}, w), n)));
    box.hidden = false;
    box.style.left = Math.max(8, Math.min(innerWidth - box.offsetWidth - 8, rand.left + px + 12)) + "px";
    box.style.top = Math.max(8, rand.top - box.offsetHeight + 30) + "px";
  };
  const weg = () => { box.hidden = true; kreuz.setAttribute("visibility", "hidden"); };
  r.svg.addEventListener("pointermove", e => {
    const t = r.t0 + (e.clientX - r.svg.getBoundingClientRect().left - r.L) / (r.B - r.L - r.R) * (r.t1 - r.t0);
    i = slots.reduce((b, s, k) => Math.abs(s.start + 450 - t) < Math.abs(slots[b].start + 450 - t) ? k : b, 0);
    zeige();
  });
  r.svg.addEventListener("pointerleave", weg);
  r.svg.addEventListener("blur", weg);
  r.svg.addEventListener("focus", () => { if (r.svg.matches(":focus-visible")) zeige(); });
  r.svg.addEventListener("keydown", e => {
    if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
    e.preventDefault(); i = Math.max(0, Math.min(slots.length - 1, i + (e.key === "ArrowLeft" ? -1 : 1))); zeige();
  });
}
function zeigePreis() {
  const ziel = $("#d-preis"), slots = S.plan.slots;
  if (!slots.length) { ziel.replaceChildren(); return; }
  const spuren = S.plan.geraete.map(d => ({ name: d.name, teile: d.tage.map(t => [t.start, t.ende]) }));
  if (S.plan.auto && S.plan.auto.plan) spuren.push({ name: "Auto", teile: S.plan.auto.plan.bloecke.map(b => [b.start, b.ende]) });
  const preise = slots.map(s => s.netz_ct), unten = 22 + spuren.length * 24;
  const r = rahmen(ziel, 190 + unten, unten, Math.max(...preise), Math.min(0, ...preise), slots);
  r.svg.setAttribute("aria-label", "Strompreis je Viertelstunde. Mit den Pfeiltasten durchgehen.");
  const sicher = slots.filter(s => !s.geschaetzt), rest = slots.filter(s => s.geschaetzt);
  for (const [teil, schwach] of [[sicher, ""], [rest, " schwach"]]) {
    if (!teil.length) continue;
    const d = stufen(teil, r.x, r.y, s => s.netz_ct);
    r.svg.append(g("path", { d: `${d}V${r.y(0)}H${r.x(teil[0].start)}Z`, class: "f1 hauch" }), g("path", { d, class: "l1" + schwach }));
  }
  if (rest.length) r.svg.append(g("text", { x: r.B - r.R, y: r.O + 8, "text-anchor": "end" }, "geschätzt"));
  spuren.forEach((sp, i) => {
    const oben = r.y(r.tief) + 26 + i * 24;
    for (const [a, b] of sp.teile) {
      const w = Math.max(4, r.x(b) - r.x(a));
      r.svg.append(g("rect", { x: r.x(a), y: oben, width: w, height: 12, rx: 4, class: "plan" }));
    }
    if (sp.teile.length) {
      // Name in die erste Lücke, in die er passt: hinter einem Balken, sonst vor dem ersten.
      const breite = 12 + sp.name.length * 7.4, t = sp.teile;
      const k = t.findIndex(([, b], j) => Math.max(r.x(b), r.x(t[j][0]) + 4) + breite <= (j + 1 < t.length ? r.x(t[j + 1][0]) : r.B));
      const links = k < 0 || (k > 0 && r.x(t[0][0]) - breite >= 0);
      r.svg.append(g("text", { x: links ? r.x(t[0][0]) - 6 : Math.max(r.x(t[k][1]), r.x(t[k][0]) + 4) + 6, y: oben + 10, "text-anchor": links ? "end" : "start", class: "stark" }, sp.name));
    }
  });
  tipp(r, slots, s => [[z(s.netz_ct) + " ct/kWh", s.geschaetzt ? "geschätzt" : "aus dem Netz"], ...(s.netz_rabatt ? [["−20 %", "auf den Netzpreis"]] : [])]);
  ziel.replaceChildren(r.svg);
}
function zeigePv() {
  const ziel = $("#d-pv"), slots = S.plan.slots;
  if (!slots.length) { ziel.replaceChildren(); return; }
  const r = rahmen(ziel, 200, 26, Math.max(1, ...slots.map(s => Math.max(s.pv_kw, s.last_kw))), 0, slots);
  r.svg.setAttribute("aria-label", "PV-Prognose und Hausverbrauch in kW. Mit den Pfeiltasten durchgehen.");
  const pv = linie(slots, r.x, r.y, s => s.pv_kw);
  r.svg.append(g("path", { d: `${pv}V${r.y(0)}H${r.x(slots[0].start + 450)}Z`, class: "f2 hauch" }), g("path", { d: pv, class: "l2" }),
    g("path", { d: linie(slots, r.x, r.y, s => s.last_kw), class: "l3" }));
  tipp(r, slots, s => [[z(s.pv_kw) + " kW", "PV-Anlage"], [z(s.last_kw) + " kW", "Haus"]]);
  ziel.replaceChildren(r.svg);
  const stunden = slots.filter(s => uhr(s.start).endsWith(":00"));
  $("#t-werte").replaceChildren(tabelle(["Zeit", "Netz ct/kWh", "PV kW", "Haus kW"],
    stunden.map(s => [`${tag(s.start)} ${uhr(s.start)}`, z(s.netz_ct) + (s.geschaetzt ? " *" : ""), z(s.pv_kw), z(s.last_kw)])));
}
const tabelle = (kopf, zeilen) => h("table", {}, h("thead", {}, h("tr", {}, kopf.map(k => h("th", { scope: "col" }, k)))),
  h("tbody", {}, zeilen.map(r => h("tr", {}, r.map(c => h("td", {}, c))))));

function zeigeSpitzen() {
  const t = S.plan.tarif, sp = S.plan.spitzen, m = sp.monate;
  const preis = `${z(t.lp_eur_kw, 2)} € netto je kW und Monat` + (t.lp_geschaetzt ? " (angenommen, der echte Preis steht noch nicht fest)" : "");
  const teile = [t.lp_aktiv ? `Der Leistungspreis gilt für dich: ${preis}.` : `Ab ${datum(t.lp_ab)} zahlst du voraussichtlich einen Leistungspreis: ${preis}.`,
    "Es zählt die höchste Viertelstunde im Monat."];
  if (!t.lp_aktiv) teile.push("Bis dahin siehst du hier, was deine Spitzen kosten würden.");
  if (sp.aktuell_kw != null) teile.push(`Diesen Monat bisher: ${z(sp.aktuell_kw)} kW am ${tag(sp.aktuell_start)} um ${uhr(sp.aktuell_start)}.`);
  $("#lp-text").textContent = teile.join(" ");
  const ziel = $("#d-spitzen");
  if (!m.length) { ziel.replaceChildren(h("p", { class: "leise" }, "Noch keine Messwerte. Zähler verbinden oder CSV-Datei einlesen.")); $("#t-spitzen").replaceChildren(); return; }
  const B = ziel.clientWidth || 340, H = 170, L = 34, O = 18, U = 24, max = Math.max(...m.map(x => x.kw), 2), s = schritt(max), oben = Math.ceil(max / s) * s;
  const svg = g("svg", { viewBox: `0 0 ${B} ${H}`, height: H, role: "img", "aria-label": "Höchste Viertelstunde je Monat in kW, Werte in der Tabelle darunter" });
  const y = v => O + (oben - v) / oben * (H - O - U), br = (B - L) / m.length, w = Math.min(24, br - 6);
  for (let v = 0; v <= oben + 1e-9; v += s) svg.append(g("line", { x1: L, x2: B, y1: y(v), y2: y(v), class: v ? "gitter" : "achse" }), g("text", { x: L - 6, y: y(v) + 4, "text-anchor": "end" }, z(v, 0)));
  m.forEach((x, i) => {
    const cx = L + br * (i + .5), h0 = Math.max(1, y(0) - y(x.kw)), rr = Math.min(4, h0);
    svg.append(g("path", { class: "f1", d: `M${cx - w / 2},${y(0)}v${-(h0 - rr)}q0,${-rr} ${rr},${-rr}h${w - 2 * rr}q${rr},0 ${rr},${rr}v${h0 - rr}z` }),
      g("text", { x: cx, y: H - 6, "text-anchor": "middle" }, x.monat.slice(5) + "/" + x.monat.slice(2, 4)));
    if (x.kw === max || i === m.length - 1) svg.append(g("text", { x: cx, y: y(x.kw) - 5, "text-anchor": "middle", class: "stark" }, z(x.kw)));
  });
  ziel.replaceChildren(h("p", { class: "leise" }, "Höchste Viertelstunde je Monat in kW"), svg);
  $("#t-spitzen").replaceChildren(tabelle(["Monat", "Spitze", "Wann", "Netzbezug", "Leistungspreis brutto"],
    [...m].reverse().map(x => [x.monat.slice(5) + "/" + x.monat.slice(0, 4), z(x.kw) + " kW", `${tag(x.start)} ${uhr(x.start)}`, z(x.kwh, 0) + " kWh", z(x.kosten_eur, 2) + " €"])));
}

function zeigeHinweise() {
  const t = S.plan.tarif, e = S.einstellungen, out = [];
  if (S.demo) out.push(h("div", { class: "hinweis" }, h("strong", {}, "Demo: "), "Alle Preise, Messwerte und Prognosen sind erfunden."));
  if (!e.eingerichtet && !S.demo) out.push(h("div", { class: "hinweis info" }, h("strong", {}, "Bitte zuerst einrichten. "), "Stromtarif, Netzbereich, Standort und PV-Anlage stehen noch auf Beispielwerten. Meldungen kommen erst danach. ", h("a", { href: "#einstellungen" }, "Zu den Einstellungen")));
  else if (t.ap_geschaetzt) out.push(h("div", { class: "hinweis" }, "Der Netz-Arbeitspreis ist ein Schätzwert (7 ct). Bitte den Wert von deiner Netzrechnung in den Einstellungen eintragen."));
  if (e.eingerichtet && e.tarifart === "fix") out.push(h("div", { class: "hinweis info" }, "Du hast einen Fixpreis-Tarif. Der Börsenpreis ändert deine Rechnung nicht. Günstiger wird es durch Sonnenstrom und die verbilligten Netzzeiten."));
  for (const f of S.fehler) out.push(h("div", { class: "hinweis" }, f));
  $("#hinweise").replaceChildren(...out);
}

// --- Einstellungen -----------------------------------------------------------
const feld = (name, text, wert, mehr = {}) => {
  const { einheit, ...attr } = mehr;
  const ein = h("input", { "data-pfad": name, type: "number", step: "any", inputmode: "decimal", ...attr }); ein.value = wert ?? "";
  return h("label", {}, text, einheit ? h("span", { class: "mit-einheit" }, ein, h("i", {}, einheit)) : ein);
};
const wahl = (name, text, wert, liste) => h("label", {}, text, (() => {
  const s = h("select", { "data-pfad": name }, liste.map(([v, n]) => h("option", { value: v }, n))); s.value = String(wert ?? ""); return s; })());
const haken = (name, text, wert) => { const c = h("input", { "data-pfad": name, type: "checkbox" }); c.checked = !!wert; return h("label", { class: "haken" }, c, text); };
const textfeld = (n, t, w, m = {}) => feld(n, t, w, { type: "text", step: null, inputmode: null, autocomplete: "off", ...m });
const zeitfeld = (n, t, w) => feld(n, t, w, { type: "time", step: null, inputmode: null });

const gruppe = (titel, offen, ...kinder) => h("details", { class: "gruppe", open: offen }, h("summary", {}, titel), kinder);

function baueForm() {
  const e = S.einstellungen, f = $("#einstform"), m = e.melden, a = e.auto, za = e.zaehler;
  const netz = Object.entries(S.netzbereiche).map(([k, v]) => [k, v.name]);
  const flaeche = p => { const b = h("div", { class: "block", "data-liste": "pv_flaechen" }, h("div", { class: "felder" },
      feld("kwp", "Leistung", p.kwp, { einheit: "kWp" }), feld("neigung", "Dachneigung", p.neigung, { einheit: "Grad" }),
      feld("azimut", "Ausrichtung (0 Süd, −90 Ost, 90 West)", p.azimut, { inputmode: null, einheit: "Grad" })),
    h("button", { type: "button", class: "zweit", onclick: () => b.remove() }, "Fläche entfernen")); return b; };
  const geraet = p => { const b = h("div", { class: "block", "data-liste": "geraete", "data-id": p.id || "" }, h("div", { class: "felder" },
      textfeld("name", "Name", p.name), feld("kwh", "Verbrauch je Lauf", p.kwh, { einheit: "kWh" }), feld("dauer_min", "Dauer", p.dauer_min, { einheit: "Min." }),
      zeitfeld("von", "Frühestens", p.von), zeitfeld("bis", "Fertig bis", p.bis)),
    haken("heizt", "Heizt am Anfang (Waschmaschine, Geschirrspüler)", p.heizt), haken("melden", "Zur besten Zeit aufs Handy melden", p.melden),
    h("button", { type: "button", class: "zweit", onclick: () => b.remove() }, "Gerät entfernen")); return b; };
  const flaechen = h("div", {}, e.pv_flaechen.map(flaeche)), geraete = h("div", {}, e.geraete.map(geraet));
  const antwort = h("p", { class: "antwort", role: "status" }), testz = h("p", { class: "antwort", role: "status" }), testm = h("p", { class: "antwort", role: "status" });
  const melde = (el, text, fehler) => { el.textContent = text; el.classList.toggle("fehler", !!fehler); };
  const ortung = h("button", { type: "button", class: "zweit", onclick: () => navigator.geolocation.getCurrentPosition(
    p => { $("[data-pfad=breite]", f).value = p.coords.latitude.toFixed(2); $("[data-pfad=laenge]", f).value = p.coords.longitude.toFixed(2); },
    () => melde(antwort, "Standort nicht verfügbar, bitte von Hand eintragen.", true)) }, "Standort übernehmen");
  f.replaceChildren(
    gruppe("Stromvertrag (Werte netto)", !e.eingerichtet,
      h("div", { class: "felder" },
      wahl("tarifart", "Tarif", e.tarifart, [["spot", "Spotpreis (stündlich oder viertelstündlich)"], ["fix", "Fixpreis"]]),
      wahl("preisraster", "Abrechnung", e.preisraster, [["60", "Stundenpreise (aWATTar HOURLY)"], ["15", "Viertelstundenpreise"]]),
      feld("aufschlag_ct", "Aufschlag (Spot)", e.aufschlag_ct, { einheit: "ct/kWh" }), feld("aufschlag_prozent", "Aufschlag (Spot)", e.aufschlag_prozent, { einheit: "%" }),
      feld("fixpreis_ct", "Energiepreis (Fixpreis)", e.fixpreis_ct, { einheit: "ct/kWh" }), feld("einspeise_ct", "Einspeisetarif", e.einspeise_ct, { inputmode: null, einheit: "ct/kWh" }))),
    gruppe("Netz und Abgaben (Werte netto)", !e.eingerichtet,
      h("div", { class: "felder" },
      wahl("netzbereich", "Netzbereich", e.netzbereich, [["", "Bitte wählen"], ...netz]),
      feld("netz_ap_ct", "Netz-Arbeitspreis laut Rechnung", e.netz_ap_ct, { placeholder: "automatisch", einheit: "ct/kWh" }),
      feld("netz_verlust_ct", "Netzverlustentgelt", e.netz_verlust_ct, { placeholder: "automatisch", einheit: "ct/kWh" }),
      feld("lp_eur_kw", "Leistungspreis", e.lp_eur_kw, { placeholder: "automatisch", einheit: "€/kW" }),
      feld("lp_ab", "Leistungspreis gilt ab", e.lp_ab, { type: "date", step: null, inputmode: null }),
      feld("elektrizitaetsabgabe_ct", "Elektrizitätsabgabe", e.elektrizitaetsabgabe_ct, { einheit: "ct/kWh" }),
      feld("foerderbeitrag_ct", "Erneuerbaren-Förderbeitrag", e.foerderbeitrag_ct, { einheit: "ct/kWh" }),
      feld("gebrauchsabgabe_prozent", "Gebrauchsabgabe (z. B. Wien)", e.gebrauchsabgabe_prozent, { einheit: "%" })),
    haken("viertelstunden_optin", "Smart Meter misst Viertelstunden (Opt-in). Nötig für die 20 % Netzrabatt von SNAP und WiNAP.", e.viertelstunden_optin)),
    gruppe("Haushalt", false,
      h("div", { class: "felder" },
      feld("jahresverbrauch_kwh", "Verbrauch pro Jahr ohne Auto", e.jahresverbrauch_kwh, { einheit: "kWh" }),
      feld("grundspitze_kw", "Übliche Spitze ohne Auto (Kochen usw.)", e.grundspitze_kw, { einheit: "kW" }),
      feld("max_bezug_kw", "Netzbezug nie über", e.max_bezug_kw, { placeholder: "keine Grenze", einheit: "kW" }))),
    gruppe("Photovoltaik", !e.eingerichtet,
      h("div", { class: "felder" },
      feld("breite", "Breitengrad", e.breite), feld("laenge", "Längengrad", e.laenge), window.isSecureContext && navigator.geolocation ? ortung : null,
      feld("pv_wr_kw", "Leistung Wechselrichter", e.pv_wr_kw, { placeholder: "keine Grenze", einheit: "kW" })), h("p", {}), flaechen,
    h("button", { type: "button", class: "zweit", onclick: () => flaechen.append(flaeche({ kwp: 5, neigung: 30, azimut: 90 })) }, "Dachfläche hinzufügen")),
    gruppe("Auto", false,
      haken("auto.aktiv", "Ich lade ein Elektroauto zu Hause", a.aktiv), h("div", { class: "felder" },
      wahl("auto.phasen", "Phasen", a.phasen, [["1", "1-phasig"], ["2", "2-phasig"], ["3", "3-phasig"]]), feld("auto.ampere_max", "Höchster Ladestrom", a.ampere_max, { einheit: "A" }),
      wahl("auto.lade_art", "Laden", a.lade_art, [["durchgehend", "in einem Stück (Timer)"], ["flexibel", "mit Pausen (steuerbare Wallbox)"]]),
      zeitfeld("auto.weg_von", "Werktags unterwegs von", a.weg_von), zeitfeld("auto.weg_bis", "bis", a.weg_bis))),
    gruppe("Geräte", false,
      geraete,
    h("button", { type: "button", class: "zweit", onclick: () => geraete.append(geraet({ name: "", kwh: 1, dauer_min: 60, von: "07:00", bis: "22:00" })) }, "Gerät hinzufügen")),
    gruppe("Smart Meter im Heimnetz", false,
      h("div", { class: "felder" },
      wahl("zaehler.art", "Gerät", za.art, [["aus", "keines"], ["fronius", "Fronius Wechselrichter mit Smart Meter"], ["shelly", "Shelly Pro 3EM"], ["adapter", "Smart-Meter-Adapter (Kundenschnittstelle)"], ["homeassistant", "Home Assistant"], ["frei", "anderes (JSON-Adresse)"]]),
      textfeld("zaehler.adresse", "Adresse", za.adresse, { placeholder: "http://192.168.0.50", inputmode: "url" }),
      textfeld("zaehler.token", "Token (falls nötig)", za.token, { type: "password", autocomplete: "new-password" }),
      textfeld("zaehler.pfad_bezug", "Pfad Netzleistung in W", za.pfad_bezug, { placeholder: "automatisch" }),
      textfeld("zaehler.pfad_lieferung", "Pfad Einspeisung in W", za.pfad_lieferung, { placeholder: "automatisch" }),
      textfeld("zaehler.pfad_pv", "Pfad PV-Leistung in W", za.pfad_pv, { placeholder: "automatisch" })),
    haken("zaehler.tls_pruefen", "Zertifikat prüfen. Nur abschalten, wenn das Gerät im Heimnetz ein eigenes Zertifikat hat.", za.tls_pruefen),
    S.handy ? haken("zaehler.hintergrund", "Zähler dauernd überwachen, auch wenn die App zu ist. Nötig für die Spitzenwarnung, braucht mehr Akku und geht nur im WLAN zu Hause.", za.hintergrund) : null,
    h("button", { type: "button", class: "zweit", onclick: async () => {
      melde(testz, "Wird abgefragt …");
      try { const w = await sende("/api/zaehlertest", JSON.stringify(lese().zaehler));
        melde(testz, `Funktioniert: ${w.netz_w >= 0 ? "Bezug" : "Einspeisung"} ${z(Math.abs(w.netz_w), 0)} W` + (w.pv_w != null ? `, PV ${z(w.pv_w, 0)} W` : "") + ". Bitte mit der Anzeige am Zähler vergleichen."); }
      catch (x) { melde(testz, x.message, true); } } }, "Zähler testen"), testz),
    gruppe("Meldungen aufs Handy", false,
      S.handy ? h("p", {}, "Die Meldungen kommen direkt von dieser App. Damit Android sie nicht verzögert, den Akku für Stromwächter auf „Nicht eingeschränkt“ stellen. ",
      h("a", { href: "/handy/einstellungen" }, "App-Einstellungen öffnen")) : h("p", { class: "leise" }, "Kostenlose App „ntfy“ installieren und dort dieses Thema abonnieren. Wer das Thema kennt, kann mitlesen, also nicht weitergeben."),
    h("div", { class: "felder" }, S.handy ? null : textfeld("melden.thema", "Thema", m.thema), S.handy ? null : textfeld("melden.server", "Server", m.server),
      zeitfeld("melden.ruhe_von", "Nachtruhe von", m.ruhe_von), zeitfeld("melden.ruhe_bis", "bis", m.ruhe_bis), zeitfeld("melden.abend", "Nachtladung ankündigen um", m.abend),
      feld("melden.spitze_ab_kw", "Spitzenwarnung ab", m.spitze_ab_kw, { einheit: "kW" }), feld("melden.ueberschuss_ab_kw", "Überschuss melden ab", m.ueberschuss_ab_kw, { einheit: "kW" })),
    haken("melden.tagesvorschau", "Beste Zeiten für morgen, sobald die Preise da sind", m.tagesvorschau), haken("melden.auto", "Auto laden", m.auto),
    haken("melden.spitze", "Warnung vor neuer Stromspitze (braucht Zähler, auch nachts)", m.spitze), haken("melden.ueberschuss", "Sonnenstrom übrig (braucht Zähler)", m.ueberschuss),
    h("button", { type: "button", class: "zweit", onclick: async () => {
      try { await sende("/api/testmeldung", "{}"); melde(testm, "Testmeldung verschickt."); } catch (x) { melde(testm, x.message, true); } } }, "Testmeldung schicken"), testm),
    h("div", { class: "knoepfe" }, h("button", {}, "Einstellungen speichern")), antwort);
  f.onsubmit = async ev => {
    ev.preventDefault();
    try { await sende("/api/einstellungen", JSON.stringify({ ...lese(), eingerichtet: true })); melde(antwort, "Gespeichert."); await lade(); }
    catch (x) { melde(antwort, x.message, true); }
  };
}
function lese() {
  const wert = el => el.type === "checkbox" ? el.checked : el.value === "" ? null : el.type === "number" ? Number(el.value) : el.value;
  const leerText = v => v === null ? "" : v, out = {}, f = $("#einstform");
  for (const el of f.querySelectorAll("[data-pfad]")) {
    if (el.closest("[data-liste]")) continue;
    const [a, b] = el.dataset.pfad.split("."), v = el.type === "number" || el.type === "checkbox" ? wert(el) : leerText(wert(el));
    if (b) (out[a] = out[a] || {})[b] = v; else out[a] = v;
  }
  for (const liste of ["pv_flaechen", "geraete"]) out[liste] = [...f.querySelectorAll(`[data-liste=${liste}]`)].map(b => {
    const o = b.dataset.id ? { id: b.dataset.id } : {};
    for (const el of b.querySelectorAll("[data-pfad]")) o[el.dataset.pfad] = el.type === "checkbox" ? el.checked : el.type === "number" ? wert(el) : el.value;
    return o;
  });
  return out;
}

// --- Ablauf ------------------------------------------------------------------
function zeichne() { zeigePreis(); zeigePv(); zeigeSpitzen(); }
async function lade() {
  try {
    const r = await fetch("/api/status");
    if (!r.ok) throw new Error();
    S = await r.json();
  } catch { $("#hinweise").replaceChildren(h("div", { class: "hinweis" }, "Keine Verbindung zum Stromwächter. Bitte neu starten.")); return; }
  zeigeHinweise(); zeigeJetzt(); zeigeGeraete(); zeigeAuto();
  if (!document.querySelector(".diagramm svg:hover, .diagramm svg:focus")) zeichne();
  if (!formGebaut) { baueForm(); formGebaut = true; }
}
$("#autoform").onsubmit = async ev => {
  ev.preventDefault();
  const f = ev.target;
  try { await sende("/api/einstellungen", JSON.stringify({ auto: { kwh: Number(f.kwh.value), fertig_bis: f.fertig_bis.value } })); document.activeElement.blur(); await lade(); }
  catch (x) { $("#auto").replaceChildren(h("p", { class: "antwort fehler" }, x.message)); }
};
$("#importform").onsubmit = async ev => {
  ev.preventDefault();
  const a = $(".antwort", ev.target);
  a.classList.remove("fehler"); a.textContent = "Wird eingelesen …";
  try { const d = await sende("/api/import", ev.target.datei.files[0]); a.textContent = `${d.anzahl.toLocaleString("de-AT")} Viertelstunden eingelesen (${tag(d.von)} bis ${tag(d.bis)}).`; await lade(); }
  catch (x) { a.classList.add("fehler"); a.textContent = x.message; }
};
let warte; addEventListener("resize", () => { clearTimeout(warte); warte = setTimeout(() => S && zeichne(), 150); });
lade(); setInterval(lade, 15000);
