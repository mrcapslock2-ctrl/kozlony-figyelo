"use strict";
const $ = (s, el = document) => el.querySelector(s);
const view = $("#view");
const PAGE = 20;
const state = { q: "", type: "", offset: 0, items: [], types: null };

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) =>
  ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

const toDate = (iso) => { if (!iso) return null; const d = new Date(iso.length === 10 ? iso + "T12:00:00" : iso); return isNaN(d) ? null : d; };
const fmtLong = (iso) => toDate(iso)?.toLocaleDateString("hu-HU", { year: "numeric", month: "long", day: "numeric" }) ?? "";
const fmtShort = (iso) => toDate(iso)?.toLocaleDateString("hu-HU", { month: "short", day: "numeric" }) ?? "";
const fmtWeekday = (iso) => toDate(iso)?.toLocaleDateString("hu-HU", { weekday: "long" }) ?? "";
const fmtMonth = (iso) => { const s = toDate(iso)?.toLocaleDateString("hu-HU", { year: "numeric", month: "long" }) ?? ""; return s.charAt(0).toUpperCase() + s.slice(1); };
const todayISO = () => new Date().toLocaleDateString("sv-SE");

function toast(msg) {
  const t = $("#toast");
  t.textContent = msg;
  t.classList.add("show");
  clearTimeout(t._h);
  t._h = setTimeout(() => t.classList.remove("show"), 3200);
}

async function api(path, opts = {}) {
  const headers = { "Content-Type": "application/json", ...(opts.headers || {}) };
  const tok = localStorage.getItem("adminToken");
  if (tok) headers["X-Admin-Token"] = tok;
  const r = await fetch(path, { ...opts, headers });
  if (r.status === 401) {
    const t = prompt("Ehhez a művelethez add meg az admin tokent:");
    if (t) { localStorage.setItem("adminToken", t); return api(path, opts); }
  }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `A szerver hibát jelzett (${r.status}).`);
  return r.json();
}

const skeleton = (n = 3) => Array.from({ length: n }, () => `<div class="skel"></div>`).join("");

/* ---------- megosztás ---------- */
const SHARE_ICON = `<svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 15V3m0 0L7.5 7.5M12 3l4.5 4.5M5 12v7a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-7" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const shareBtn = (path, title, label = "Megosztás") =>
  `<button class="sharebtn" data-share="${esc(path)}" data-title="${esc(title)}" aria-label="${esc(label)}: ${esc(title)}">${SHARE_ICON}<span>${esc(label)}</span></button>`;

async function doShare(path, title) {
  const url = location.origin + path;
  try {
    if (navigator.share) { await navigator.share({ title, url }); return; }
    await navigator.clipboard.writeText(url);
    toast("Link a vágólapra másolva");
  } catch (e) { if (e.name !== "AbortError") { prompt("Másold ki a linket:", url); } }
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-share]");
  if (b) { e.preventDefault(); e.stopPropagation(); doShare(b.dataset.share, b.dataset.title); }
});

/* ---------- közös elemek ---------- */
function hitCounts(pc) {
  const h = pc?.talalatok || [];
  return { contra: h.filter((x) => x.viszony.includes("ellentmond")).length,
           ok: h.filter((x) => x.viszony.includes("teljesít")).length };
}

function verdictsHTML(pc) {
  const c = hitCounts(pc);
  if (!c.contra && !c.ok) return "";
  return `<div class="verdicts">
    ${c.contra ? `<span class="v contra">${c.contra} ígérettel ellentétes</span>` : ""}
    ${c.ok ? `<span class="v ok">${c.ok} ígéretet teljesít</span>` : ""}</div>`;
}

function statusLine(it) {
  if (it.status === "error") return `<p class="failed">Nem sikerült feldolgozni: ${esc(it.error || "ismeretlen hiba")}</p>`;
  return `<p class="pending">Az összefoglaló készül…</p>`;
}

const isMK = (it) => (it.type || "") === "Magyar Közlöny";
const numberOf = (it) => (it.serial != null ? `${it.serial}.` : "–");
const TYPE_SHORT = { "Magyar Közlöny": "Magyar Közlöny", "Hivatalos Értesítő": "Hivatalos Értesítő" };

/* ---------- lista ---------- */
function todayHTML(it) {
  const s = it.summary;
  const items = s?.tetelek || [];
  return `<a class="today" href="#/kozlony/${it.id}">
    <div class="today-top">
      <span class="n">${esc(numberOf(it))}</span>
      <div class="meta"><b>${isMK(it) ? "Legfrissebb szám" : esc(it.type)}</b>${esc(fmtLong(it.pub_date))}, ${esc(fmtWeekday(it.pub_date))}</div>
    </div>
    ${s ? `<p class="headline">${esc(s.cimsor)}</p>` : statusLine(it)}
    ${items.length ? `<ul class="mini-toc">
      ${items.slice(0, 4).map((t) => `<li><span>${esc(t.cim)}</span></li>`).join("")}
      ${items.length > 4 ? `<li class="more"><span>és még ${items.length - 4} tétel</span></li>` : ""}</ul>` : ""}
    ${verdictsHTML(it.promise_check)}
  </a>`;
}

function entryHTML(it) {
  const s = it.summary;
  return `<a class="entry" href="#/kozlony/${it.id}">
    <div class="num"><span class="n">${esc(numberOf(it))}</span><span class="d">${esc(fmtShort(it.pub_date))}<br>${esc(fmtWeekday(it.pub_date))}</span></div>
    <div>
      ${isMK(it) ? "" : `<p class="kind">${esc(it.type)}</p>`}
      ${s ? `<p class="headline">${esc(s.cimsor)}</p>` : statusLine(it)}
      ${s ? `<p class="facts">${it.pages ? `<span>${it.pages} oldal</span>` : ""}<span>${(s.tetelek || []).length} tétel</span></p>` : ""}
      ${verdictsHTML(it.promise_check)}
    </div>
  </a>`;
}

function listBodyHTML(items, showToday) {
  let html = "", month = "", open = false;
  items.forEach((it, i) => {
    if (i === 0 && showToday) { html += todayHTML(it); return; }
    const m = fmtMonth(it.pub_date);
    if (m !== month) {
      if (open) html += "</div>";
      html += `<h2 class="month">${esc(m)}</h2><div class="ledger">`;
      month = m; open = true;
    }
    html += entryHTML(it);
  });
  if (open) html += "</div>";
  return html;
}

async function renderList(append = false) {
  if (!append) {
    state.offset = 0;
    if (!state.types) state.types = await api("/api/types").catch(() => []);
    view.innerHTML = `<div class="search">
        <svg width="18" height="18" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="6.5" fill="none" stroke="currentColor" stroke-width="2"/><path d="m16 16 4.5 4.5" stroke="currentColor" stroke-width="2" stroke-linecap="round"/></svg>
        <input id="q" type="search" aria-label="Keresés a közlönyökben" placeholder="Keresés: adó, nyugdíj, családi pótlék…" value="${esc(state.q)}">
      </div>
      ${state.types.length > 1 ? `<div class="chips" role="group" aria-label="Kiadvány">
        <button data-type="" class="${!state.type ? "on" : ""}">Mind</button>
        ${state.types.map((t) => `<button data-type="${esc(t)}" class="${state.type === t ? "on" : ""}">${esc(TYPE_SHORT[t] || t)}</button>`).join("")}
      </div>` : ""}
      <div id="list">${skeleton()}</div>`;
    let timer;
    $("#q").addEventListener("input", (e) => {
      clearTimeout(timer);
      timer = setTimeout(() => { state.q = e.target.value; renderList(); }, 300);
    });
    view.querySelectorAll(".chips button").forEach((b) => b.addEventListener("click", () => { state.type = b.dataset.type; renderList(); }));
  }
  const params = new URLSearchParams({ limit: PAGE, offset: state.offset, q: state.q, type: state.type });
  let items;
  try { items = await api(`/api/issues?${params}`); }
  catch (e) { $("#list").innerHTML = `<div class="empty"><b>Nem sikerült betölteni a listát.</b>${esc(e.message)} Ellenőrizd a kapcsolatot, és frissítsd az oldalt.</div>`; return; }
  state.items = append ? state.items.concat(items) : items;
  const list = $("#list");
  if (!state.items.length) {
    list.innerHTML = state.q
      ? `<div class="empty"><b>Nincs találat erre: „${esc(state.q)}”.</b>Próbálj rövidebb vagy általánosabb kifejezést.</div>`
      : `<div class="empty"><b>Még nincs feldolgozott szám.</b>Az első ellenőrzés az indításkor lefut; egy szám feldolgozása néhány percig tart.</div>`;
    return;
  }
  list.innerHTML = listBodyHTML(state.items, !state.q && !state.type) +
    (items.length === PAGE ? `<button class="btn loadmore" id="more">Régebbi számok</button>` : "");
  $("#more")?.addEventListener("click", () => { state.offset += PAGE; renderList(true); });
}

/* ---------- ígéret-találat (pecsét) ---------- */
const relClass = (v) => (v.includes("ellentmond") ? "contra" : "fulfil");
const stampText = (v) => ({ "ellentmond": "Ellentmond", "részben ellentmond": "Részben ellentmond",
  "teljesít": "Teljesíti", "részben teljesít": "Részben teljesíti" }[v] || v);
const confBars = (c) => { const n = { alacsony: 1, közepes: 2, magas: 3 }[c] || 1;
  return `<span class="bars" aria-hidden="true">${[1, 2, 3].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("")}</span>`; };

function saidHTML(p) {
  if (p.idezet && p.idezet_ellenorizve) {
    return `<p class="said">${esc(p.idezet)}</p>`;
  }
  return `<p class="said paraphrase">${esc(p.szoveg)}</p>`;
}

function verbatimBadge(p) {
  if (p.idezet && p.idezet_ellenorizve) return `<span class="vb ok" title="Az idézet betű szerint megtalálható a forrásban">Szó szerint, ellenőrizve</span>`;
  return `<span class="vb" title="${esc(p.idezet_hiba || "Még nincs ellenőrzött idézet")}">Összefoglalás</span>`;
}

function hitHTML(h, opts = {}) {
  const p = h.igeret;
  const issueId = opts.issueId ?? h.issue?.id;
  const sharePath = issueId != null && opts.idx != null ? `/s/h/${issueId}/${opts.idx}` : null;
  return `<article class="hit ${relClass(h.viszony)}" ${opts.anchor ? `id="${opts.anchor}"` : ""}>
    <div class="hit-top">
      ${opts.withIssue ? `<a class="hit-issue" href="#/kozlony/${h.issue.id}">${esc(h.issue.title.replace(/^Magyar Közlöny \d{4}\. évi /, ""))}, ${esc(fmtShort(h.issue.pub_date))}</a>` : ""}
      <span class="stamp press">${esc(stampText(h.viszony))}</span>
    </div>
    ${saidHTML(p)}
    <p class="attr">${esc(p.ki || "Ismeretlen forrás")}${p.datum ? `, ${esc(p.datum)}` : ""}${p.forras_url ? ` – <a href="${esc(p.forras_url)}" target="_blank" rel="noopener">forrás</a>` : ""} ${verbatimBadge(p)}</p>
    <div class="vs"><span class="para" aria-hidden="true">§</span>
      <div class="law"><b>${esc(h.tetel.azonosito)}</b><span>${esc(h.tetel.cim || "")}${h.tetel.oldal ? `, ${h.tetel.oldal}. oldal` : ""}</span></div></div>
    <p class="why">${esc(h.indoklas)}</p>
    ${h.idezet ? `<blockquote class="quote">${esc(h.idezet)}</blockquote>` : ""}
    <div class="hit-foot">
      <div class="conf">${confBars(h.bizonyossag)}<span>Bizonyosság: ${esc(h.bizonyossag)}</span></div>
      ${sharePath ? shareBtn(sharePath, `${stampText(h.viszony)}: ${p.szoveg}`) : ""}
    </div>
  </article>`;
}

/* ---------- tartalomjegyzék: csoportok, szűrés, lenyitható sorok ---------- */
const COMPACT_FROM = 9;   // ennyi tételtől tömör (lenyitható) a lista
const GROUP_PREVIEW = 4;  // tömör nézetben csoportonként ennyi látszik elsőre
const KINDS = [
  ["torveny", "Törvények", "Törvény", (x) => /törvény/.test(x)],
  ["kormrend", "Kormányrendeletek", "Korm. rendelet", (x) => /korm/.test(x) && /rendelet/.test(x)],
  ["rend", "Miniszteri és egyéb rendeletek", "Egyéb rendelet", (x) => /rendelet/.test(x)],
  ["kormhat", "Kormányhatározatok", "Korm. határozat", (x) => /korm/.test(x) && /határozat/.test(x)],
  ["hat", "Egyéb határozatok", "Egyéb határozat", (x) => /határozat/.test(x)],
  ["egyeb", "Egyéb", "Egyéb", () => true],
];
const kindOf = (t) => {
  const tip = (t.tipus || "").toLowerCase(), az = (t.azonosito || "").toLowerCase();
  return (KINDS.find(([, , , f]) => tip && f(tip)) || KINDS.find(([, , , f]) => f(az)))[0];
};
const fold = (x) => (x || "").toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");

function tocItemHTML(it, t, i, compact) {
  const major = (t.fontossag || 1) >= 3;
  const date = t.hatalyba_datum ? `<span class="tag">Hatályos: ${esc(fmtShort(t.hatalyba_datum))}</span>` : "";
  const body = `
    <p class="desc">${esc(t.leiras)}</p>
    ${t.erinti ? `<p class="who">Kiket érint: ${esc(t.erinti)}</p>` : ""}
    ${t.hatalyba || t.hatalyba_datum ? `<p class="who">Hatályba lép: ${t.hatalyba_datum ? `<b>${esc(fmtLong(t.hatalyba_datum))}</b>` : esc(t.hatalyba)}</p>` : ""}
    ${t.indokolas ? `<div class="whybox">
      <p class="whybox-h">Miért született ez a jogszabály?</p>
      <p>${esc(t.indokolas.leiras || "")}</p>
      <a href="#/kozlony/${t.indokolas.issue_id}/t/${t.indokolas.idx}">A teljes hivatalos indoklás ›</a>
    </div>` : ""}
    ${t.jogszabaly ? `<p class="who">Ez a(z) <a href="#/kozlony/${t.jogszabaly.issue_id}/t/${t.jogszabaly.idx}">${esc(t.azonosito)}</a> hivatalos indoklása.</p>` : ""}
    <div class="item-actions">${shareBtn(`/s/t/${it.id}/${i}`, `${t.azonosito} – ${t.cim}`)}</div>`;
  const head = `<span class="para" aria-hidden="true">§</span>
    <div class="head">
      <div class="ref"><b>${esc(t.azonosito)}</b>${t.oldal ? `<span>${t.oldal}. o.</span>` : ""}</div>
      <p class="t">${esc(t.cim)}${major ? ` <span class="tag major">jelentős</span>` : ""}${compact ? date : ""}</p>
    </div>`;
  const attrs = `id="t${i}" class="${major ? "major" : ""}" data-k="${kindOf(t)}" data-major="${major ? 1 : 0}"
    data-text="${esc(fold([t.azonosito, t.cim, t.leiras, t.erinti].join(" ")))}"`;
  return compact
    ? `<li ${attrs}><details><summary>${head}<span class="chev" aria-hidden="true"></span></summary><div class="body">${body}</div></details></li>`
    : `<li ${attrs}><div class="row">${head}</div><div class="body">${body}</div></li>`;
}

function tocHTML(it, items) {
  const compact = items.length >= COMPACT_FROM;
  const idx = items.map((t, i) => ({ t, i, k: kindOf(t) }));
  const groups = KINDS.map(([k, label, short]) => ({ k, label, short, rows: idx.filter((r) => r.k === k) })).filter((g) => g.rows.length);
  const majors = idx.filter((r) => (r.t.fontossag || 1) >= 3).length;
  const grouped = compact && groups.length > 1;
  const list = (rows) => `<ol class="toc${compact ? " compact" : ""}">${rows.map((r) => tocItemHTML(it, r.t, r.i, compact)).join("")}</ol>`;
  return `<section class="section" id="toc"><h2>Tartalom <small>${items.length} tétel${grouped ? ", fajtánként" : ", a közlöny sorrendjében"}</small></h2>
    ${compact ? `<div class="toc-tools">
      <div class="search slim"><input id="tq" type="search" aria-label="Keresés ebben a számban" placeholder="Keresés ebben a számban"></div>
      <div class="chips scroll" role="group" aria-label="Szűrés">
        <button data-k="" class="on">Mind <i>${items.length}</i></button>
        ${majors && majors < items.length ? `<button data-k="major">Jelentős <i>${majors}</i></button>` : ""}
        ${grouped ? groups.map((g) => `<button data-k="${g.k}" title="${esc(g.label)}">${esc(g.short)} <i>${g.rows.length}</i></button>`).join("") : ""}
      </div></div>` : ""}
    <div class="sheet-block">
      ${grouped ? groups.map((g) => `<div class="grp" data-g="${g.k}">
          <h3 class="grp-h">${esc(g.label)} <small>${g.rows.length}</small></h3>
          ${list(g.rows)}
          ${g.rows.length > GROUP_PREVIEW + 1 ? `<button class="grp-more" type="button">Mind a(z) ${g.rows.length} megjelenítése</button>` : ""}
        </div>`).join("")
      : `<div class="grp" data-g="">${list(idx)}${compact && items.length > GROUP_PREVIEW * 2 + 1 ? `<button class="grp-more" type="button">Mind a(z) ${items.length} megjelenítése</button>` : ""}</div>`}
      <p class="toc-empty" hidden>Nincs ilyen tétel ebben a számban.</p>
    </div>
    ${compact ? `<button class="linkbtn" id="toc-open" type="button">Minden tétel kinyitása</button>` : ""}
  </section>`;
}

function bindToc() {
  const sec = $("#toc");
  if (!sec || !sec.querySelector(".toc.compact")) return;
  let kind = "";
  const apply = () => {
    const q = fold($("#tq").value.trim());
    const filtering = !!(q || kind);
    let total = 0;
    sec.querySelectorAll(".grp").forEach((g) => {
      const limit = g.dataset.g ? GROUP_PREVIEW : GROUP_PREVIEW * 2;
      let n = 0, matched = 0;
      const lis = [...g.querySelectorAll("li")];
      lis.forEach((li) => {
        const ok = (!kind || (kind === "major" ? li.dataset.major === "1" : li.dataset.k === kind)) && (!q || li.dataset.text.includes(q));
        if (ok) matched++;
        const cut = !filtering && !g.classList.contains("all") && lis.length > limit + 1 && n >= limit;
        li.hidden = !ok || cut;
        if (ok) n++;
      });
      g.hidden = matched === 0;
      const more = g.querySelector(".grp-more");
      if (more) more.hidden = filtering || g.classList.contains("all");
      total += matched;
    });
    sec.querySelector(".toc-empty").hidden = total > 0;
  };
  let t;
  $("#tq").addEventListener("input", () => { clearTimeout(t); t = setTimeout(apply, 120); });
  sec.querySelectorAll(".chips button").forEach((b) => b.addEventListener("click", () => {
    kind = b.dataset.k;
    sec.querySelectorAll(".chips button").forEach((x) => x.classList.toggle("on", x === b));
    apply();
  }));
  sec.querySelectorAll(".grp-more").forEach((b) => b.addEventListener("click", () => { b.closest(".grp").classList.add("all"); apply(); }));
  $("#toc-open").addEventListener("click", (e) => {
    const ds = [...sec.querySelectorAll("li:not([hidden]) details")];
    const open = !ds.every((d) => d.open);
    if (open) sec.querySelectorAll(".grp").forEach((g) => g.classList.add("all"));
    apply();
    sec.querySelectorAll("li:not([hidden]) details").forEach((d) => (d.open = open));
    e.target.textContent = open ? "Minden tétel becsukása" : "Minden tétel kinyitása";
  });
  apply();
  return (li) => { li.closest(".grp")?.classList.add("all"); apply(); const d = li.querySelector("details"); if (d) d.open = true; };
}

/* ---------- részletes nézet ---------- */
async function renderDetail(id, focus) {
  view.innerHTML = skeleton(2);
  let it;
  try { it = await api(`/api/issues/${id}`); }
  catch (e) { view.innerHTML = `<div class="empty"><b>Ez a szám nem található.</b><a href="#/">Vissza a közlönyökhöz</a></div>`; return; }
  const s = it.summary;
  document.title = `${it.title} – Közlöny Figyelő`;
  const items = s?.tetelek || [];
  const hits = it.promise_check?.talalatok || [];

  view.innerHTML = `<article>
    <div class="topline"><a href="#/" class="back">‹ Összes szám</a>${s ? shareBtn(`/s/k/${it.id}`, it.title) : ""}</div>
    <header class="issue-head">
      <span class="n">${esc(numberOf(it))}</span>
      <div class="meta"><b>${esc(it.type || "")}, ${esc(it.year || "")}</b>${esc(fmtLong(it.pub_date))}, ${esc(fmtWeekday(it.pub_date))}${it.pages ? `<br>${it.pages} oldal` : ""}</div>
    </header>
    ${s ? `<h1 class="lede">${esc(s.cimsor)}</h1>` : statusLine(it)}
    ${it.type === "Indokolások Tára" ? `<p class="muted small">Az Indokolások Tára a jogszabályok hivatalos indoklásait közli: a jogalkotó itt írja le, miért hozta az adott szabályt. Az indoklások a jogszabálynál is megjelennek, „Miért született ez a jogszabály?” címmel.</p>` : ""}

    ${s?.fontos?.length ? `<section class="section"><h2>Röviden</h2>
      <div class="sheet-block"><ul class="points">${s.fontos.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div></section>` : ""}

    ${hits.length ? `<section class="section"><h2>Ígéretekkel összevetve <small>${hits.length} találat</small></h2>
      ${hits.map((h, i) => hitHTML(h, { issueId: it.id, idx: i, anchor: `h${i}` })).join("")}</section>`
      : it.promise_check?.ellenorzott_igeretek ? `<p class="muted small">${it.promise_check.ellenorzott_igeretek} figyelt ígérettel összevetve: nincs ellentmondás vagy teljesítés.</p>` : ""}

    ${items.length ? tocHTML(it, items) : ""}

    ${s?.osszefoglalo ? `<section class="section"><h2>Áttekintés</h2><div class="sheet-block"><p class="prose">${esc(s.osszefoglalo)}</p></div></section>` : ""}

    <div class="actions">
      ${it.pdf_url ? `<a class="btn primary" href="${esc(it.pdf_url)}" target="_blank" rel="noopener">Eredeti PDF megnyitása</a>` : ""}
      ${it.view_url ? `<a class="btn" href="${esc(it.view_url)}" target="_blank" rel="noopener">Megnyitás a magyarkozlony.hu-n</a>` : ""}
      <button class="btn" id="reproc">Összefoglaló újrakészítése</button>
    </div>
    <p class="disclaimer">Az összefoglalót és az összevetést mesterséges intelligencia készítette, és tévedhet. Jogi kérdésekben mindig a közlöny eredeti szövege az irányadó.</p>
  </article>`;
  $("#reproc").addEventListener("click", async () => {
    try { await api(`/api/issues/${id}/reprocess`, { method: "POST" }); toast("Az összefoglaló újrakészítése elindult"); }
    catch (e) { toast(e.message); }
  });
  const reveal = bindToc();
  const target = focus && document.getElementById(focus);
  if (target) {
    if (reveal && target.matches("#toc li")) reveal(target);
    target.classList.add("focus");
    target.scrollIntoView({ block: "center" });
  } else window.scrollTo(0, 0);
}

/* ---------- naptár ---------- */
async function renderCalendar() {
  document.title = "Naptár – Közlöny Figyelő";
  const major = localStorage.getItem("calMajor") === "1";
  view.innerHTML = skeleton(2);
  let entries;
  const start = new Date(Date.now() - 7 * 864e5).toLocaleDateString("sv-SE");
  try { entries = await api(`/api/calendar?start=${start}`); }
  catch (e) { view.innerHTML = `<div class="empty"><b>Nem sikerült betölteni a naptárt.</b>${esc(e.message)}</div>`; return; }
  if (major) entries = entries.filter((e) => (e.fontossag || 1) >= 3);
  const today = todayISO();
  const groups = {};
  entries.forEach((e) => (groups[e.datum] ||= []).push(e));
  const icsHttp = `${location.origin}/naptar.ics${major ? "?fontos=3" : ""}`;
  const webcal = icsHttp.replace(/^https?:/, "webcal:");
  view.innerHTML = `
    <p class="intro">A megjelent jogszabályok hatálybalépési napjai. Iratkozz fel, és a telefonod naptárában is látni fogod őket.</p>
    <div class="cal-tools">
      <a class="btn primary" href="${esc(webcal)}">Feliratkozás naptárban</a>
      <button class="btn" id="copyics">Naptár-link másolása</button>
      <label class="check"><input type="checkbox" id="major" ${major ? "checked" : ""}> Csak a jelentősek</label>
    </div>
    ${Object.keys(groups).length ? Object.entries(groups).map(([d, list]) => `
      <section class="day ${d < today ? "past" : ""} ${d === today ? "is-today" : ""}">
        <div class="day-date"><span class="dn">${toDate(d).getDate()}</span><span class="dm">${esc(toDate(d).toLocaleDateString("hu-HU", { month: "short" }))}</span><span class="dw">${d === today ? "ma" : esc(fmtWeekday(d))}</span></div>
        <ul class="day-items">${list.map((e) => `<li class="${(e.fontossag || 1) >= 3 ? "major" : ""}">
          <a href="#/kozlony/${e.issue.id}/t/${e.idx}"><b>${esc(e.azonosito)}</b><span>${esc(e.cim || "")}</span></a>
          ${e.erinti ? `<small>Kiket érint: ${esc(e.erinti)}</small>` : ""}
        </li>`).join("")}</ul>
      </section>`).join("")
      : `<div class="empty"><b>Nincs közelgő hatálybalépés.</b>Ha új szám jelenik meg, a benne lévő hatálybalépési dátumok ide kerülnek.</div>`}`;
  $("#major").addEventListener("change", (e) => { localStorage.setItem("calMajor", e.target.checked ? "1" : "0"); renderCalendar(); });
  $("#copyics").addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(icsHttp); toast("Naptár-link a vágólapra másolva"); }
    catch { prompt("Másold ki a naptár-linket:", icsHttp); }
  });
}

/* ---------- Ígéretek ---------- */
const STATUS_ORDER = ["teljesült", "részben teljesült", "vegyes", "ellentmondás", "határidő lejárt", "nincs még intézkedés"];
const STATUS_CLASS = { "teljesült": "s-ok", "részben teljesült": "s-part", "vegyes": "s-mix", "ellentmondás": "s-contra", "határidő lejárt": "s-late", "nincs még intézkedés": "s-none" };
const statusChip = (p) => `<span class="schip ${STATUS_CLASS[p.statusz] || ""}">${esc(p.statusz)}${p.kezi ? " (kézi)" : ""}</span>`;

function statusBar(plist) {
  const n = plist.length || 1;
  const counts = STATUS_ORDER.map((s) => [s, plist.filter((p) => p.statusz === s).length]).filter(([, c]) => c);
  return `<div class="sbar" role="img" aria-label="${esc(counts.map(([s, c]) => `${s}: ${c}`).join(", "))}">
      ${counts.map(([s, c]) => `<i class="${STATUS_CLASS[s]}" style="flex:${c}"></i>`).join("")}</div>
    <ul class="slegend">${counts.map(([s, c]) => `<li><i class="${STATUS_CLASS[s]}"></i>${esc(s)} <b>${c}</b></li>`).join("")}</ul>`;
}

async function renderPromises() {
  document.title = "Ígéretek – Közlöny Figyelő";
  view.innerHTML = skeleton(2);
  let hits, plist, sugg;
  try {
    [hits, plist, sugg] = await Promise.all([api("/api/promise-hits"), api("/api/promises"), api("/api/promises?allapot=javasolt")]);
  } catch (e) { view.innerHTML = `<div class="empty"><b>Nem sikerült betölteni.</b>${esc(e.message)}</div>`; return; }
  updateSuggCount(sugg.length);
  const tab = localStorage.getItem("ptab") || "list";
  const contra = hits.filter((h) => h.viszony.includes("ellentmond"));
  const active = plist.filter((p) => p.aktiv);

  let body = "";
  if (tab === "list") {
    const sorted = [...active].sort((a, b) => STATUS_ORDER.indexOf(a.statusz) - STATUS_ORDER.indexOf(b.statusz));
    const inactive = plist.filter((p) => !p.aktiv);
    body = `${statusBar(active)}
      <div class="sheet-block"><ul class="plist">${sorted.map(promiseRow).join("") || `<li class="empty">Nincs figyelt ígéret.</li>`}</ul></div>
      ${inactive.length ? `<details class="inactive"><summary>Kikapcsolt ígéretek (${inactive.length})</summary><div class="sheet-block"><ul class="plist">${inactive.map(promiseRow).join("")}</ul></div></details>` : ""}
      ${addFormHTML()}`;
  } else if (tab === "hits") {
    body = hits.length ? hits.map((h) => hitHTML(h, { withIssue: true, idx: h.idx })).join("")
      : `<div class="empty"><b>Még nincs találat.</b>Új szám megjelenésekor automatikusan összevetjük a figyelt ígéretekkel.</div>`;
  } else {
    body = `<p class="intro">A kormány közleményeiből automatikusan kigyűjtött vállalások. Mindegyik szó szerinti, a forrással betű szerint ellenőrzött idézet. Elfogadás után a rendszer figyeli őket.</p>
      ${sugg.length ? sugg.map((p) => `<article class="sugg" data-id="${p.id}">
        <p class="said">${esc(p.idezet || p.szoveg)}</p>
        <p class="attr">${esc(p.ki || "")}${p.datum ? `, ${esc(p.datum)}` : ""}${p.forras_url ? ` – <a href="${esc(p.forras_url)}" target="_blank" rel="noopener">forrás</a>` : ""} ${verbatimBadge(p)}</p>
        <p class="sum"><span class="catag">${esc(p.kategoria || "egyéb")}</span>${esc(p.szoveg)}${p.hatarido ? ` <b>Határidő: ${esc(fmtLong(p.hatarido))}</b>` : ""}</p>
        <div class="btnrow"><button class="btn primary" data-act="accept">Figyelés indítása</button><button class="btn" data-act="reject">Elvetés</button></div>
      </article>`).join("") : `<div class="empty"><b>Nincs új javaslat.</b>Óránként átnézzük a kormány.hu friss közleményeit.</div>`}
      <div class="btnrow"><button class="btn" id="stcheck">Közlemények ellenőrzése most</button></div>`;
  }

  view.innerHTML = `
    <div class="seg" role="tablist">
      <button data-t="list" class="${tab === "list" ? "on" : ""}">Ígéretek ${active.length}</button>
      <button data-t="hits" class="${tab === "hits" ? "on" : ""}">Találatok ${hits.length}${contra.length ? ` <em class="redpill" title="ellentmondás">${contra.length}</em>` : ""}</button>
      <button data-t="sugg" class="${tab === "sugg" ? "on" : ""}">Javaslatok${sugg.length ? ` <em>${sugg.length}</em>` : ""}</button>
    </div>
    ${body}
    ${tab === "list" ? `<div class="btnrow" style="margin-top:14px"><button class="btn" id="recheck">Korábbi számok újraellenőrzése</button></div>` : ""}`;

  view.querySelectorAll(".seg button").forEach((b) => b.addEventListener("click", () => { localStorage.setItem("ptab", b.dataset.t); renderPromises(); }));
  $("#recheck")?.addEventListener("click", async () => {
    try { await api("/api/promise-recheck", { method: "POST" }); toast("Újraellenőrzés elindult, néhány perc múlva frissül"); } catch (err) { toast(err.message); }
  });
  $("#stcheck")?.addEventListener("click", async () => {
    try { await api("/api/statements/check", { method: "POST" }); toast("Közlemények ellenőrzése elindult"); } catch (err) { toast(err.message); }
  });
  view.querySelectorAll(".sugg button").forEach((b) => b.addEventListener("click", async () => {
    const id = b.closest(".sugg").dataset.id;
    const accept = b.dataset.act === "accept";
    try {
      await api(`/api/promises/${id}`, { method: "PUT", body: JSON.stringify(accept ? { allapot: "elfogadott", aktiv: 1 } : { allapot: "elvetett", aktiv: 0 }) });
      toast(accept ? "Ígéret felvéve a figyeltek közé" : "Javaslat elvetve"); renderPromises();
    } catch (err) { toast(err.message); }
  }));
  bindAddForm();
}

function promiseRow(p) {
  return `<li class="prom ${p.aktiv ? "" : "off"}">
    <a href="#/igeret/${p.id}" class="prom-link">
      ${saidHTML(p)}
      <p class="attr">${p.kategoria ? `<span class="catag">${esc(p.kategoria)}</span>` : ""}${esc(p.ki || "")}${p.datum ? `, ${esc(p.datum)}` : ""}</p>
    </a>
    <div class="prom-side">${statusChip(p)}${p.esemenyek.length ? `<span class="evn">${p.esemenyek.length} jogszabály</span>` : ""}</div>
  </li>`;
}

function addFormHTML() {
  return `<details class="addp"><summary>Ígéret vagy nyilatkozat hozzáadása</summary>
    <form id="pform" class="sheet-block">
      <label>Szó szerinti idézet<textarea name="idezet" rows="2" placeholder="Pontosan úgy, ahogy elhangzott"></textarea></label>
      <label>Forrás linkje<input name="forras_url" type="url" placeholder="https://" required></label>
      <p class="formhint">A forrásból ellenőrizzük, hogy az idézet betű szerint szerepel-e. Ha üresen hagyod, a forrásból keressük ki.</p>
      <label>Röviden, miről szól?<input name="szoveg" placeholder="Nem emelik az áfát." required></label>
      <div class="grid2">
        <label>Ki mondta?<input name="ki" placeholder="Magyar Péter"></label>
        <label>Mikor?<input name="datum" type="date"></label>
        <label>Téma<input name="kategoria" placeholder="adózás"></label>
        <label>Határidő<input name="hatarido" type="date"></label>
      </div>
      <div><button class="btn primary">Ígéret hozzáadása</button></div>
    </form></details>`;
}

function bindAddForm() {
  $("#pform")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const data = Object.fromEntries(new FormData(e.target).entries());
    Object.keys(data).forEach((k) => !data[k] && delete data[k]);
    try { await api("/api/promises", { method: "POST", body: JSON.stringify(data) }); toast("Ígéret hozzáadva, az idézet ellenőrzése folyamatban"); renderPromises(); }
    catch (err) { toast(err.message); }
  });
}

async function renderPromise(id) {
  view.innerHTML = skeleton(2);
  let p;
  try { p = await api(`/api/promises/${id}`); }
  catch { view.innerHTML = `<div class="empty"><b>Ez az ígéret nem található.</b><a href="#/igeretek">Vissza az ígéretekhez</a></div>`; return; }
  document.title = `Ígéret – Közlöny Figyelő`;
  view.innerHTML = `<article>
    <a href="#/igeretek" class="back">‹ Ígéretek</a>
    <div class="pdetail">
      ${saidHTML(p).replace('class="said', 'class="said big')}
      <p class="attr">${esc(p.ki || "")}${p.datum ? `, ${esc(p.datum)}` : ""}${p.forras_url ? ` – <a href="${esc(p.forras_url)}" target="_blank" rel="noopener">forrás</a>` : ""} ${verbatimBadge(p)}</p>
      ${!p.idezet_ellenorizve ? `<p class="formhint">${esc(p.idezet_hiba || "Ehhez az ígérethez még nincs ellenőrzött, szó szerinti idézet.")} <button class="textbtn" id="vq">Idézet keresése a forrásban</button></p>` : ""}
      ${p.idezet && p.idezet_ellenorizve && p.szoveg !== p.idezet ? `<p class="sum">Röviden: ${esc(p.szoveg)}</p>` : ""}
    </div>
    <div class="pstatus ${STATUS_CLASS[p.statusz]}">
      <div><b>${esc(p.statusz)}</b>${p.kezi ? " (kézzel beállítva)" : ""}<p>${esc(p.kezi_megjegyzes || p.statusz_leiras)}</p></div>
      ${p.hatarido ? `<div class="due"><span>Határidő</span><b>${esc(fmtLong(p.hatarido))}</b></div>` : ""}
    </div>

    <section class="section"><h2>Idővonal <small>${p.esemenyek.length} kapcsolódó jogszabály</small></h2>
      <ol class="timeline">
        <li class="tl-start"><span class="tl-date">${esc(p.datum || "")}</span><div><b>Elhangzott</b><p>${esc(p.ki || "")}</p></div></li>
        ${p.esemenyek.map((e) => `<li class="${relClass(e.viszony)}"><span class="tl-date">${esc(fmtShort(e.datum))}</span>
          <div><b>${esc(stampText(e.viszony))}</b> <span class="muted">(${esc(e.bizonyossag)} bizonyosság)</span>
            <p><a href="#/kozlony/${e.issue.id}">${esc(e.tetel?.azonosito || e.issue.title)}</a> – ${esc(e.tetel?.cim || "")}</p>
            <p class="muted">${esc(e.indoklas || "")}</p></div></li>`).join("")}
        ${p.hatarido ? `<li class="tl-due ${p.hatarido < todayISO() ? "late" : ""}"><span class="tl-date">${esc(fmtShort(p.hatarido))}</span><div><b>Vállalt határidő</b></div></li>` : ""}
      </ol>
    </section>

    <section class="section"><h2>Beállítások</h2>
      <form id="pedit" class="sheet-block peditform">
        <label>Állapot kézi felülbírálása
          <select name="kezi_allapot"><option value="">Automatikus (a közlönyök alapján)</option>
            ${STATUS_ORDER.map((s) => `<option ${p.kezi_allapot === s ? "selected" : ""}>${esc(s)}</option>`).join("")}</select></label>
        <label>Indoklás a kézi állapothoz<input name="kezi_megjegyzes" value="${esc(p.kezi_megjegyzes || "")}" placeholder="Pl. a teljesítés nem rendeletben, hanem törvényben történt"></label>
        <label>Határidő<input name="hatarido" type="date" value="${esc(p.hatarido || "")}"></label>
        <div class="btnrow"><button class="btn primary">Mentés</button>
          <button type="button" class="btn" id="ptoggle">${p.aktiv ? "Figyelés kikapcsolása" : "Figyelés bekapcsolása"}</button>
          <button type="button" class="btn danger" id="pdel">Törlés</button></div>
      </form>
    </section>
  </article>`;
  $("#vq")?.addEventListener("click", async () => {
    toast("Idézet keresése a forrásban…");
    try { const r = await api(`/api/promises/${id}/verify-quote`, { method: "POST" }); toast(r.ok ? "Szó szerinti idézet megtalálva és ellenőrizve" : r.hiba); renderPromise(id); }
    catch (e) { toast(e.message); }
  });
  $("#pedit").addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target).entries());
    if (!d.hatarido) d.hatarido = null;
    try { await api(`/api/promises/${id}`, { method: "PUT", body: JSON.stringify(d) }); toast("Mentve"); renderPromise(id); }
    catch (err) { toast(err.message); }
  });
  $("#ptoggle").addEventListener("click", async () => {
    try { await api(`/api/promises/${id}`, { method: "PUT", body: JSON.stringify({ aktiv: p.aktiv ? 0 : 1 }) }); renderPromise(id); }
    catch (err) { toast(err.message); }
  });
  $("#pdel").addEventListener("click", async () => {
    if (!confirm("Törlöd ezt az ígéretet?")) return;
    try { await api(`/api/promises/${id}`, { method: "DELETE" }); toast("Ígéret törölve"); location.hash = "#/igeretek"; }
    catch (err) { toast(err.message); }
  });
}

function updateSuggCount(n) {
  const el = $("#sugg-count");
  el.hidden = !n;
  el.textContent = n || "";
}

/* ---------- útvonalak ---------- */
function route() {
  const h = location.hash;
  const m = h.match(/^#\/kozlony\/(\d+)(?:\/([th])\/(\d+))?/);
  const pm = h.match(/^#\/igeret\/(\d+)/);
  const tab = m ? null : pm || h.startsWith("#/igeretek") ? "promises" : h.startsWith("#/naptar") ? "calendar" : "list";
  document.querySelectorAll(".tabs a").forEach((a) => {
    const on = a.dataset.tab === tab;
    a.classList.toggle("on", on);
    on ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
  });
  if (m) renderDetail(m[1], m[2] ? `${m[2]}${m[3]}` : null);
  else if (pm) renderPromise(pm[1]);
  else if (tab === "promises") renderPromises();
  else if (tab === "calendar") renderCalendar();
  else { document.title = "Közlöny Figyelő"; renderList(); }
}
window.addEventListener("hashchange", route);
api("/api/promises?allapot=javasolt").then((s) => updateSuggCount(s.length)).catch(() => {});

/* ---------- push értesítések ---------- */
const b64ToU8 = (b64) => {
  const pad = "=".repeat((4 - (b64.length % 4)) % 4);
  const raw = atob((b64 + pad).replace(/-/g, "+").replace(/_/g, "/"));
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
};
const pushSupported = () => "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
const isIOS = () => /iphone|ipad|ipod/i.test(navigator.userAgent);
const isStandalone = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone;

async function currentSub() {
  if (!pushSupported()) return null;
  const reg = await navigator.serviceWorker.ready;
  return reg.pushManager.getSubscription();
}

async function refreshPushState() {
  const el = $("#push-state");
  $("#ios-hint").hidden = !(isIOS() && !isStandalone());
  if (!pushSupported()) { el.textContent = "Ez a böngésző nem tud push értesítést fogadni. Használd az ntfy appot."; return; }
  if (Notification.permission === "denied") { el.textContent = "Az értesítések le vannak tiltva. A böngésző webhely-beállításaiban engedélyezheted őket."; return; }
  const sub = await currentSub();
  el.textContent = sub ? "Ezen az eszközön minden új számról értesítést kapsz." : "Ezen az eszközön még nem kapsz értesítést.";
  $("#bell .dot").hidden = !sub;
}

async function enablePush() {
  try {
    if (Notification.permission !== "granted" && (await Notification.requestPermission()) !== "granted") {
      toast("Az értesítések nincsenek engedélyezve"); return;
    }
    const reg = await navigator.serviceWorker.ready;
    const { publicKey } = await api("/api/push/key");
    const sub = (await reg.pushManager.getSubscription()) ||
      (await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64ToU8(publicKey) }));
    await api("/api/push/subscribe", { method: "POST", body: JSON.stringify(sub) });
    toast("Értesítések bekapcsolva");
  } catch (e) { toast("Nem sikerült bekapcsolni: " + e.message); }
  refreshPushState();
}

async function disablePush() {
  const sub = await currentSub();
  if (sub) {
    await api("/api/push/unsubscribe", { method: "POST", body: JSON.stringify(sub) }).catch(() => {});
    await sub.unsubscribe();
  }
  toast("Értesítések kikapcsolva");
  refreshPushState();
}

async function openSettings() {
  $("#settings").showModal();
  refreshPushState();
  try {
    const st = await api("/api/status");
    const next = st.next_check ? new Date(st.next_check).toLocaleTimeString("hu-HU", { hour: "2-digit", minute: "2-digit" }) : "–";
    $("#status-text").innerHTML =
      `Figyelt kiadvány: ${esc(st.watch_types.join(", "))}. ${st.poll_minutes} percenként ellenőrzünk, legközelebb ${next}-kor.` +
      (st.ai_configured ? "" : `<br><b style="color:var(--red)">Nincs megadva a Claude API-kulcs, ezért még nem készül összefoglaló.</b>`);
    $("#apikey-box").hidden = st.ai_configured;
    if (st.ntfy_topic) {
      $("#ntfy-box").hidden = false;
      $("#ntfy-topic").textContent = `${st.ntfy_server}/${st.ntfy_topic}`;
    }
  } catch { /* nem kritikus */ }
}

$("#bell").addEventListener("click", openSettings);
$("#apikey-save").addEventListener("click", async () => {
  const key = $("#apikey").value.trim();
  if (!key) { toast("Illeszd be a kulcsot"); return; }
  try {
    await api("/api/settings/api-key", { method: "POST", body: JSON.stringify({ key }) });
    $("#apikey").value = "";
    toast("Kulcs elmentve – az első összefoglalók néhány percen belül elkészülnek");
    openSettings();
  } catch (e) { toast(e.message); }
});
// ha még nincs kulcs, induláskor rögtön a beállítás-ablak nyílik
api("/api/status").then((st) => { if (!st.ai_configured) openSettings(); }).catch(() => {});
$("#push-on").addEventListener("click", enablePush);
$("#push-off").addEventListener("click", disablePush);
$("#push-test").addEventListener("click", async () => {
  try {
    const r = await api("/api/push/test", { method: "POST" });
    toast(`Próbaértesítés elküldve ${r.webpush_sent} eszközre${r.ntfy ? " és az ntfy-ra" : ""}`);
  } catch (e) { toast(e.message); }
});
$("#check-now").addEventListener("click", async () => {
  try { await api("/api/check", { method: "POST" }); toast("Ellenőrzés elindult"); setTimeout(route, 4000); }
  catch (e) { toast(e.message); }
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").then(refreshPushState).catch(console.error);
}
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && (location.hash === "" || location.hash === "#/")) renderList();
});
route();
