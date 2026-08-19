/* ===================================================
   PearlCare — Frontend JavaScript
   API-driven, no framework
=================================================== */

"use strict";

// ─────────────────────────────────────────
// API Client
// ─────────────────────────────────────────
const API = {
  base: "",
  async req(method, path, body = null) {
    const accessToken = localStorage.getItem("pearlcare_access_token");
    const opts = {
      method,
      headers: { "Content-Type": "application/json", ...(accessToken ? { Authorization: `Bearer ${accessToken}` } : {}) },
    };
    if (body) opts.body = JSON.stringify(body);
    try {
      let r = await fetch(this.base + path, opts);
      if (r.status === 401 && !path.startsWith("/api/auth/")) {
        const refreshToken = localStorage.getItem("pearlcare_refresh_token");
        if (refreshToken) {
          const refresh = await fetch(this.base + "/api/auth/refresh", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ refresh_token: refreshToken }) });
          if (refresh.ok) {
            const tokens = await refresh.json();
            localStorage.setItem("pearlcare_access_token", tokens.access_token);
            localStorage.setItem("pearlcare_refresh_token", tokens.refresh_token);
            opts.headers.Authorization = `Bearer ${tokens.access_token}`;
            r = await fetch(this.base + path, opts);
          }
        }
      }
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `HTTP ${r.status}`);
      }
      return r.json();
    } catch (e) {
      toast(e.message, "error");
      throw e;
    }
  },
  get:    (p)    => API.req("GET",    p),
  post:   (p, b) => API.req("POST",   p, b),
  put:    (p, b) => API.req("PUT",    p, b),
  delete: (p)    => API.req("DELETE", p),
  auth: {
    login: (d) => API.post("/api/auth/login", d),
    forgot: (d) => API.post("/api/auth/forgot-password", d),
  },

  patients:     {
    list: (q="",blood="",status="") => API.get(`/api/patients?search=${encodeURIComponent(q)}&blood=${blood}&status=${status}`),
    get:  (id)  => API.get(`/api/patients/${id}`),
    add:  (d)   => API.post("/api/patients", d),
    update: (id,d) => API.put(`/api/patients/${id}`, d),
    del:  (id)  => API.delete(`/api/patients/${id}`),
  },
  appointments: {
    list:   (params="") => API.get(`/api/appointments?${params}`),
    add:    (d)   => API.post("/api/appointments", d),
    status: (id,s)=> API.put(`/api/appointments/${id}/status`, {status:s}),
    del:    (id)  => API.delete(`/api/appointments/${id}`),
    slots:  (d)   => API.get(`/api/appointments/slots/${d}`),
  },
  treatments: {
    list: (pid="") => API.get(`/api/treatments?patientId=${pid}`),
    add:  (d)      => API.post("/api/treatments", d),
    del:  (id)     => API.delete(`/api/treatments/${id}`),
  },
  stats:  () => API.get("/api/stats"),
  cache:  {
    info:   () => API.get("/api/cache/info"),
    flush:  () => API.post("/api/cache/flush"),
    warmup: () => API.post("/api/cache/warmup"),
  },
};

// ─────────────────────────────────────────
// State
// ─────────────────────────────────────────
let STATE = {
  patients: [],
  appointments: [],
  currentPage: "dashboard",
  editPatientId: null,
  selectedTime: null,
};

// ─────────────────────────────────────────
// Toast
// ─────────────────────────────────────────
function toast(msg, type = "info") {
  const icons = { success:"✅", error:"❌", info:"ℹ️", warn:"⚠️" };
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.innerHTML = `<span>${icons[type]||"ℹ️"}</span><span>${msg}</span>`;
  document.getElementById("toasts").appendChild(el);
  setTimeout(() => el.remove(), 3200);
}

// ─────────────────────────────────────────
// Helpers
// ─────────────────────────────────────────
const COLORS = ["#3ecfca","#f5c842","#c084fc","#4ade80","#f87171","#60a5fa","#f97316","#a78bfa"];
function avatarColor(s) {
  let n = 0; for (const c of s) n += c.charCodeAt(0);
  return COLORS[n % COLORS.length];
}
function initials(name) { return name.split(" ").map(w=>w[0]).join("").slice(0,2).toUpperCase(); }
function fmtDate(d) {
  if (!d) return "—";
  return new Date(d).toLocaleDateString("en-IN", { day:"2-digit", month:"short", year:"numeric" });
}
function todayStr() { return new Date().toISOString().split("T")[0]; }
function getAge(dob) {
  const d = new Date(dob), n = new Date();
  let a = n.getFullYear() - d.getFullYear();
  if (n < new Date(n.getFullYear(), d.getMonth(), d.getDate())) a--;
  return a;
}
function avatarEl(name, cls="avatar-sm") {
  const c = avatarColor(name);
  return `<div class="avatar ${cls}" style="background:${c};color:#000">${initials(name)}</div>`;
}
function statusBadge(s) {
  const m = { Scheduled:"bg-teal", Completed:"bg-green", Cancelled:"bg-red" };
  return `<span class="badge ${m[s]||'bg-gray'}">${s}</span>`;
}
function typeBadge(t) {
  const m = { Surgery:"bg-red", Checkup:"bg-teal", Cleaning:"bg-blue", Whitening:"bg-yellow", "X-Ray":"bg-purple" };
  return `<span class="badge ${m[t]||'bg-gray'}">${t}</span>`;
}
function bloodBadge(b) { return `<span class="badge bg-red" style="font-size:10px">${b}</span>`; }

function showLoading(containerId) {
  document.getElementById(containerId).innerHTML = `<div class="page-loader"><div class="loader"></div> Loading…</div>`;
}

// ─────────────────────────────────────────
// Navigation
// ─────────────────────────────────────────
async function navigate(page) {
  document.querySelectorAll(".page").forEach(p => p.classList.remove("active"));
  document.querySelectorAll(".nav-item").forEach(n => n.classList.remove("active"));
  document.getElementById(`page-${page}`).classList.add("active");
  const navEl = document.querySelector(`.nav-item[data-page="${page}"]`);
  if (navEl) navEl.classList.add("active");
  STATE.currentPage = page;

  const titles = {
    dashboard: ["Dashboard", "Good day — here's today's overview"],
    patients:  ["Patient Registry", "Manage all patient records"],
    appointments: ["Appointments", "Book & track patient visits"],
    history:   ["Patient History", "Full medical timeline per patient"],
    treatments:["Treatment Records", "Log and review all procedures"],
    database:  ["DB & Cache Monitor", "NoSQL collections + Redis cache"],
  };
  const [t, s] = titles[page] || [page, ""];
  document.getElementById("topbar-title").textContent = t;
  document.getElementById("topbar-sub").textContent = s;

  if (page === "dashboard")    await loadDashboard();
  if (page === "patients")     await loadPatients();
  if (page === "appointments") await loadAppointments();
  if (page === "history")      await loadHistory();
  if (page === "treatments")   await loadTreatments();
  if (page === "database")     await loadDatabase();
}

// ─────────────────────────────────────────
// Dashboard
// ─────────────────────────────────────────
async function loadDashboard() {
  const [stats, todayAppts, allPatients] = await Promise.all([
    API.stats(),
    API.appointments.list(`date=${todayStr()}`),
    API.patients.list(),
  ]);

  STATE.patients = allPatients.data;

  document.getElementById("stat-patients").textContent = stats.totalPatients;
  document.getElementById("stat-appts").textContent = stats.totalAppointments;
  document.getElementById("stat-today").textContent = stats.todayCount;
  document.getElementById("stat-completed").textContent = stats.completed;
  document.getElementById("nav-badge-patients").textContent = stats.totalPatients;
  document.getElementById("nav-badge-appts").textContent = stats.scheduled;

  // Today
  const tc = document.getElementById("today-list");
  if (!todayAppts.data.length) {
    tc.innerHTML = `<div class="empty"><div class="empty-icon">📅</div><p>No appointments today</p></div>`;
  } else {
    tc.innerHTML = todayAppts.data.map(a => {
      const p = STATE.patients.find(pt => pt.patientId === a.patientId);
      const name = p ? `${p.firstName} ${p.lastName}` : (a.patientName || a.patientId);
      return `<div class="today-card">
        <div class="today-time">${a.time}</div>
        ${avatarEl(name,"avatar-sm")}
        <div class="today-info flex-center gap10" style="flex:1">
          <div>
            <div class="name">${name}</div>
            <div class="sub">${a.type} · ${a.doctor}</div>
          </div>
          <div style="margin-left:auto">${statusBadge(a.status)}</div>
        </div>
      </div>`;
    }).join("");
  }

  // Recent activity
  const ra = document.getElementById("recent-activity");
  const recent = [...todayAppts.data].slice(0,6);
  if (!recent.length) {
    ra.innerHTML = `<p class="c-text3 fs13">No recent activity</p>`;
  } else {
    ra.innerHTML = recent.map(a => {
      const p = STATE.patients.find(pt => pt.patientId === a.patientId);
      const name = p ? `${p.firstName} ${p.lastName}` : (a.patientName || a.patientId);
      const dotColor = a.status === "Completed" ? "var(--green)" : a.status === "Cancelled" ? "var(--red)" : "var(--accent)";
      return `<div class="flex-center gap10">
        <div style="width:8px;height:8px;border-radius:50%;background:${dotColor};flex-shrink:0"></div>
        <div>
          <div class="fs13 fw6">${a.type} — ${name}</div>
          <div style="font-size:11px;color:var(--text3)">${fmtDate(a.date)} · ${a.doctor}</div>
        </div>
      </div>`;
    }).join("");
  }
}

// ─────────────────────────────────────────
// Patients
// ─────────────────────────────────────────
async function loadPatients() {
  showLoading("patients-tbody-wrap");
  const blood  = document.getElementById("filter-blood")?.value  || "";
  const status = document.getElementById("filter-status")?.value || "";
  const search = document.getElementById("patient-search")?.value|| "";
  const res = await API.patients.list(search, blood, status);
  STATE.patients = res.data;
  renderPatientsTable(res.data);
}

function renderPatientsTable(rows) {
  const wrap = document.getElementById("patients-tbody-wrap");
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty"><div class="empty-icon">👥</div><p>No patients found</p></div>`;
    return;
  }
  wrap.innerHTML = `<div class="table-scroller"><table>
    <thead><tr>
      <th>Patient</th><th>ID</th><th>Age</th><th>Blood</th><th>Phone</th><th>Last Updated</th><th>Status</th><th>Actions</th>
    </tr></thead>
    <tbody>
    ${rows.map(p => {
      const name = `${p.firstName} ${p.lastName}`;
      return `<tr>
        <td><div class="flex-center gap10">
          ${avatarEl(name,"avatar-sm")}
          <div><div class="td-name">${name}</div><div class="td-sub">${p.email||"—"}</div></div>
        </div></td>
        <td><span class="badge bg-teal">${p.patientId}</span></td>
        <td class="c-text2">${getAge(p.dob)} yrs</td>
        <td>${bloodBadge(p.bloodType)}</td>
        <td class="fs13 c-text2">${p.phone}</td>
        <td class="fs12 c-text3">${fmtDate(p.updatedAt)}</td>
        <td><span class="badge ${p.status==='Active'?'bg-green':'bg-gray'}">${p.status}</span></td>
        <td><div class="flex gap6">
          <button class="btn btn-secondary btn-icon btn-sm" title="View" onclick="viewPatient('${p._id}')">👁</button>
          <button class="btn btn-secondary btn-icon btn-sm" title="Edit" onclick="editPatient('${p._id}')">✏️</button>
          <button class="btn btn-danger btn-icon btn-sm"    title="Delete" onclick="delPatient('${p._id}')">🗑</button>
        </div></td>
      </tr>`;
    }).join("")}
    </tbody></table></div>`;
}

// ─────────────────────────────────────────
// Patient Modal (Add / Edit)
// ─────────────────────────────────────────
function openPatientModal(patient = null) {
  STATE.editPatientId = patient ? patient._id : null;
  document.getElementById("modal-patient-title").textContent = patient ? "Edit Patient" : "Add New Patient";
  const fields = ["fname","lname","dob","gender","phone","email","blood","address","allergies","em-name","em-phone","status"];
  const map = { fname:"firstName",lname:"lastName",dob:"dob",gender:"gender",phone:"phone",email:"email",blood:"bloodType",address:"address",allergies:"allergies","em-name":"emergencyName","em-phone":"emergencyPhone",status:"status" };
  fields.forEach(f => {
    const el = document.getElementById(`p-${f}`);
    if (el) el.value = patient ? (patient[map[f]] || "") : (f === "gender" ? "Male" : f === "blood" ? "A+" : f === "status" ? "Active" : "");
  });
  openModal("modal-patient");
}

async function savePatient() {
  const get = id => document.getElementById(id)?.value.trim() || "";
  const d = {
    firstName: get("p-fname"), lastName: get("p-lname"),
    dob: get("p-dob"), gender: get("p-gender"),
    phone: get("p-phone"), email: get("p-email"),
    bloodType: get("p-blood"), address: get("p-address"),
    allergies: get("p-allergies"), emergencyName: get("p-em-name"),
    emergencyPhone: get("p-em-phone"), status: get("p-status"),
  };
  if (!d.firstName || !d.lastName || !d.phone || !d.dob) {
    toast("Please fill all required fields", "error"); return;
  }
  const btn = document.getElementById("btn-save-patient");
  btn.disabled = true;
  btn.innerHTML = `<div class="loader"></div> Saving…`;
  try {
    if (STATE.editPatientId) {
      await API.patients.update(STATE.editPatientId, d);
      toast("Patient updated successfully", "success");
    } else {
      await API.patients.add(d);
      toast("Patient registered successfully", "success");
    }
    closeModal("modal-patient");
    await loadPatients();
  } finally {
    btn.disabled = false;
    btn.innerHTML = "💾 Save Patient";
  }
}

async function editPatient(id) {
  const p = await API.patients.get(id);
  openPatientModal(p);
}

async function delPatient(id) {
  if (!confirm("Delete this patient and all their records?")) return;
  await API.patients.del(id);
  toast("Patient removed", "info");
  await loadPatients();
}

// ─────────────────────────────────────────
// View Patient
// ─────────────────────────────────────────
async function viewPatient(id) {
  const p = await API.patients.get(id);
  const name = `${p.firstName} ${p.lastName}`;

  document.getElementById("view-patient-title").textContent = name;
  document.getElementById("btn-book-from-view").onclick = () => {
    closeModal("modal-view");
    openApptModal(p.patientId);
  };

  const [appts, treats] = await Promise.all([
    API.appointments.list(`patientId=${p.patientId}`),
    API.treatments.list(p.patientId),
  ]);

  document.getElementById("view-body").innerHTML = `
    <div class="patient-bar">
      ${avatarEl(name, "avatar-lg")}
      <div class="patient-bar-info">
        <h4>${name} <span class="badge bg-teal" style="font-size:11px">${p.patientId}</span></h4>
        <div class="patient-bar-meta mt12">
          <div class="meta-item">Age: <span>${getAge(p.dob)} yrs</span></div>
          <div class="meta-item">DOB: <span>${fmtDate(p.dob)}</span></div>
          <div class="meta-item">Gender: <span>${p.gender}</span></div>
          <div class="meta-item">Blood: <span style="color:var(--red);font-weight:700">${p.bloodType}</span></div>
        </div>
        <div class="patient-bar-meta" style="margin-top:6px">
          <div class="meta-item">📞 <span>${p.phone}</span></div>
          <div class="meta-item">✉️ <span>${p.email||"—"}</span></div>
        </div>
      </div>
    </div>

    <div class="tabs">
      <button class="tab-btn active" onclick="switchTab(this,'vtab-info')">Info</button>
      <button class="tab-btn" onclick="switchTab(this,'vtab-appts')">Appointments (${appts.count})</button>
      <button class="tab-btn" onclick="switchTab(this,'vtab-treats')">Treatments (${treats.count})</button>
    </div>

    <div id="vtab-info" class="tab-panel active">
      <div class="form-grid">
        <div><div class="form-label mb8">Address</div><div class="fs13 c-text2">${p.address||"—"}</div></div>
        <div><div class="form-label mb8">Allergies</div><div class="fs13 ${p.allergies&&p.allergies!=='None'?'c-red':'c-text2'}">${p.allergies||"None"}</div></div>
        <div><div class="form-label mb8">Emergency Contact</div><div class="fs13 c-text2">${p.emergencyName||"—"} · ${p.emergencyPhone||"—"}</div></div>
        <div><div class="form-label mb8">Status</div><span class="badge ${p.status==='Active'?'bg-green':'bg-gray'}">${p.status}</span></div>
      </div>
    </div>

    <div id="vtab-appts" class="tab-panel">
      ${!appts.data.length ? `<div class="empty"><div class="empty-icon">📅</div><p>No appointments yet</p></div>` :
        `<div class="timeline">${appts.data.map(a => {
          const dc = a.status==="Completed"?"var(--green)":a.status==="Cancelled"?"var(--red)":"var(--accent)";
          return `<div class="tl-item">
            <div class="tl-left"><div class="tl-dot" style="background:${dc}"></div></div>
            <div class="tl-right">
              <div class="tl-date">${fmtDate(a.date)} · ${a.time}</div>
              <div class="tl-title">${a.type} ${statusBadge(a.status)}</div>
              <div class="fs12 c-text3 mt12">${a.doctor} · ${a.duration} min</div>
              ${a.notes?`<div class="tl-note">${a.notes}</div>`:""}
            </div>
          </div>`;
        }).join("")}</div>`}
    </div>

    <div id="vtab-treats" class="tab-panel">
      ${!treats.data.length ? `<div class="empty"><div class="empty-icon">🦷</div><p>No treatment records yet</p></div>` :
        `<div class="timeline">${treats.data.map(t => `<div class="tl-item">
          <div class="tl-left"><div class="tl-dot" style="background:var(--gold)"></div></div>
          <div class="tl-right">
            <div class="tl-date">${fmtDate(t.date)}</div>
            <div class="tl-title">${t.type} ${t.tooth?`<span class="badge bg-gray fs12">Tooth #${t.tooth}</span>`:""}</div>
            <div class="fs12 c-text3 mt12">${t.doctor} · <span class="c-green fw6">₹${t.cost||0}</span></div>
            ${t.notes?`<div class="tl-note">${t.notes}</div>`:""}
          </div>
        </div>`).join("")}</div>`}
    </div>`;

  openModal("modal-view");
}

// ─────────────────────────────────────────
// Appointments
// ─────────────────────────────────────────
async function loadAppointments() {
  showLoading("appts-tbody-wrap");
  const type   = document.getElementById("filter-appt-type")?.value   || "";
  const status = document.getElementById("filter-appt-status")?.value || "";
  const [res, pts] = await Promise.all([
    API.appointments.list(`type=${type}&status=${status}`),
    API.patients.list(),
  ]);
  STATE.patients = pts.data;
  renderApptsTable(res.data);
}

function renderApptsTable(rows) {
  const wrap = document.getElementById("appts-tbody-wrap");
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty"><div class="empty-icon">📅</div><p>No appointments found</p></div>`;
    return;
  }
  wrap.innerHTML = `<div class="table-scroller"><table>
    <thead><tr><th>Patient</th><th>Type</th><th>Date</th><th>Time</th><th>Doctor</th><th>Duration</th><th>Status</th><th>Notes</th><th>Actions</th></tr></thead>
    <tbody>${rows.map(a => {
      const p = STATE.patients.find(pt => pt.patientId === a.patientId);
      const name = p ? `${p.firstName} ${p.lastName}` : (a.patientName || a.patientId);
      return `<tr>
        <td><div class="flex-center gap10">
          ${avatarEl(name,"avatar-sm")}
          <div><div class="td-name">${name}</div><div class="td-sub">${a.patientId}</div></div>
        </div></td>
        <td>${typeBadge(a.type)}</td>
        <td class="fs13 c-text2">${fmtDate(a.date)}</td>
        <td class="fw6 c-accent">${a.time}</td>
        <td class="fs12 c-text2">${a.doctor}</td>
        <td class="fs12 c-text3">${a.duration} min</td>
        <td>${statusBadge(a.status)}</td>
        <td style="max-width:130px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:var(--text3)" title="${a.notes||''}">${a.notes||"—"}</td>
        <td><div class="flex gap6">
          ${a.status==="Scheduled" ? `
            <button class="btn btn-success btn-sm" onclick="setApptStatus('${a._id}','Completed')">✅</button>
            <button class="btn btn-secondary btn-sm" onclick="setApptStatus('${a._id}','Cancelled')">✕</button>
          ` : ""}
          <button class="btn btn-danger btn-icon btn-sm" onclick="delAppt('${a._id}')">🗑</button>
        </div></td>
      </tr>`;
    }).join("")}</tbody></table></div>`;
}

async function openApptModal(presetPatientId = null) {
  const pts = await API.patients.list("","","Active");
  const sel = document.getElementById("a-patient");
  sel.innerHTML = `<option value="">— Select existing patient —</option>` +
    pts.data.map(p => `<option value="${p.patientId}" ${p.patientId===presetPatientId?"selected":""}>${p.firstName} ${p.lastName} (${p.patientId})</option>`).join("");
  document.getElementById("a-walkin-name").value = "";
  document.getElementById("a-date").value = todayStr();
  document.getElementById("a-notes").value = "";
  STATE.selectedTime = null;
  await renderSlots();
  openModal("modal-appt");
}

function onPatientSelect(val) {
  if (val) document.getElementById("a-walkin-name").value = "";
}

async function renderSlots() {
  const d = document.getElementById("a-date").value;
  if (!d) return;
  let booked = [];
  try { const r = await API.appointments.slots(d); booked = r.booked; } catch {}
  const SLOTS = ["08:00","08:30","09:00","09:30","10:00","10:30","11:00","11:30","12:00","14:00","14:30","15:00","15:30","16:00","16:30","17:00"];
  document.getElementById("slot-grid").innerHTML = SLOTS.map(s => {
    const isBooked = booked.includes(s);
    const isSel = s === STATE.selectedTime;
    return `<div class="slot ${isBooked?"booked":""} ${isSel?"selected":""}" data-t="${s}">${s}</div>`;
  }).join("");
  document.querySelectorAll(".slot:not(.booked)").forEach(el => {
    el.addEventListener("click", () => {
      STATE.selectedTime = el.dataset.t;
      document.querySelectorAll(".slot").forEach(s => s.classList.remove("selected"));
      el.classList.add("selected");
    });
  });
}

async function saveAppt() {
  const patientId = document.getElementById("a-patient").value;
  const date      = document.getElementById("a-date").value;
  const time      = STATE.selectedTime;
  if (!patientId || !date || !time) { toast("Please select patient, date and time slot", "error"); return; }

  const btn = document.getElementById("btn-save-appt");
  btn.disabled = true; btn.innerHTML = `<div class="loader"></div> Booking…`;
  try {
    await API.appointments.add({
      patientId, date, time,
      type:     document.getElementById("a-type").value,
      doctor:   document.getElementById("a-doctor").value,
      duration: parseInt(document.getElementById("a-duration").value),
      notes:    document.getElementById("a-notes").value,
      status:   "Scheduled",
    });
    toast("Appointment booked!", "success");
    closeModal("modal-appt");
    if (STATE.currentPage === "appointments") await loadAppointments();
    if (STATE.currentPage === "dashboard")    await loadDashboard();
  } finally {
    btn.disabled = false; btn.innerHTML = "📅 Confirm Booking";
  }
}

async function setApptStatus(id, status) {
  await API.appointments.status(id, status);
  toast(`Appointment ${status.toLowerCase()}`, status==="Completed" ? "success" : "info");
  await loadAppointments();
}

async function delAppt(id) {
  if (!confirm("Delete this appointment?")) return;
  await API.appointments.del(id);
  toast("Appointment deleted", "info");
  await loadAppointments();
}

// ─────────────────────────────────────────
// History
// ─────────────────────────────────────────
async function loadHistory() {
  const res = await API.patients.list();
  STATE.patients = res.data;
  renderHistoryList(res.data);
}

function renderHistoryList(pts, query = "") {
  const filtered = query ? pts.filter(p => `${p.firstName} ${p.lastName} ${p.patientId}`.toLowerCase().includes(query.toLowerCase())) : pts;
  const el = document.getElementById("history-patient-list");
  el.innerHTML = filtered.map(p => {
    const name = `${p.firstName} ${p.lastName}`;
    return `<div class="today-card" style="cursor:pointer;margin-bottom:8px" onclick="viewPatient('${p._id}')">
      ${avatarEl(name,"avatar-sm")}
      <div style="flex:1">
        <div class="td-name">${name}</div>
        <div class="td-sub">${p.patientId} · ${p.bloodType}</div>
      </div>
      <span class="badge ${p.status==='Active'?'bg-green':'bg-gray'}">${p.status}</span>
    </div>`;
  }).join("") || `<div class="empty"><div class="empty-icon">🔍</div><p>No patients found</p></div>`;
}

// ─────────────────────────────────────────
// Treatments
// ─────────────────────────────────────────
async function loadTreatments() {
  const [res, pts, stats] = await Promise.all([
    API.treatments.list(),
    API.patients.list(),
    API.stats(),
  ]);
  STATE.patients = pts.data;
  document.getElementById("t-stat-checkup").textContent  = stats.treatmentBreakdown.Checkup;
  document.getElementById("t-stat-surgery").textContent  = stats.treatmentBreakdown.Surgery;
  document.getElementById("t-stat-other").textContent    = stats.treatmentBreakdown.Other;

  // Populate patient select
  const sel = document.getElementById("tr-patient");
  sel.innerHTML = `<option value="">Select patient…</option>` +
    pts.data.map(p => `<option value="${p.patientId}">${p.firstName} ${p.lastName} (${p.patientId})</option>`).join("");

  document.getElementById("tr-date").value = todayStr();
  renderTreatmentsTable(res.data, pts.data);
}

function renderTreatmentsTable(rows, patients) {
  const wrap = document.getElementById("treats-table-wrap");
  if (!rows.length) {
    wrap.innerHTML = `<div class="empty"><div class="empty-icon">🦷</div><p>No treatment records yet</p></div>`;
    return;
  }
  wrap.innerHTML = `<div class="table-scroller"><table>
    <thead><tr><th>Patient</th><th>Type</th><th>Date</th><th>Doctor</th><th>Tooth</th><th>Cost</th><th>Notes</th><th></th></tr></thead>
    <tbody>${rows.map(t => {
      const p = patients.find(pt => pt.patientId === t.patientId);
      const name = p ? `${p.firstName} ${p.lastName}` : t.patientId;
      return `<tr>
        <td class="td-name">${name}</td>
        <td>${typeBadge(t.type)}</td>
        <td class="fs12 c-text2">${fmtDate(t.date)}</td>
        <td class="fs12 c-text2">${t.doctor}</td>
        <td class="fs12 c-text3">${t.tooth||"—"}</td>
        <td class="fw6 c-green">₹${t.cost||0}</td>
        <td style="max-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px;color:var(--text3)">${t.notes||"—"}</td>
        <td><button class="btn btn-danger btn-icon btn-sm" onclick="delTreatment('${t._id}')">🗑</button></td>
      </tr>`;
    }).join("")}</tbody></table></div>`;
}

async function saveTreatment() {
  const d = {
    patientId: document.getElementById("tr-patient").value,
    type:      document.getElementById("tr-type").value,
    date:      document.getElementById("tr-date").value,
    doctor:    document.getElementById("tr-doctor").value,
    tooth:     document.getElementById("tr-tooth").value,
    cost:      parseFloat(document.getElementById("tr-cost").value)||0,
    notes:     document.getElementById("tr-notes").value,
  };
  if (!d.patientId) { toast("Please select a patient", "error"); return; }
  const btn = document.getElementById("btn-save-treatment");
  btn.disabled = true; btn.innerHTML = `<div class="loader"></div>`;
  try {
    await API.treatments.add(d);
    toast("Treatment record saved", "success");
    ["tr-tooth","tr-cost","tr-notes"].forEach(id => document.getElementById(id).value = "");
    await loadTreatments();
  } finally { btn.disabled = false; btn.innerHTML = "💾 Save Record"; }
}

async function delTreatment(id) {
  if (!confirm("Delete this treatment record?")) return;
  await API.treatments.del(id);
  toast("Record deleted", "info");
  await loadTreatments();
}

// ─────────────────────────────────────────
// Database & Cache
// ─────────────────────────────────────────
async function loadDatabase() {
  const [stats, cacheInfo] = await Promise.all([API.stats(), API.cache.info()]);
  document.getElementById("db-patients-count").textContent = `${stats.totalPatients} docs`;
  document.getElementById("db-appts-count").textContent    = `${stats.totalAppointments} docs`;
  const treats = await API.treatments.list();
  document.getElementById("db-treats-count").textContent  = `${treats.count} docs`;
  renderCachePanel(cacheInfo);
}

function renderCachePanel(info) {
  const el = document.getElementById("cache-entries");
  if (!info.keys.length) {
    el.innerHTML = `<div class="c-text3 fs13" style="text-align:center;padding:16px">Cache is empty</div>`;
  } else {
    el.innerHTML = info.keys.map(k => `
      <div class="cache-entry">
        <div>
          <div class="key">${k.key}</div>
          <div class="ttl">TTL: ${k.ttl}s</div>
        </div>
        <span class="badge bg-yellow">LIVE</span>
      </div>`).join("");
  }
  document.getElementById("cache-hit-pct").textContent = info.hitRate + "%";
  document.getElementById("cache-hit-bar").style.width = info.hitRate + "%";
  document.getElementById("cache-hits").textContent   = info.hits;
  document.getElementById("cache-misses").textContent = info.misses;
}

async function flushCache() {
  await API.cache.flush();
  toast("Redis cache flushed", "info");
  await loadDatabase();
}

async function warmupCache() {
  const r = await API.cache.warmup();
  toast(`Cache warmed up — ${r.warmed} keys loaded`, "success");
  await loadDatabase();
}

async function viewCollection(name) {
  const el = document.getElementById("collection-viewer");
  el.textContent = "Loading…";
  let data;
  if (name === "patients")     data = await API.patients.list();
  if (name === "appointments") data = await API.appointments.list();
  if (name === "treatments")   data = await API.treatments.list();
  el.textContent = JSON.stringify(data.data.slice(0,10), null, 2);
}

function runQuery() {
  const q = document.getElementById("db-query").value.trim();
  const el = document.getElementById("query-result");
  const matchFind  = q.match(/db\.(\w+)\.find\((.*)\)/s);
  const matchCount = q.match(/db\.(\w+)\.count\((.*)\)/s);
  if (matchFind) {
    const coll = matchFind[1];
    const api = { patients: API.patients.list, appointments: () => API.appointments.list(), treatments: API.treatments.list }[coll];
    if (!api) { el.textContent = "// Unknown collection: " + coll; return; }
    el.textContent = "Running…";
    api().then(r => { el.textContent = JSON.stringify(r.data, null, 2); }).catch(() => { el.textContent = "// Error"; });
    return;
  }
  if (matchCount) {
    el.textContent = "// Use the stats endpoint for counts";
    return;
  }
  el.textContent = `// Supported syntax:\n// db.patients.find({})\n// db.appointments.find({})\n// db.treatments.find({})`;
}

// ─────────────────────────────────────────
// Modal Helpers
// ─────────────────────────────────────────
function openModal(id) { document.getElementById(id).classList.add("open"); }
function closeModal(id) { document.getElementById(id).classList.remove("open"); }

function switchTab(btn, tabId) {
  const scope = btn.closest(".modal-body") || btn.closest(".tab-scope");
  scope.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
  scope.querySelectorAll(".tab-panel").forEach(p => p.classList.remove("active"));
  btn.classList.add("active");
  document.getElementById(tabId).classList.add("active");
}

// Close modal on overlay click
document.querySelectorAll(".modal-overlay").forEach(m => {
  m.addEventListener("click", e => { if (e.target === m) closeModal(m.id); });
});

// ─────────────────────────────────────────
// Global Search
// ─────────────────────────────────────────
let searchTimer;
function onSearch(val) {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(async () => {
    if (!val) return;
    const res = await API.patients.list(val);
    if (res.data.length === 1) viewPatient(res.data[0]._id);
    else if (STATE.currentPage === "patients") renderPatientsTable(res.data);
    else if (STATE.currentPage === "history")  renderHistoryList(res.data, val);
  }, 350);
}

// ─────────────────────────────────────────
// Init
// ─────────────────────────────────────────
document.addEventListener("DOMContentLoaded", () => {
  ensureAuth();
});

async function ensureAuth() {
  if (localStorage.getItem("pearlcare_access_token")) { navigate("dashboard"); return; }
  const email = window.prompt("PearlCare email");
  if (!email) return;
  const password = window.prompt("Password (minimum 12 characters)");
  if (!password) return;
  try {
    const tokens = await API.auth.login({ email, password });
    localStorage.setItem("pearlcare_access_token", tokens.access_token);
    localStorage.setItem("pearlcare_refresh_token", tokens.refresh_token);
    navigate("dashboard");
  } catch (_) {
    const reset = window.confirm("Login failed. Send password-reset instructions?");
    if (reset) await API.auth.forgot({ email }).catch(() => {});
  }
}
