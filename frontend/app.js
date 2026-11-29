const $ = s => document.querySelector(s);
let ME = null, PAGE = "dashboard";
const NAV_ADMIN = [["dashboard","Dashboard"],["crm","CRM"],["cv","CV Generator"],["agent","AI Agent"],["searches","Job Searches"],["jobs","Job Listings"],["providers","API Integrations"],["settings","Settings"]];
const NAV_CAND = [["dashboard","Dashboard"],["crm","My Profile"],["cv","CV Generator"],["agent","AI Agent"],["searches","Job Searches"],["jobs","Job Listings"]];

async function api(path, opts={}) {
  const r = await fetch(path, {headers: {"Content-Type":"application/json", ...(opts.headers||{})}, credentials:"include", ...opts});
  const text = await r.text();
  let data; try { data = JSON.parse(text); } catch { data = {error: text}; }
  if (!r.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data;
}
function toast(msg){ const t=$("#toast"); t.textContent=msg; t.style.display="block"; clearTimeout(t._h); t._h=setTimeout(()=>t.style.display="none",4000); }
function esc(s){ return String(s??"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;"); }
function badge(s){ return `<span class="badge ${esc(s)}">${esc(s)}</span>`; }

async function boot(){
  try { const d = await api("/api/auth/me"); ME = d.user; showApp(); }
  catch { $("#login-view").classList.remove("hidden"); $("#app-view").classList.add("hidden"); }
}
function showApp(){
  $("#login-view").classList.add("hidden"); $("#app-view").classList.remove("hidden");
  $("#user-info").textContent = `${ME.full_name} — ${ME.role}`;
  renderNav(); render();
}
function renderNav(){
  const items = ME.role==="admin" ? NAV_ADMIN : NAV_CAND;
  $("#nav").innerHTML = items.map(([k,l])=>`<button data-page="${k}" class="${PAGE===k?"active":""}">${l}</button>`).join("");
  document.querySelectorAll("#nav button").forEach(b=>b.onclick=()=>{PAGE=b.dataset.page; renderNav(); render();});
}
async function render(){
  const m = $("#main"); m.innerHTML = `<p class="muted">Loading…</p>`;
  try {
    if (PAGE==="dashboard") await vDashboard(m);
    else if (PAGE==="crm") await vCRM(m);
    else if (PAGE==="cv") await vCV(m);
    else if (PAGE==="agent") await vAgent(m);
    else if (PAGE==="searches") await vSearches(m);
    else if (PAGE==="jobs") await vJobs(m);
    else if (PAGE==="providers") await vProviders(m);
    else if (PAGE==="settings") await vSettings(m);
  } catch(e){ m.innerHTML = `<p class="error">${esc(e.message)}</p>`; }
}

/* ------------------------------ Dashboard ------------------------------ */
async function vDashboard(m){
  if (ME.role !== "admin") return vCandidateHome(m);
  const d = await api("/api/dashboard");
  const s = d.stats;
  const cards = [["Total Candidates",s.candidates],["Generated CVs",s.cvs],["Job Searches",s.searches],["Retrieved Jobs",s.jobs],
    ["Verified Jobs",s.verified],["Uncertain Jobs",s.uncertain],["Expired Jobs",s.expired],["Active API Providers",s.active_providers],["Providers with Errors",s.error_providers]];
  m.innerHTML = `<h2>Dashboard</h2>
  <p class="muted">All figures are calculated from stored data by the backend — nothing is estimated.</p>
  <div class="grid">${cards.map(([l,v])=>`<div class="stat"><b>${v}</b><span class="muted">${l}</span></div>`).join("")}</div>
  <div class="card"><h3>Workflow</h3><ol>
    <li>Register a candidate in the CRM (they receive a permanent ID such as <code>USR-000001</code>).</li>
    <li>Generate a CV from the CRM record.</li>
    <li>Configure and enable providers under <b>API Integrations</b>.</li>
    <li>Tell the AI Agent: “Find jobs for USR-000001”.</li>
    <li>Review each listing and apply manually using the direct application link.</li></ol>
    <p class="small muted">The agent never submits applications.</p></div>`;
}
async function vCandidateHome(m){
  const d = await api(`/api/candidates/${encodeURIComponent(ME.candidate_id||"")}`);
  const c = d.candidate;
  m.innerHTML = `<h2>Welcome, ${esc(c.full_name)}</h2>
  <div class="card"><p><b>Your candidate ID:</b> <code>${esc(c.readable_id)}</code> — use this when requesting job searches.</p>
  <p class="muted">${esc(c.professional_title||"")}</p></div>
  <div class="grid">
    <div class="stat"><b>${d.education.length}</b><span class="muted">Education records</span></div>
    <div class="stat"><b>${d.work.length}</b><span class="muted">Work experiences</span></div>
    <div class="stat"><b>${d.skills.length}</b><span class="muted">Skills</span></div>
    <div class="stat"><b>${d.cvs.length}</b><span class="muted">CV versions</span></div>
  </div>
  ${d.cvs.length?`<div class="card"><h3>Your CVs</h3>${d.cvs.map(cv=>`<p>Version ${cv.version} (${esc(cv.template)}) — <a href="/api/cv/download/${esc(cv.id)}">Download PDF</a></p>`).join("")}</div>`:'<div class="card empty">No CV generated yet. Open CV Generator.</div>'}`;
}

/* --------------------------------- CRM -------------------------------- */
let CRM_Q = "";
async function vCRM(m){
  const d = await api(`/api/candidates?q=${encodeURIComponent(CRM_Q)}`);
  const rows = d.candidates.map(c=>`<tr><td><code>${esc(c.readable_id)}</code></td><td>${esc(c.full_name)}</td><td>${esc(c.email||"—")}</td>
    <td>${esc([c.city,c.country].filter(Boolean).join(", ")||"—")}</td><td>${esc((c.updated_at||"").slice(0,10))}</td>
    <td><button data-edit="${esc(c.readable_id)}">Open</button></td></tr>`).join("");
  m.innerHTML = `<h2>${ME.role==="admin"?"Candidate CRM":"My Profile"}</h2>
  <div class="row" style="margin-bottom:12px">
    ${ME.role==="admin"?`<input id="crm-q" placeholder="Search by name, email or USR-…" value="${esc(CRM_Q)}" style="max-width:320px">
    <button id="crm-search">Search</button><button id="crm-new" class="primary">+ New Candidate</button>`
    :`<button id="crm-own" class="primary">Edit my profile</button>`}
  </div>
  ${ME.role==="admin"?`<div class="card" style="padding:0;overflow:auto"><table><tr><th>Candidate ID</th><th>Name</th><th>Email</th><th>Location</th><th>Updated</th><th></th></tr>
    ${rows||'<tr><td colspan="6" class="muted">No candidates yet.</td></tr>'}</table></div>`:""}
  <div id="crm-detail"></div>`;
  if (ME.role==="admin"){
    $("#crm-search").onclick=()=>{CRM_Q=$("#crm-q").value.trim(); vCRM(m);};
    $("#crm-q").onkeydown=e=>{if(e.key==="Enter")$("#crm-search").click();};
    $("#crm-new").onclick=()=>candidateForm(m,null);
    document.querySelectorAll("[data-edit]").forEach(b=>b.onclick=()=>candidateForm(m,b.dataset.edit));
  } else {
    $("#crm-own").onclick=()=>candidateForm(m,ME.candidate_id);
  }
}

const SECTIONS = [
  ["education","Education",["degree","institution","field","start_date","grad_date","expected_grad","grade","achievements"]],
  ["work","Work Experience",["job_title","company","employment_type","start_date","end_date","currently_working","responsibilities","achievements","technologies"]],
  ["additional_experience","Internships / Freelance / Volunteer / Leadership / Research",["kind","title","organization","start_date","end_date","description"]],
  ["skills","Skills",["category","name"]],
  ["projects","Projects",["name","description","role","technologies","outcomes","url"]],
  ["certifications","Certifications",["name","issuer","issue_date","credential_id","credential_url"]],
  ["languages","Languages",["name","proficiency"]],
  ["additional_info","Additional Information (awards, scholarships, publications, memberships, references)",["kind","title","description"]],
];
const PREF_FIELDS = ["job_titles","industries","locations","work_arrangement","employment_type","experience_level","expected_salary","availability_date","notice_period","work_authorization"];

function fieldInput(field, value, onchange){
  if (field === "currently_working"){
    return `<label class="chk"><input type="checkbox" data-f="${field}" ${value?"checked":""}> currently working</label>`;
  }
  const long = ["responsibilities","achievements","description","outcomes"].includes(field);
  if (long) return `<textarea data-f="${field}" rows="2">${esc(value||"")}</textarea>`;
  return `<input data-f="${field}" value="${esc(value||"")}">`;
}
function sectionBlock(key, title, fields, items){
  const rows = (items||[]).map((it,i)=>`<tr data-row="${i}">${fields.map(f=>`<td>${fieldInput(f, it[f], null)}</td>`).join("")}
    <td><button type="button" class="danger" data-remove="${key}:${i}">✕</button></td></tr>`).join("");
  return `<div class="card section" data-section="${key}">
    <div class="row spread"><h3>${esc(title)}</h3><button type="button" data-add="${key}">+ Add entry</button></div>
    <div style="overflow:auto"><table class="entry-table">
      <thead><tr>${fields.map(f=>`<th>${esc(f.replace(/_/g," "))}</th>`).join("")}<th></th></tr></thead>
      <tbody>${rows||`<tr><td colspan="${fields.length+1}" class="muted">No entries.</td></tr>`}</tbody>
    </table></div></div>`;
}

async function candidateForm(m, readableId){
  let detail = null;
  if (readableId) detail = await api(`/api/candidates/${encodeURIComponent(readableId)}`);
  const c = detail?.candidate || {};
  const P = detail?.preferences || {};
  const canEdit = ME.role === "admin" || (detail && ME.candidate_id === c.id);
  const dis = canEdit ? "" : "disabled";

  const secHTML = SECTIONS.map(([k,t,f])=>sectionBlock(k,t,f,(detail?.[k])||[])).join("");
  const prefHTML = `<div class="card section" data-section="preferences"><h3>Employment Preferences</h3>
    <p class="small muted">Stored separately and never printed on the CV automatically.</p>
    <div class="form-grid">${PREF_FIELDS.map(f=>`<label>${esc(f.replace(/_/g," "))}<input data-pf="${f}" value="${esc(P[f]||"")}"></label>`).join("")}</div></div>`;

  m.innerHTML = `<h2>${readableId?`Edit ${esc(c.readable_id)}`:"New Candidate"}</h2>
  <p class="muted small">Candidate ID is permanent and never changes. Leaving a field blank keeps existing data.</p>
  <form id="cand-form">
  <div class="card"><h3>Personal Details</h3><div class="form-grid">
    <label>Full Name *<input name="full_name" required value="${esc(c.full_name||"")}" ${dis}></label>
    <label>Professional Title<input name="professional_title" value="${esc(c.professional_title||"")}" ${dis}></label>
    <label>Email<input name="email" type="email" value="${esc(c.email||"")}" ${dis}></label>
    <label>Phone<input name="phone" value="${esc(c.phone||"")}" ${dis}></label>
    <label>City<input name="city" value="${esc(c.city||"")}" ${dis}></label>
    <label>Country<input name="country" value="${esc(c.country||"")}" ${dis}></label>
    <label>LinkedIn<input name="linkedin" value="${esc(c.linkedin||"")}" ${dis}></label>
    <label>GitHub<input name="github" value="${esc(c.github||"")}" ${dis}></label>
    <label>Portfolio / Website<input name="portfolio" value="${esc(c.portfolio||"")}" ${dis}></label>
    <label>Date of Birth (optional)<input name="dob" value="${esc(c.dob||"")}" ${dis}></label>
    <label>Nationality (optional)<input name="nationality" value="${esc(c.nationality||"")}" ${dis}></label>
    <label>Years of Experience<input name="years_experience" value="${esc(c.years_experience||"")}" ${dis}></label>
    <label>Main Expertise<input name="main_expertise" value="${esc(c.main_expertise||"")}" ${dis}></label>
  </div>
  <h3>Professional Summary</h3>
  <label>Professional Introduction<textarea name="summary" id="f-summary" rows="3" ${dis}>${esc(c.summary||"")}</textarea></label>
  <button type="button" class="small-btn" id="ai-summary">✨ Improve with AI (editable)</button>
  <label>Career Objective<textarea name="career_objective" rows="2" ${dis}>${esc(c.career_objective||"")}</textarea></label>
  <label>Professional Strengths<textarea name="strengths" rows="2" ${dis}>${esc(c.strengths||"")}</textarea></label>
  </div>
  ${secHTML}
  ${prefHTML}
  <div class="row sticky-actions">
    <button class="primary" type="submit" ${dis}>Save candidate</button>
    ${readableId && ME.role==="admin"?`<button type="button" id="cand-del" class="danger">Delete candidate</button>`:""}
    <button type="button" id="cand-back">Back to list</button>
  </div>
  <p class="error" id="cand-err"></p></form>`;

  // Re-render a single section in place (add/remove rows without losing other edits)
  const dirty = new Set();
  const collect = () => {
    const out = {};
    document.querySelectorAll(".section").forEach(sec=>{
      const key = sec.dataset.section;
      if (!dirty.has(key)) return;              // untouched sections are never sent → data preserved
      if (key === "preferences"){
        const p = {};
        sec.querySelectorAll("[data-pf]").forEach(i=>{ p[i.dataset.pf] = i.value; });
        out.preferences = p;
        return;
      }
      const rows = [];
      sec.querySelectorAll("tbody tr[data-row]").forEach(tr=>{
        if (tr.querySelector(".muted")) return;
        const item = {};
        tr.querySelectorAll("[data-f]").forEach(inp=>{
          item[inp.dataset.f] = inp.type === "checkbox" ? (inp.checked ? 1 : 0) : inp.value;
        });
        rows.push(item);
      });
      out[key] = rows;
    });
    return out;
  };
  const rerender = (key) => {
    const def = SECTIONS.find(s=>s[0]===key);
    if (!def) return;
    const current = collect()[key] || [];
    const old = document.querySelector(`.section[data-section="${key}"]`);
    const tmp = document.createElement("div");
    tmp.innerHTML = sectionBlock(def[0], def[1], def[2], current);
    old.replaceWith(tmp.firstElementChild);
    dirty.add(key);
    wire();
  };
  function wire(){
    document.querySelectorAll("[data-add]").forEach(b=>b.onclick=()=>{
      const key = b.dataset.add;
      const def = SECTIONS.find(s=>s[0]===key);
      const cur = collect()[key] || [];
      cur.push({});
      const old = document.querySelector(`.section[data-section="${key}"]`);
      const tmp = document.createElement("div");
      tmp.innerHTML = sectionBlock(def[0], def[1], def[2], cur);
      old.replaceWith(tmp.firstElementChild);
      dirty.add(key); wire();
    });
    document.querySelectorAll("[data-remove]").forEach(b=>b.onclick=()=>{
      const [key, idx] = b.dataset.remove.split(":");
      const cur = collect()[key] || [];
      cur.splice(Number(idx),1);
      const def = SECTIONS.find(s=>s[0]===key);
      const old = document.querySelector(`.section[data-section="${key}"]`);
      const tmp = document.createElement("div");
      tmp.innerHTML = sectionBlock(def[0], def[1], def[2], cur);
      old.replaceWith(tmp.firstElementChild);
      dirty.add(key); wire();
    });
    document.querySelectorAll(".section").forEach(sec=>{
      sec.addEventListener("input", ()=>dirty.add(sec.dataset.section));
      sec.addEventListener("change", ()=>dirty.add(sec.dataset.section));
    });
  }
  wire();

  $("#ai-summary").onclick = async () => {
    const ta = $("#f-summary");
    if (!ta.value.trim()) return toast("Add a summary first — AI only rewrites your own text.");
    try {
      const r = await api("/api/cv/ai-improve", {method:"POST", body:JSON.stringify({text: ta.value, kind:"summary"})});
      ta.value = r.text; toast(`Improved (${r.mode}) — edit freely before saving.`);
    } catch(e){ toast(e.message); }
  };
  $("#cand-back").onclick = () => vCRM(m);
  if (readableId && ME.role==="admin") $("#cand-del").onclick = async () => {
    if (!confirm(`Delete ${readableId}? This permanently removes the candidate, their CVs and search history.`)) return;
    try { await api(`/api/candidates/${encodeURIComponent(readableId)}`, {method:"DELETE"}); toast("Candidate deleted"); vCRM(m); }
    catch(e){ toast(e.message); }
  };
  $("#cand-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    const base = {};
    ["full_name","professional_title","email","phone","city","country","linkedin","github","portfolio",
     "dob","nationality","years_experience","main_expertise","summary","career_objective","strengths"]
      .forEach(k=>{ const v = (f.get(k)||"").toString().trim(); if (v) base[k] = v; });
    if (!base.full_name) { $("#cand-err").textContent = "Full name is required."; return; }
    const body = Object.assign({}, base, collect());
    const btn = e.target.querySelector("button[type=submit]");
    btn.disabled = true; btn.textContent = "Saving…";
    try {
      if (readableId) await api(`/api/candidates/${encodeURIComponent(readableId)}`, {method:"PUT", body:JSON.stringify(body)});
      else await api("/api/candidates", {method:"POST", body:JSON.stringify(body)});
      toast("Candidate saved"); vCRM(m);
    } catch(err){
      $("#cand-err").textContent = err.message; btn.disabled = false; btn.textContent = "Save candidate";
    }
  };
}

/* --------------------------------- CV --------------------------------- */
async function vCV(m){
  let candidates = [];
  try { candidates = (await api("/api/candidates")).candidates; } catch(e) { /* candidate role */ }
  let options;
  if (ME.role === "admin"){
    options = candidates.map(c=>`<option value="${esc(c.readable_id)}">${esc(c.readable_id)} — ${esc(c.full_name)}</option>`).join("");
  } else {
    const d = await api(`/api/candidates/${encodeURIComponent(ME.candidate_id)}`);
    options = `<option value="${esc(d.candidate.readable_id)}">${esc(d.candidate.readable_id)} — ${esc(d.candidate.full_name)}</option>`;
  }
  const ALL = ["summary","education","additional_experience","work","skills","projects","certifications","languages","additional"];
  m.innerHTML = `<h2>CV Generator</h2>
  <div class="card">
    <div class="row">
      <label>Candidate<select id="cv-cand" style="min-width:250px">${options}</select></label>
      <label>Layout<select id="cv-template"><option value="classic">Classic — ATS friendly</option><option value="modern">Modern</option></select></label>
      <button id="cv-gen" class="primary">Generate CV (PDF + preview)</button>
    </div>
    <h3>Include &amp; order sections</h3>
    <p class="small muted">Sections are rendered in this order. Uncheck anything you do not want.</p>
    <div id="cv-sections" class="section-picker">${ALL.map((s,i)=>`
      <label class="chk"><input type="checkbox" value="${s}" ${i<4?"checked":""}> ${esc(s.replace(/_/g," "))}</label>`).join("")}</div>
    <div class="row">
      <button id="cv-fresh">Apply fresh-graduate order</button>
      <button id="cv-all">Select all</button>
      <button id="cv-none">Clear</button>
    </div>
    <p id="cv-msg" class="muted"></p>
  </div>
  <div id="cv-versions"></div>
  <div id="cv-preview"></div>`;

  const orderNow = () => [...document.querySelectorAll("#cv-sections input:checked")].map(i=>i.value);
  $("#cv-all").onclick=()=>document.querySelectorAll("#cv-sections input").forEach(i=>i.checked=true);
  $("#cv-none").onclick=()=>document.querySelectorAll("#cv-sections input").forEach(i=>i.checked=false);
  $("#cv-fresh").onclick=()=>{
    const fresh = ["summary","education","projects","skills","certifications","additional_experience","languages","additional"];
    document.querySelectorAll("#cv-sections input").forEach(i=>i.checked = fresh.includes(i.value));
    toast("Fresh-graduate order applied: education, projects and skills first.");
  };
  $("#cv-gen").onclick=async()=>{
    const sections = orderNow();
    if (!sections.length) return toast("Select at least one section.");
    $("#cv-msg").textContent = "Generating…";
    try{
      const r = await api("/api/cv/generate",{method:"POST",body:JSON.stringify({
        candidate_readable_id: $("#cv-cand").value, template: $("#cv-template").value, sections})});
      $("#cv-msg").textContent = `Saved as version ${r.version}.`;
      $("#cv-preview").innerHTML = `<div class="card"><div class="row spread"><h3>Preview — version ${r.version}</h3>
        <a class="btn" href="/api/cv/download/${esc(r.id)}">Download PDF</a></div>
        <div class="cv-paper">${r.html.replace(/^[\s\S]*?<body>/,"").replace(/<\/body>[\s\S]*$/,"")}</div></div>`;
      toast(`CV version ${r.version} generated`);
      loadVersions();
    }catch(e){ $("#cv-msg").textContent = e.message; }
  };
  async function loadVersions(){
    try{
      const d = await api(`/api/candidates/${encodeURIComponent($("#cv-cand").value)}`);
      $("#cv-versions").innerHTML = d.cvs.length ? `<div class="card"><h3>Saved versions (${d.cvs.length})</h3><table>
        <tr><th>Version</th><th>Layout</th><th>Sections</th><th>Created</th><th></th></tr>
        ${d.cvs.map(cv=>`<tr><td>v${cv.version}</td><td>${esc(cv.template)}</td><td class="small">${esc((JSON.parse(cv.sections||"[]")||[]).join(", ")||"all")}</td>
        <td>${esc((cv.created_at||"").slice(0,16).replace("T"," "))}</td><td><a href="/api/cv/download/${esc(cv.id)}">PDF</a></td></tr>`).join("")}
      </table></div>` : `<div class="card empty">No CV versions yet for this candidate.</div>`;
    }catch(e){ $("#cv-versions").innerHTML = ""; }
  }
  $("#cv-cand").onchange = loadVersions;
  loadVersions();
}

/* ------------------------------- Agent -------------------------------- */
async function vAgent(m){
  const prefill = ME.role === "candidate" ? (ME.candidate_id||"") : "";
  let readable = prefill;
  if (ME.role === "candidate"){
    try { readable = (await api(`/api/candidates/${encodeURIComponent(ME.candidate_id)}`)).candidate.readable_id; } catch(e){}
  }
  m.innerHTML = `<h2>AI Job-Search Agent</h2>
  <div class="card">
    <p>Give the agent a candidate ID (for example <code>USR-000001</code>). It retrieves the CRM profile,
    derives search queries from the candidate's real titles, skills and preferences, queries all
    <b>enabled</b> providers, normalizes and de-duplicates results, verifies each listing and stores the search.</p>
    <div class="row">
      <input id="ag-id" placeholder="USR-000001" value="${esc(readable||"")}" style="max-width:200px" ${ME.role==="candidate"?"readonly":""}>
      <button id="ag-run" class="primary">Find jobs</button>
      <label class="chk"><input type="checkbox" id="ag-force"> Force refresh (ignore cache)</label>
      <label class="chk"><input type="checkbox" id="ag-verified"> Verified only</label>
    </div>
    <p class="small muted">The agent never submits applications. You apply manually through the direct links.</p>
    <div id="ag-providers" class="small"></div>
    <p id="ag-msg" class="muted"></p>
    <div id="ag-analysis"></div>
  </div>
  <div id="ag-results"></div>`;

  // Surface provider readiness *before* the user runs a search — an empty result
  // with no enabled providers is the most common cause of "no results".
  async function refreshProviderBanner(){
    try{
      const d = await api("/api/providers");
      const enabled = d.providers.filter(p => p.enabled);
      const ok = enabled.filter(p => p.status === "connected");
      const el = $("#ag-providers");
      if(!enabled.length){
        el.innerHTML = `<span class="warn">⚠ No providers are enabled, so a search can only return zero jobs.
          Go to <b>API Integrations</b> and configure + enable at least one provider.</span>`;
        return;
      }
      const list = enabled.map(p => `${esc(p.display_name)} (${esc(p.status)})`).join(", ");
      el.innerHTML = `<span class="${ok.length?"muted":"warn"}">
        ${enabled.length} provider(s) enabled${ok.length?"":` — none have a successful connection yet`}: ${list}</span>`;
    }catch(e){ /* admin-only endpoint: candidates simply don't see it */ }
  }
  refreshProviderBanner();
  $("#ag-run").onclick=async()=>{
    const cid = $("#ag-id").value.trim();
    if(!cid){ $("#ag-msg").textContent = "Enter a candidate ID."; return; }
    const btn = $("#ag-run"); btn.disabled = true; btn.textContent = "Searching…";
    $("#ag-msg").textContent = "Contacting enabled providers — this can take up to a minute.";
    $("#ag-results").innerHTML = ""; $("#ag-analysis").innerHTML = "";
    try{
      const r = await api("/api/agent/search",{method:"POST",body:JSON.stringify({candidate_id:cid, force:$("#ag-force").checked, verified_only:$("#ag-verified").checked})});
      const a = r.analysis || {};
      $("#ag-analysis").innerHTML = `<div class="analysis"><b>Queries derived from CRM:</b> ${esc((a.queries||[]).join(" · "))}
        <br><b>Location:</b> ${esc(a.location||"not specified")} ${a.country?`(${esc(a.country)})`:""}
        <br><b>Skills considered:</b> ${esc((a.skills||[]).join(", ")||"none recorded")}
        ${(a.missing||[]).length?`<br><span class="warn">Missing in CRM (not guessed): ${esc(a.missing.join(", "))}</span>`:""}</div>`;
      const errs = r.provider_errors || {};
      const q = (r.queries_used||[]).join(" · ");
      const hidden = r.filtered ? ` <b>${r.filtered.hidden} non-verified hidden by the “verified only” filter.</b>` : "";
      $("#ag-msg").innerHTML = r.cached
        ? `Cached results reused — ${esc(r.note||"")}${hidden}`
        : `Searched ${(r.providers_used||[]).length} enabled provider(s) with ${(r.queries_used||[]).length} CRM-derived quer${(r.queries_used||[]).length===1?"y":"ies"}${q?`: ${esc(q)}`:""}.
           Retrieved <b>${r.counts.retrieved} unique</b> listings — ${r.counts.verified} verified, ${r.counts.uncertain} uncertain, ${r.counts.expired} expired.${hidden}`
          + (Object.keys(errs).length ? `<br><span class="warn">Provider errors (other providers continued): ${esc(Object.entries(errs).map(([k,v])=>k+": "+v).join(" | "))}</span>` : "");
      $("#ag-results").innerHTML = jobCards(r.jobs||[], true);
      if((r.jobs||[]).length === 0 && !r.cached){
        const errs = r.provider_errors || {};
        const used = r.providers_used || [];
        let why;
        if(used.length === 0){
          why = "No providers were enabled, so nothing could be searched. Enable one in <b>API Integrations</b>.";
        } else if(Object.keys(errs).length === used.length){
          why = "Every enabled provider failed. Details are listed above and on each provider card in <b>API Integrations</b>.";
        } else {
          why = "The providers responded but returned no matching vacancies for this candidate's titles and skills. "
              + "Try widening the preferred job titles in the CRM.";
        }
        $("#ag-results").innerHTML = `<div class="card"><h3>No results — why?</h3><p>${why}</p>
          ${Object.keys(errs).length?`<p class="small muted">Provider errors: ${esc(Object.entries(errs).map(([k,v])=>k+": "+v).join(" | "))}</p>`:""}</div>`;
      }
    }catch(e){
      $("#ag-msg").innerHTML = `<span class="error">${esc(e.message)}</span>`;
    } finally { btn.disabled=false; btn.textContent="Find jobs"; }
  };
}

/* ------------------------------- Jobs --------------------------------- */
function jobCards(jobs, hideEmpty){
  if(!jobs.length) return `<div class="card empty">${hideEmpty?"No jobs were returned. Check that at least one provider is enabled and configured in API Integrations.":"No jobs stored yet. Run a job search from the AI Agent."}</div>`;
  return jobs.map(j=>{
    const reqs = j.qualifications || j.skills || "";
    return `<div class="card job-card">
      <div class="row spread"><div><b>${esc(j.title||"Untitled")}</b> ${badge(j.verification_status)}</div>
        <span class="small muted"><code>${esc(j.readable_id||"")}</code></span></div>
      <p class="muted">${esc(j.company||"Company not provided")} · ${esc(j.location||"Location not provided")}
        ${j.employment_type?" · "+esc(j.employment_type):""}${j.work_arrangement?" · "+esc(j.work_arrangement):""}
        ${j.salary?" · "+esc(j.salary):""}</p>
      <p>${esc((j.description||"No description provided.").slice(0,420))}${(j.description||"").length>420?"…":""}</p>
      ${reqs?`<p class="small"><b>Requirements:</b> ${esc(String(reqs).slice(0,300))}</p>`:""}
      <p class="small muted">Source: ${esc((JSON.parse(j.sources_json||"[]")||[]).join(", ") || j.source_provider || "unknown")}
        ${j.posting_date?" · Posted: "+esc(String(j.posting_date).slice(0,10)):""}
        ${j.last_verified?" · Verified: "+esc(String(j.last_verified).slice(0,16).replace("T"," ")):""}</p>
      ${j.verification_evidence?`<p class="small muted">Verification evidence: ${esc(j.verification_evidence)}</p>`:""}
      <div class="row">
        ${j.listing_url?`<a class="btn" href="${esc(j.listing_url)}" target="_blank" rel="noopener noreferrer">Original listing</a>`:`<span class="small muted">No listing URL</span>`}
        ${j.application_url?`<a class="btn primary" href="${esc(j.application_url)}" target="_blank" rel="noopener noreferrer">Apply manually →</a>`:`<span class="small muted">No application link available</span>`}
      </div></div>`;
  }).join("");
}
let JOBS_VERIFIED_ONLY = false;
async function vJobs(m){
  const d = await api(`/api/jobs?unique=1${JOBS_VERIFIED_ONLY ? "&verified_only=1" : ""}`);
  const all = await api("/api/jobs?unique=1");
  const counts = all.jobs.reduce((a,j)=>{a[j.verification_status]=(a[j.verification_status]||0)+1;return a;},{});
  m.innerHTML = `<h2>Job Listings</h2>
  <p class="muted small">Each vacancy appears once, even when several providers reported it.</p>
  <div class="row" style="margin-bottom:12px">
    <span class="badge">Unique: ${all.jobs.length}</span>
    <span class="badge VERIFIED">VERIFIED: ${counts.VERIFIED||0}</span>
    <span class="badge UNCERTAIN">UNCERTAIN: ${counts.UNCERTAIN||0}</span>
    <span class="badge EXPIRED">EXPIRED: ${counts.EXPIRED||0}</span>
    <label class="chk"><input type="checkbox" id="jobs-verified" ${JOBS_VERIFIED_ONLY?"checked":""}> Verified only</label>
  </div>
  <div id="jobs-list">${jobCards(d.jobs)}</div>`;
  $("#jobs-verified").onchange = (e) => { JOBS_VERIFIED_ONLY = e.target.checked; vJobs(m); };
}

/* ----------------------------- Searches ------------------------------- */
async function vSearches(m){
  const d = await api("/api/searches");
  const rows = d.searches.map(s=>`<tr><td><code>${esc((s.id||"").slice(0,8))}</code></td><td>${esc(s.readable_id||"")}</td>
    <td>${esc((s.search_date||"").slice(0,16).replace("T"," "))}</td>
    <td class="small">${esc((JSON.parse(s.providers_json||"[]")||[]).join(", "))}</td>
    <td>${s.retrieved} / ${s.verified} / ${s.uncertain} / ${s.expired}</td>
    <td>${badge(s.status)}${s.cached?` <span class="badge">cached</span>`:""}</td>
    <td><button data-s="${esc(s.id)}">View results</button></td></tr>`).join("");
  m.innerHTML = `<h2>Job Searches</h2>
  <p class="muted small">Retrieved / Verified / Uncertain / Expired per search. Identical criteria are served from cache for ${""}the configured window.</p>
  <div class="card" style="padding:0;overflow:auto"><table>
    <tr><th>Search</th><th>Candidate</th><th>Date</th><th>Providers</th><th>Counts</th><th>Status</th><th></th></tr>
    ${rows||'<tr><td colspan="7" class="muted">No searches recorded yet.</td></tr>'}</table></div>
  <div id="s-detail"></div>`;
  document.querySelectorAll("[data-s]").forEach(b=>b.onclick=async()=>{
    try{
      const r = await api(`/api/searches/${b.dataset.s}`);
      let crit = {};
      try { crit = JSON.parse(r.search.criteria_json||"{}"); } catch(e){}
      $("#s-detail").innerHTML = `<h3>Results — ${esc(r.search.search_date||"")}</h3>
        <p class="small muted">Criteria: ${esc(JSON.stringify(crit))}</p>${jobCards(r.jobs,true)}`;
    }catch(e){ toast(e.message); }
  });
}

/* ---------------------------- Providers ------------------------------- */
const PROV_FIELDS = {adzuna:["app_id","app_key"], jooble:["api_key"], jsearch:["api_key"], careerjet:["api_key"],
                     skillzdunya:["api_key"], remotive:[], greenhouse:[], lever:[]};
async function vProviders(m){
  const d = await api("/api/providers");
  const rows = d.providers.map(p=>{
    const statusBadge = p.status==="connected" ? badge("connected") : p.status==="error" ? badge("error") : badge("disconnected");
    const state = p.enabled ? `<span class="badge connected">enabled</span>` : `<span class="badge">disabled</span>`;
    const masked = Object.entries(p.credentials_masked||{}).map(([k,v])=>`${esc(k)}: <code>${esc(v)}</code>`).join(" · ") || `<span class="muted">none stored</span>`;
    let usage = "—";
    try { const u = JSON.parse(p.usage_json||"{}"); usage = Object.keys(u).length ? JSON.stringify(u) : "—"; } catch(e){}
    return `<div class="card provider-card">
      <div class="row spread">
        <div><b>${esc(p.display_name)}</b> ${statusBadge} ${state}</div>
        <span class="small muted">${esc(p.auth_type)}</span>
      </div>
      <table class="kv small">
        <tr><td>Last successful request</td><td>${esc(p.last_success_at||"—")}</td></tr>
        <tr><td>Last error</td><td>${p.last_error?`<span class="error">${esc(p.last_error)}</span>`:"—"}</td></tr>
        <tr><td>Stored credentials</td><td>${masked}</td></tr>
        <tr><td>Usage / limits</td><td>${esc(usage)}</td></tr>
      </table>
      <div class="row">
        <button data-test="${esc(p.provider)}">Test connection</button>
        <button data-toggle="${esc(p.provider)}" data-en="${p.enabled}">${p.enabled?"Disable":"Enable"}</button>
        <button data-cfg="${esc(p.provider)}">Configure</button>
        <button data-rm="${esc(p.provider)}" class="danger">Remove credentials</button>
      </div>
      <div id="cfg-${esc(p.provider)}"></div>
    </div>`;
  }).join("");
  m.innerHTML = `<h2>API Integrations</h2>
  <p class="muted">Administrator only. Credentials are encrypted at rest, masked in this view and never returned in full.
  Disabled providers are excluded from searches; a failing provider never stops the others.</p>
  ${rows}`;
  document.querySelectorAll("[data-test]").forEach(b=>b.onclick=async()=>{
    b.disabled=true; b.textContent="Testing…";
    try{ const r=await api(`/api/providers/${b.dataset.test}/test`,{method:"POST"});
      toast(r.ok ? "Connection successful — provider marked connected." : "Test failed: "+r.error);
    }catch(e){ toast(e.message); }
    vProviders(m);
  });
  document.querySelectorAll("[data-toggle]").forEach(b=>b.onclick=async()=>{
    try{ await api(`/api/providers/${b.dataset.toggle}`,{method:"PUT",body:JSON.stringify({enabled: b.dataset.en!=="1"})});
      toast("Provider updated"); }catch(e){ toast(e.message); }
    vProviders(m);
  });
  document.querySelectorAll("[data-rm]").forEach(b=>b.onclick=async()=>{
    if(!confirm("Remove the stored credentials for this provider? It will also be disabled.")) return;
    try{ await api(`/api/providers/${b.dataset.rm}`,{method:"DELETE"}); toast("Credentials removed"); }catch(e){ toast(e.message); }
    vProviders(m);
  });
  document.querySelectorAll("[data-cfg]").forEach(b=>b.onclick=()=>{
    const prov = b.dataset.cfg;
    const fields = PROV_FIELDS[prov] || [];
    const extra = prov==="skillzdunya" ? `<label>Base URL<input id="cfg-${prov}-base" placeholder="https://…/api/jobs"></label>` :
                  prov==="greenhouse" ? `<label>Boards (comma separated)<input id="cfg-${prov}-boards" placeholder="airbnb, stripe"></label>` :
                  prov==="lever" ? `<label>Companies (comma separated)<input id="cfg-${prov}-companies" placeholder="netflix, spotify"></label>` :
                  prov==="adzuna" ? `<label>Country code<input id="cfg-${prov}-country" placeholder="gb"></label>` : "";
    $("#cfg-"+prov).innerHTML = `<div class="cfg-box">
      <p class="small muted">Leave a field empty to keep the existing value. Values are write-only.</p>
      <div class="form-grid">
      ${fields.map(f=>`<label>${esc(f.replace(/_/g," "))}<input type="password" autocomplete="new-password" id="cred-${prov}-${f}"></label>`).join("")}
      ${extra}</div>
      <div class="row" style="margin-top:8px"><button class="primary" data-save="${esc(prov)}">Save</button></div></div>`;
    document.querySelector(`[data-save="${prov}"]`).onclick=async()=>{
      const creds={}; fields.forEach(f=>{const v=document.getElementById(`cred-${prov}-${f}`)?.value.trim(); if(v) creds[f]=v;});
      const config={};
      [["base","base_url"],["boards","boards"],["companies","companies"],["country","country"]].forEach(([id,key])=>{
        const el=document.getElementById(`cfg-${prov}-${id}`); if(el && el.value.trim()) config[key]=el.value.trim();
      });
      try{ await api(`/api/providers/${prov}`,{method:"PUT",body:JSON.stringify({credentials:creds, config})});
        toast("Saved. Run Test connection to confirm."); vProviders(m);
      }catch(e){ toast(e.message); }
    };
  });
}

/* ----------------------------- Settings ------------------------------- */
async function vSettings(m){
  const d = await api("/api/users");
  const rows = d.users.map(u=>`<tr><td>${esc(u.email)}</td><td>${esc(u.full_name)}</td><td>${badge(u.role)}</td><td><code>${esc(u.candidate_id||"—")}</code></td>
    <td>${esc((u.created_at||"").slice(0,10))}</td></tr>`).join("");
  m.innerHTML = `<h2>Settings</h2>
  <div class="card"><h3>Create user account</h3>
    <p class="small muted">Candidate accounts can only see their own profile, CV, searches and results.</p>
    <div class="form-grid">
      <label>Email<input id="nu-email" type="email" autocomplete="off"></label>
      <label>Password<input id="nu-pw" type="password" autocomplete="new-password"></label>
      <label>Full name<input id="nu-name"></label>
      <label>Role<select id="nu-role"><option value="candidate">candidate</option><option value="admin">admin</option></select></label>
      <label>Candidate ID (required for candidate role)<input id="nu-cand" placeholder="USR-000001"></label>
    </div>
    <div class="row" style="margin-top:10px"><button id="nu-save" class="primary">Create user</button></div>
    <p id="nu-msg"></p></div>
  <div class="card" style="padding:0;overflow:auto"><table>
    <tr><th>Email</th><th>Name</th><th>Role</th><th>Candidate</th><th>Created</th></tr>${rows}</table></div>
  <div class="card"><h3>Environment configuration</h3>
    <p class="small muted">Set these in <code>.env</code> (see <code>.env.example</code>); they are never editable from the UI:</p>
    <ul class="small muted"><li><code>SECRET_KEY</code> / <code>ENCRYPTION_KEY</code> — encrypts stored provider credentials</li>
    <li><code>DATABASE_URL</code> — SQLite path</li><li><code>ADMIN_EMAIL</code> / <code>ADMIN_PASSWORD</code> — bootstrap admin</li>
    <li><code>OPENAI_API_KEY</code>, <code>AI_BASE_URL</code>, <code>AI_MODEL</code> — optional AI rewrites</li>
    <li><code>SEARCH_CACHE_HOURS</code> — search cache window</li></ul>
    <p class="small muted">Provider credentials are managed in API Integrations, not here.</p></div>`;
  $("#nu-save").onclick=async()=>{
    try{ await api("/api/users",{method:"POST",body:JSON.stringify({
      email:$("#nu-email").value.trim(), password:$("#nu-pw").value, full_name:$("#nu-name").value.trim(),
      role:$("#nu-role").value, candidate_id:$("#nu-cand").value.trim()||null})});
      toast("User created"); vSettings(m);
    }catch(e){ $("#nu-msg").innerHTML = `<span class="error">${esc(e.message)}</span>`; }
  };
}

/* ------------------------------- Login -------------------------------- */
$("#login-btn").onclick=async()=>{
  $("#login-error").textContent = "";
  const btn = $("#login-btn"); btn.disabled = true; btn.textContent = "Signing in…";
  try{
    const r = await api("/api/auth/login",{method:"POST",body:JSON.stringify({email:$("#login-email").value.trim(),password:$("#login-password").value})});
    ME = r.user; showApp();
  }catch(e){ $("#login-error").textContent = e.message; }
  finally { btn.disabled=false; btn.textContent="Log in"; }
};
$("#login-password").addEventListener("keydown",e=>{if(e.key==="Enter")$("#login-btn").click();});
$("#logout-btn").onclick=async()=>{ try{ await api("/api/auth/logout",{method:"POST"}); }catch(e){} location.reload(); };
boot();
