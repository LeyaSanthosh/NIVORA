const state = { medicines: [], reminders: [], contacts: [], storageMode: null };
const notifiedReminders = new Set();
let toastTimeout;
let modalOpener;

async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Something went wrong");
  return data;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, char => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;",
  }[char]));
}

function toast(message) {
  const element = document.getElementById("toast");
  element.textContent = message;
  element.classList.add("show");
  clearTimeout(toastTimeout);
  toastTimeout = setTimeout(() => element.classList.remove("show"), 3000);
}

function openModal(title, fields, submitLabel, onSubmit) {
  document.getElementById("modalTitle").textContent = title;
  const form = document.getElementById("modalForm");
  form.innerHTML = `<div class="form-grid">${fields.map(field => {
    const required = field.required ? "required" : "";
    const value = escapeHtml(field.value || "");
    if (field.type === "textarea") {
      return `<div class="form-field"><label for="${field.name}">${field.label}</label><textarea id="${field.name}" name="${field.name}" ${required}>${value}</textarea></div>`;
    }
    if (field.options) {
      return `<div class="form-field"><label for="${field.name}">${field.label}</label><select id="${field.name}" name="${field.name}">${field.options.map(option => `<option ${option === field.value ? "selected" : ""}>${escapeHtml(option)}</option>`).join("")}</select></div>`;
    }
    return `<div class="form-field"><label for="${field.name}">${field.label}</label><input id="${field.name}" name="${field.name}" type="${field.type || "text"}" value="${value}" ${required}></div>`;
  }).join("")}</div><div class="form-actions"><button type="button" class="secondary-button" data-close-modal>Cancel</button><button type="submit" class="primary-button">${submitLabel}</button></div>`;
  form.onsubmit = async event => {
    event.preventDefault();
    const payload = Object.fromEntries(new FormData(form));
    const submitButton = form.querySelector('button[type="submit"]');
    const submitLabel = submitButton.textContent;
    submitButton.disabled = true;
    submitButton.textContent = "Saving...";
    try {
      await onSubmit(payload);
      closeModal();
      try {
        await refreshAll();
      } catch (error) {
        toast(`Saved, but the latest data could not be refreshed: ${error.message}`);
      }
    } catch (error) {
      toast(error.message);
      submitButton.disabled = false;
      submitButton.textContent = submitLabel;
    }
  };
  document.getElementById("modal").classList.add("open");
  document.getElementById("modal").setAttribute("aria-hidden", "false");
  modalOpener = document.activeElement;
  form.querySelector("input, select, textarea")?.focus();
}

function closeModal() {
  document.getElementById("modal").classList.remove("open");
  document.getElementById("modal").setAttribute("aria-hidden", "true");
  modalOpener?.focus();
  modalOpener = null;
}

function formatDate(value) {
  if (!value) return "Not set";
  const date = new Date(`${value}T00:00:00`);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

function expiryStatus(expiryDate) {
  if (!expiryDate) return { label: "No expiry date", className: "missing" };
  if (!/^\d{4}-\d{2}-\d{2}$/.test(expiryDate)) return { label: "Invalid date", className: "invalid" };
  const [year, month, day] = expiryDate.split("-").map(Number);
  const expiry = new Date(0);
  expiry.setHours(0, 0, 0, 0);
  expiry.setFullYear(year, month - 1, day);
  if (expiry.getFullYear() !== year || expiry.getMonth() !== month - 1 || expiry.getDate() !== day) {
    return { label: "Invalid date", className: "invalid" };
  }
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  if (expiry < today) return { label: "Expired", className: "expired" };
  const soon = new Date(today);
  soon.setDate(soon.getDate() + 30);
  if (expiry <= soon) return { label: "Expiring soon", className: "soon" };
  return { label: "Valid", className: "" };
}

function renderDashboard(data) {
  document.getElementById("totalMedicines").textContent = data.total_medicines;
  document.getElementById("upcomingReminders").textContent = data.upcoming_reminders;
  document.getElementById("expiryAlerts").textContent = data.expiry_alerts;
  document.getElementById("dailyProgress").textContent = `${data.checklist_progress}%`;

  const medicines = document.getElementById("dashboardMedicines");
  if (!state.medicines.length) {
    medicines.innerHTML = '<div class="empty-state">No medicines added yet</div>';
  } else {
    medicines.innerHTML = state.medicines.slice(0, 3).map(medicine => {
      const status = expiryStatus(medicine.expiry_date);
      return `<div class="preview-item"><div class="preview-icon">◫</div><div><strong>${escapeHtml(medicine.name)}</strong><p>${escapeHtml(medicine.schedule)}</p></div><span class="status-chip ${status.className}">${status.label}</span></div>`;
    }).join("");
  }

  const reminders = document.getElementById("dashboardReminders");
  if (!state.reminders.length) {
    reminders.innerHTML = '<div class="empty-state">No reminders added yet</div>';
  } else {
    reminders.innerHTML = state.reminders.slice(0, 4).map(reminder => {
      return `<div class="preview-item"><div class="preview-icon">◷</div><div><strong>${escapeHtml(reminder.time)}</strong><p>${escapeHtml(reminder.medicine)} · ${escapeHtml(reminder.repeat)}</p></div></div>`;
    }).join("");
  }
}

function renderMedicines() {
  const table = document.getElementById("medicineTable");
  if (!state.medicines.length) {
    table.innerHTML = '<tr><td colspan="5"><div class="empty-state">Add your first medicine to begin organising it.</div></td></tr>';
  } else {
    table.innerHTML = state.medicines.map(medicine => {
      const status = expiryStatus(medicine.expiry_date);
      return `<tr><td><strong>${escapeHtml(medicine.name)}</strong><small>${escapeHtml(medicine.notes || "No notes")}</small></td><td>${escapeHtml(medicine.schedule)}</td><td><small>Start ${formatDate(medicine.start_date)}<br>End ${formatDate(medicine.end_date)}</small></td><td><span class="status-chip ${status.className}">${status.label}</span><br><small>${formatDate(medicine.expiry_date)}</small></td><td><div class="row-actions"><button class="small-button" data-edit-medicine="${medicine.id}">Edit</button><button class="small-button danger" data-delete-medicine="${medicine.id}">Delete</button></div></td></tr>`;
    }).join("");
  }

  const counts = { expired: 0, soon: 0, valid: 0, missing: 0, invalid: 0 };
  state.medicines.forEach(medicine => {
    const status = expiryStatus(medicine.expiry_date);
    if (status.className === "expired") counts.expired++;
    else if (status.className === "soon") counts.soon++;
    else if (status.className === "missing") counts.missing++;
    else if (status.className === "invalid") counts.invalid++;
    else counts.valid++;
  });
  document.getElementById("expirySummary").innerHTML = `<article class="danger"><span>Expired</span><strong>${counts.expired}</strong></article><article class="soon"><span>Expiring in 30 days</span><strong>${counts.soon}</strong></article><article><span>Valid</span><strong>${counts.valid}</strong></article><article><span>Expiry not entered</span><strong>${counts.missing}</strong></article><article class="invalid"><span>Invalid date</span><strong>${counts.invalid}</strong></article>`;
}

function medicineFields(medicine = {}) {
  medicine = medicine || {};
  return [
    { name: "name", label: "Medicine name", required: true, value: medicine.name },
    { name: "schedule", label: "Prescribed schedule", required: true, value: medicine.schedule },
    { name: "start_date", label: "Start date", type: "date", value: medicine.start_date },
    { name: "end_date", label: "End date", type: "date", value: medicine.end_date },
    { name: "expiry_date", label: "Expiry date", type: "date", value: medicine.expiry_date },
    { name: "notes", label: "Notes", type: "textarea", value: medicine.notes },
  ];
}

function addMedicine(medicine = null) {
  openModal(medicine ? "Edit medicine" : "Add medicine", medicineFields(medicine), medicine ? "Save changes" : "Add medicine", async payload => {
    const savedMedicine = medicine
      ? await api(`/api/medicines/${medicine.id}`, { method: "PUT", body: JSON.stringify(payload) })
      : await api("/api/medicines", { method: "POST", body: JSON.stringify(payload) });
    if (medicine) {
      state.medicines = state.medicines.map(item => item.id === savedMedicine.id ? savedMedicine : item);
    } else {
      state.medicines = [savedMedicine, ...state.medicines];
    }
    renderMedicines();
    const destination = state.storageMode ? ` in ${state.storageMode}` : "";
    toast(medicine ? `Medicine updated${destination}` : `Medicine added${destination}`);
  });
}

function renderReminders() {
  const grid = document.getElementById("reminderGrid");
  if (!state.reminders.length) {
    grid.innerHTML = '<div class="empty-state">No medicine reminders added.</div>';
  } else {
    grid.innerHTML = state.reminders.map(reminder => `<article class="reminder-card"><div class="reminder-actions"><button class="small-button" data-edit-reminder="${reminder.id}">Edit</button><button class="small-button danger" data-delete-reminder="${reminder.id}" aria-label="Delete reminder">Delete</button></div><div class="reminder-time">${escapeHtml(reminder.time)}</div><h3>${escapeHtml(reminder.medicine)}</h3><p>${escapeHtml(reminder.repeat)}</p>${reminder.notes ? `<p>${escapeHtml(reminder.notes)}</p>` : ""}</article>`).join("");
  }
}

function editReminder(reminder) {
  openModal("Edit reminder", [
    { name: "medicine", label: "Medicine name", required: true, value: reminder.medicine },
    { name: "time", label: "Reminder time", type: "time", required: true, value: reminder.time },
    { name: "repeat", label: "Repeat", options: ["Every day", "Weekdays", "Weekends", "Custom - as prescribed"], value: reminder.repeat },
    { name: "notes", label: "Notes", type: "textarea", value: reminder.notes },
  ], "Save changes", async payload => {
    await api(`/api/reminders/${reminder.id}`, { method: "PUT", body: JSON.stringify(payload) });
    toast("Reminder updated");
  });
}

function addReminder() {
  openModal("Add reminder", [
    { name: "medicine", label: "Medicine name", required: true },
    { name: "time", label: "Reminder time", type: "time", required: true },
    { name: "repeat", label: "Repeat", options: ["Every day", "Weekdays", "Weekends", "Custom - as prescribed"], value: "Every day" },
    { name: "notes", label: "Notes", type: "textarea" },
  ], "Add reminder", async payload => {
    await api("/api/reminders", { method: "POST", body: JSON.stringify(payload) });
    toast("Reminder added");
  });
}

async function renderChecklist() {
  const checklist = await api("/api/checklist");
  const items = [
    ["hydration", "Drink enough water"],
    ["nutrition", "Eat healthy food"],
    ["sleep", "Get adequate sleep"],
    ["hygiene", "Maintain personal hygiene"],
    ["winter_care", "Follow suitable winter protection habits"],
  ];
  let completed = 0;
  document.getElementById("checklistItems").innerHTML = items.map(([key, label]) => {
    if (checklist[key]) completed++;
    return `<label class="check-item"><input type="checkbox" data-check-key="${key}" ${checklist[key] ? "checked" : ""}><span class="check-box"></span><span>${label}</span></label>`;
  }).join("");
  const percent = completed * 20;
  document.getElementById("checklistPercent").textContent = `${percent}%`;
  document.getElementById("checklistProgress").style.width = `${percent}%`;
  document.getElementById("todayDate").textContent = new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });
}

async function saveChecklist() {
  const payload = {};
  document.querySelectorAll("[data-check-key]").forEach(input => payload[input.dataset.checkKey] = input.checked);
  try {
    await api("/api/checklist", { method: "POST", body: JSON.stringify(payload) });
  } catch (error) {
    toast(error.message);
    try {
      await renderChecklist();
    } catch (refreshError) {
      toast(`Could not restore the saved checklist: ${refreshError.message}`);
    }
    return;
  }
  try {
    await renderChecklist();
    await refreshDashboard();
  } catch (error) {
    toast(`Checklist saved, but the latest data could not be refreshed: ${error.message}`);
  }
}

function renderContacts() {
  const grid = document.getElementById("contactGrid");
  if (!state.contacts.length) {
    grid.innerHTML = '<div class="empty-state">No personal emergency contacts saved.</div>';
  } else {
    grid.innerHTML = state.contacts.map(contact => `<article class="contact-card"><div class="contact-actions"><button class="small-button" data-edit-contact="${contact.id}">Edit</button><button class="small-button danger" data-delete-contact="${contact.id}" aria-label="Delete contact">Delete</button></div><h3>${escapeHtml(contact.name)}</h3><p>${escapeHtml(contact.relation || "Emergency contact")}</p><a href="tel:${escapeHtml(contact.phone)}">${escapeHtml(contact.phone)}</a></article>`).join("");
  }
}

function contactFields(contact = {}) {
  return [
    { name: "name", label: "Contact name", required: true, value: contact.name },
    { name: "phone", label: "Phone number", type: "tel", required: true, value: contact.phone },
    { name: "relation", label: "Relationship or role", value: contact.relation },
  ];
}

function editContact(contact) {
  openModal("Edit emergency contact", contactFields(contact), "Save changes", async payload => {
    await api(`/api/contacts/${contact.id}`, { method: "PUT", body: JSON.stringify(payload) });
    toast("Emergency contact updated");
  });
}

function addContact() {
  openModal("Add emergency contact", contactFields(), "Save contact", async payload => {
    await api("/api/contacts", { method: "POST", body: JSON.stringify(payload) });
    toast("Emergency contact saved");
  });
}

async function refreshDashboard() {
  const data = await api("/api/dashboard");
  renderDashboard(data);
}

async function refreshAll() {
  const [medicines, reminders, contacts] = await Promise.all([
    api("/api/medicines"), api("/api/reminders"), api("/api/contacts"),
  ]);
  state.medicines = medicines;
  state.reminders = reminders;
  state.contacts = contacts;
  renderMedicines();
  renderReminders();
  renderContacts();
  await refreshDashboard();
  await renderChecklist();
}

document.addEventListener("click", async event => {
  const close = event.target.closest("[data-close-modal]");
  if (close) closeModal();

  const nav = event.target.closest("[data-go]");
  if (nav) {
    document.querySelector(`.nav-link[href="#${nav.dataset.go}"]`)?.click();
  }

  const navLink = event.target.closest("a[data-section]");
  if (navLink) {
    event.preventDefault();
    showSection(navLink.dataset.section);
  }

  const edit = event.target.closest("[data-edit-medicine]");
  if (edit) addMedicine(state.medicines.find(item => item.id === edit.dataset.editMedicine));

  const editReminderButton = event.target.closest("[data-edit-reminder]");
  if (editReminderButton) editReminder(state.reminders.find(item => item.id === editReminderButton.dataset.editReminder));

  const editContactButton = event.target.closest("[data-edit-contact]");
  if (editContactButton) editContact(state.contacts.find(item => item.id === editContactButton.dataset.editContact));

  const deleteMedicine = event.target.closest("[data-delete-medicine]");
  if (deleteMedicine && confirm("Delete this medicine?")) {
    try { await api(`/api/medicines/${deleteMedicine.dataset.deleteMedicine}`, { method: "DELETE" }); toast("Medicine deleted"); await refreshAll(); } catch (error) { toast(error.message); }
  }

  const deleteReminder = event.target.closest("[data-delete-reminder]");
  if (deleteReminder) {
    try {
      await api(`/api/reminders/${deleteReminder.dataset.deleteReminder}`, { method: "DELETE" });
      toast("Reminder deleted"); await refreshAll();
    } catch (error) { toast(error.message); }
  }

  const deleteContact = event.target.closest("[data-delete-contact]");
  if (deleteContact) {
    try {
      await api(`/api/contacts/${deleteContact.dataset.deleteContact}`, { method: "DELETE" });
      toast("Contact deleted"); await refreshAll();
    } catch (error) { toast(error.message); }
  }

  const tipFilter = event.target.closest("[data-tip-filter]");
  if (tipFilter) {
    document.querySelectorAll(".tip-filter").forEach(button => button.classList.remove("active"));
    tipFilter.classList.add("active");
    const category = tipFilter.dataset.tipFilter;
    document.querySelectorAll(".tip-card[data-category]").forEach(card => {
      card.hidden = category !== "all" && card.dataset.category !== category;
    });
  }
});

document.addEventListener("keydown", event => {
  const modal = document.getElementById("modal");
  if (!modal.classList.contains("open")) return;
  if (event.key === "Escape") {
    closeModal();
    return;
  }
  if (event.key !== "Tab") return;
  const focusable = modal.querySelectorAll('button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled])');
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
});

function showSection(sectionId, updateHash = true) {
  if (!document.getElementById(sectionId)?.classList.contains("page-section")) return;
  document.querySelectorAll(".nav-list .nav-link[data-section]").forEach(item => {
    item.classList.toggle("active", item.dataset.section === sectionId);
  });
  document.querySelectorAll(".page-section").forEach(section => section.classList.toggle("active", section.id === sectionId));
  document.getElementById("sidebar").classList.remove("open");
  document.getElementById("menuButton").setAttribute("aria-expanded", "false");
  if (updateHash && location.hash !== `#${sectionId}`) history.pushState(null, "", `#${sectionId}`);
}

window.addEventListener("popstate", () => showSection(location.hash.slice(1) || "dashboard", false));

document.getElementById("menuButton").addEventListener("click", event => {
  const sidebar = document.getElementById("sidebar");
  const isOpen = sidebar.classList.toggle("open");
  event.currentTarget.setAttribute("aria-expanded", String(isOpen));
});
document.getElementById("addMedicineButton").addEventListener("click", () => addMedicine());
document.getElementById("addReminderButton").addEventListener("click", addReminder);
document.getElementById("addContactButton").addEventListener("click", addContact);
document.getElementById("checklistItems").addEventListener("change", saveChecklist);

document.getElementById("notificationButton").addEventListener("click", async () => {
  if (!("Notification" in window)) return toast("Browser notifications are not supported here");
  try {
    const permission = await Notification.requestPermission();
    toast(permission === "granted" ? "Browser notifications enabled" : "Notification permission was not granted");
  } catch (error) {
    toast(`Could not enable browser notifications: ${error.message}`);
  }
});

async function initialise() {
  const hour = new Date().getHours();
  document.getElementById("pageTitle").textContent = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  try {
    const status = await api("/api/status");
    const modeLabel = document.getElementById("modeLabel");
    state.storageMode = status.mode;
    modeLabel.textContent = status.mode;
    modeLabel.title = status.message || status.mode;
    if (status.mode === "Local SQLite") toast(status.message || status.aws_error || "Using local SQLite.");
  } catch (error) {
    document.getElementById("modeLabel").textContent = "Storage unavailable";
  }
  await refreshAll();

  setInterval(async () => {
    if (!("Notification" in window) || Notification.permission !== "granted") return;
    const now = new Date();
    const time = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
    const dateKey = `${now.getFullYear()}-${now.getMonth()}-${now.getDate()}`;
    state.reminders.forEach(reminder => {
      const weekday = now.getDay();
      const occursToday = reminder.repeat === "Every day"
        || reminder.repeat === "Custom - as prescribed"
        || reminder.repeat === "Weekdays" && weekday >= 1 && weekday <= 5
        || reminder.repeat === "Weekends" && (weekday === 0 || weekday === 6);
      const notificationKey = `${reminder.id}:${dateKey}:${time}`;
      if (occursToday && reminder.time === time && !notifiedReminders.has(notificationKey)) {
        new Notification("NIVORA medicine reminder", { body: `Reminder for ${reminder.medicine}. Follow your prescribed personal schedule.` });
        notifiedReminders.add(notificationKey);
      }
    });
  }, 30000);
}

if (location.hash) showSection(location.hash.slice(1), false);
initialise().catch(error => toast(error.message));
