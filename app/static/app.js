"use strict";

const state = {
  persons: [],
  personId: null,
  from: null,
  to: null,
  editingPerson: null,
  editingMeasurement: null,
  stufen: [],
  measurements: [],
  measurementsOpen: false,
};

const el = (id) => document.getElementById(id);

/* ---------------------------------------------------------------- Helpers */

function pad(value) {
  return String(value).padStart(2, "0");
}

function toDateInput(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function toDateTimeInput(date) {
  return `${toDateInput(date)}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function localDateToIso(value, endOfDay) {
  if (!value) return null;
  const suffix = endOfDay ? "T23:59:59" : "T00:00:00";
  return new Date(`${value}${suffix}`).toISOString();
}

function fmtDate(iso) {
  return new Date(iso).toLocaleDateString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

function fmtTime(iso) {
  return new Date(iso).toLocaleTimeString("de-DE", {
    hour: "2-digit",
    minute: "2-digit",
  });
}

function num(value, digits = 0) {
  if (value === null || value === undefined) return "–";
  return value.toLocaleString("de-DE", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

function flash(message, isOk = false) {
  const box = el("flash");
  box.textContent = message;
  box.classList.toggle("ok", isOk);
  box.hidden = false;
  window.clearTimeout(flash._timer);
  flash._timer = window.setTimeout(() => {
    box.hidden = true;
  }, 7000);
}

function hideFlash() {
  el("flash").hidden = true;
}

function setBusy(busy) {
  document.body.classList.toggle("busy", busy);
}

function setStatus(text) {
  el("status-line").textContent = text;
}

async function api(path, options = {}) {
  const init = { ...options };
  if (init.body !== undefined && typeof init.body !== "string") {
    init.body = JSON.stringify(init.body);
  }
  if (init.body !== undefined) {
    init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
  }
  const response = await fetch(path, init);
  const text = await response.text();
  let data = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch (error) {
      data = null;
    }
  }
  if (!response.ok) {
    const message = (data && data.error) || `Fehler ${response.status}`;
    throw new Error(message);
  }
  return data;
}

/* -------------------------------------------------------- Blutdruckbereiche */

function stufeIndex(value, axis) {
  const thresholds = state.stufen.slice(0, -1);
  return thresholds.filter((stufe) => value >= stufe[axis]).length;
}

function stufeFuer(sysValue, diaValue) {
  if (!state.stufen.length) return null;
  const index = Math.max(stufeIndex(sysValue, "sys"), stufeIndex(diaValue, "dia"));
  return state.stufen[Math.min(index, state.stufen.length - 1)];
}

function stufeChip(stufe) {
  const chip = el("input-stufe");
  if (!stufe) {
    chip.hidden = true;
    return;
  }
  chip.hidden = false;
  chip.textContent = stufe.label;
  chip.style.background = stufe.color;
}

/* ------------------------------------------------- Dialog / Messwertliste */

function measurementDialog() {
  return el("measurement-dialog");
}

function openMeasurementDialog() {
  const dialog = measurementDialog();
  if (!dialog) return;
  setMeasurementsOpen(true);
  updateStufePreview();
  if (typeof dialog.showModal === "function") {
    if (!dialog.open) dialog.showModal();
  } else {
    dialog.setAttribute("open", "");
  }
  const sysField = el("measurement-form").elements.namedItem("sys");
  if (sysField) sysField.focus();
}

function closeMeasurementDialog() {
  const dialog = measurementDialog();
  if (!dialog) return;
  if (typeof dialog.close === "function" && dialog.open) {
    dialog.close();
  } else {
    dialog.removeAttribute("open");
  }
}

function setMeasurementsOpen(open) {
  state.measurementsOpen = Boolean(open);
  const body = el("measurements-body");
  const toggle = el("btn-measurements-toggle");
  if (body) body.hidden = !state.measurementsOpen;
  if (toggle) toggle.setAttribute("aria-expanded", state.measurementsOpen ? "true" : "false");
}

function toggleMeasurements() {
  setMeasurementsOpen(!state.measurementsOpen);
}

/* ---------------------------------------------------------------- Personen */

function activePersons() {
  return state.persons.filter((person) => person.aktiv);
}

function currentPerson() {
  return state.persons.find((person) => person.id === state.personId) || null;
}

function renderPersonSelect() {
  const select = el("person-select");
  select.innerHTML = "";
  const persons = activePersons();
  if (!persons.length) {
    const option = new Option("– keine Person angelegt –", "");
    select.add(option);
    select.disabled = true;
    return;
  }
  select.disabled = false;
  persons.forEach((person) => {
    select.add(new Option(`${person.vorname} ${person.nachname}`.trim(), String(person.id)));
  });
  if (state.personId) {
    select.value = String(state.personId);
  }
}

function renderPersonSummary() {
  const box = el("person-summary");
  const person = currentPerson();
  if (!person) {
    box.textContent = "Keine Person ausgewählt. Lege über „Neu“ eine Person an.";
    return;
  }
  box.innerHTML = "";
  const line = (label, value) => {
    if (!value) return;
    const row = document.createElement("div");
    row.textContent = `${label}: ${value}`;
    box.appendChild(row);
  };
  line("Name", `${person.vorname} ${person.nachname}`.trim());
  line("Geburtsjahr", person.geburtsjahr);
  line("Hausarzt", person.hausarzt_name);
  line("Telefon Praxis", person.hausarzt_telefon);
  line("E-Mail Praxis", person.hausarzt_email);
}

function openPersonForm(person) {
  state.editingPerson = person ? person.id : null;
  const form = el("person-form");
  form.hidden = false;
  form.elements.namedItem("vorname").value = person ? person.vorname || "" : "";
  form.elements.namedItem("nachname").value = person ? person.nachname || "" : "";
  form.elements.namedItem("geburtsjahr").value = person && person.geburtsjahr ? person.geburtsjahr : "";
  form.elements.namedItem("hausarzt_name").value = person ? person.hausarzt_name || "" : "";
  form.elements.namedItem("hausarzt_telefon").value = person ? person.hausarzt_telefon || "" : "";
  form.elements.namedItem("hausarzt_email").value = person ? person.hausarzt_email || "" : "";
  el("person-error").hidden = true;
  form.elements.namedItem("vorname").focus();
}

function closePersonForm() {
  el("person-form").hidden = true;
  el("person-error").hidden = true;
  state.editingPerson = null;
}

async function savePerson(event) {
  event.preventDefault();
  const form = el("person-form");
  const errorBox = el("person-error");
  const payload = {
    vorname: form.elements.namedItem("vorname").value.trim(),
    nachname: form.elements.namedItem("nachname").value.trim(),
    geburtsjahr: form.elements.namedItem("geburtsjahr").value
      ? Number(form.elements.namedItem("geburtsjahr").value)
      : null,
    hausarzt_name: form.elements.namedItem("hausarzt_name").value.trim() || null,
    hausarzt_telefon: form.elements.namedItem("hausarzt_telefon").value.trim() || null,
    hausarzt_email: form.elements.namedItem("hausarzt_email").value.trim() || null,
  };
  try {
    let person;
    if (state.editingPerson) {
      person = await api(`/api/persons/${state.editingPerson}`, { method: "PUT", body: payload });
    } else {
      person = await api("/api/persons", { method: "POST", body: payload });
    }
    closePersonForm();
    await loadPersons(person.id);
    flash("Personendaten gespeichert.", true);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
}

async function deletePerson() {
  const person = currentPerson();
  if (!person) return;
  const name = `${person.vorname} ${person.nachname}`.trim();
  if (!window.confirm(`Person „${name}“ mit allen Messwerten löschen?`)) return;
  try {
    await api(`/api/persons/${person.id}`, { method: "DELETE" });
    state.personId = null;
    await loadPersons();
    flash("Person gelöscht.", true);
  } catch (error) {
    flash(error.message);
  }
}

async function loadPersons(preferredId = null) {
  state.persons = await api("/api/persons");
  const persons = activePersons();
  let next = preferredId;
  if (next === null || next === undefined) {
    next = state.personId;
  }
  if (!persons.some((person) => person.id === next)) {
    next = persons.length ? persons[0].id : null;
  }
  state.personId = next;
  renderPersonSelect();
  renderPersonSummary();
  await onPersonChanged();
}

/* ------------------------------------------------------------- Aktions-Icons */

const ICONS = {
  edit:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4l10-10a2.5 2.5 0 0 0-3.5-3.5L4.5 16.5 4 20z"/>' +
    '<path d="M13.5 7.5 16.5 10.5"/></svg>',
  delete:
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16"/>' +
    '<path d="M9 7V4.8c0-.5.4-.8.8-.8h4.4c.4 0 .8.3.8.8V7"/>' +
    '<path d="M6.5 7l.9 12.2c0 .4.4.8.8.8h7.6c.4 0 .8-.4.8-.8L17.5 7"/>' +
    '<path d="M10.5 11v5.5M13.5 11v5.5"/></svg>',
  lock:
    '<svg viewBox="0 0 24 24" aria-hidden="true">' +
    '<rect x="5" y="10.5" width="14" height="9.5" rx="1.6"/>' +
    '<path d="M8.2 10.5V7.8a3.8 3.8 0 0 1 7.6 0v2.7"/></svg>',
  unlock:
    '<svg viewBox="0 0 24 24" aria-hidden="true">' +
    '<rect x="5" y="10.5" width="14" height="9.5" rx="1.6"/>' +
    '<path d="M8.2 10.5V7.8a3.8 3.8 0 0 1 7.2-1.6"/></svg>',
};

function iconButton({ icon, label, disabled = false, className = "", onClick }) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = `icon-btn icon-${icon}${className ? ` ${className}` : ""}`;
  button.innerHTML = ICONS[icon];
  button.dataset.tip = label; // Hover-Text (eigener Tooltip, kein natives title)
  button.setAttribute("aria-label", label);
  if (disabled) {
    // nicht "disabled" setzen, damit der Hover-Text auch dann erscheint
    button.classList.add("is-disabled");
    button.setAttribute("aria-disabled", "true");
  } else {
    button.addEventListener("click", onClick);
  }
  return button;
}

/* Tooltip fuer die Aktions-Icons (nicht abschneidbar, folgt dem Mauszeiger) */

let tooltipEl = null;

function tooltip() {
  if (!tooltipEl) {
    tooltipEl = document.createElement("div");
    tooltipEl.className = "icon-tooltip";
    tooltipEl.setAttribute("role", "tooltip");
    tooltipEl.hidden = true;
    document.body.appendChild(tooltipEl);
  }
  return tooltipEl;
}

function showTooltip(target) {
  const text = target.dataset ? target.dataset.tip : null;
  if (!text) return;
  const box = tooltip();
  box.textContent = text;
  box.hidden = false;
  const rect = target.getBoundingClientRect();
  const boxRect = box.getBoundingClientRect();
  let top = rect.top - boxRect.height - 8;
  if (top < 4) top = rect.bottom + 8;
  let left = rect.right - boxRect.width;
  if (left < 4) left = 4;
  box.style.top = `${Math.round(top)}px`;
  box.style.left = `${Math.round(left)}px`;
}

function hideTooltip() {
  if (tooltipEl) tooltipEl.hidden = true;
}

function initTooltips() {
  document.addEventListener("mouseover", (event) => {
    const target = event.target.closest("[data-tip]");
    if (target) showTooltip(target);
  });
  document.addEventListener("mouseout", (event) => {
    if (event.target.closest("[data-tip]")) hideTooltip();
  });
  document.addEventListener("focusin", (event) => {
    const target = event.target.closest("[data-tip]");
    if (target) showTooltip(target);
  });
  document.addEventListener("focusout", hideTooltip);
  window.addEventListener("scroll", hideTooltip, true);
}

/* --------------------------------------------------------------- Messungen */

function setMeasurementDefaults() {
  const form = el("measurement-form");
  form.elements.namedItem("zeitpunkt").value = toDateTimeInput(new Date());
}

function resetMeasurementForm() {
  state.editingMeasurement = null;
  const form = el("measurement-form");
  form.reset();
  setMeasurementDefaults();
  el("input-title").textContent = "Neue Messung";
  el("btn-measurement-submit").textContent = "Messung speichern";
  el("measurement-error").hidden = true;
  stufeChip(null);
}

function updateStufePreview() {
  const form = el("measurement-form");
  const sysValue = Number(form.elements.namedItem("sys").value);
  const diaValue = Number(form.elements.namedItem("dia").value);
  if (!sysValue || !diaValue || sysValue <= diaValue) {
    stufeChip(null);
    return;
  }
  stufeChip(stufeFuer(sysValue, diaValue));
}

function editMeasurement(measurement) {
  const form = el("measurement-form");
  state.editingMeasurement = measurement.id;
  form.elements.namedItem("sys").value = measurement.sys;
  form.elements.namedItem("dia").value = measurement.dia;
  form.elements.namedItem("puls").value = measurement.puls ?? "";
  form.elements.namedItem("beschwerden").value = measurement.beschwerden || "";
  form.elements.namedItem("zeitpunkt").value = toDateTimeInput(new Date(measurement.zeitpunkt));
  el("input-title").textContent = `Messung vom ${fmtDate(measurement.zeitpunkt)} bearbeiten`;
  el("btn-measurement-submit").textContent = "Änderung speichern";
  updateStufePreview();
  openMeasurementDialog();
}

async function saveMeasurement(event) {
  event.preventDefault();
  const errorBox = el("measurement-error");
  const form = el("measurement-form");
  const sysValue = Number(form.elements.namedItem("sys").value);
  const diaValue = Number(form.elements.namedItem("dia").value);
  const pulsRaw = form.elements.namedItem("puls").value;
  const medikament = form.elements.namedItem("medikament").value.trim();
  const anzahlRaw = form.elements.namedItem("anzahl").value;
  const typ = form.elements.namedItem("typ").value.trim();
  const zeitpunktRaw = form.elements.namedItem("zeitpunkt").value;

  const payload = {
    sys: sysValue,
    dia: diaValue,
    puls: pulsRaw ? Number(pulsRaw) : null,
    beschwerden: form.elements.namedItem("beschwerden").value.trim() || null,
    zeitpunkt: new Date(zeitpunktRaw).toISOString(),
  };

  if (!state.personId) {
    errorBox.textContent = "Bitte zuerst eine Person anlegen oder auswählen.";
    errorBox.hidden = false;
    return;
  }

  // Duplikatpruefung: identische Messung (gleiche Minute, gleiche Werte)
  if (!state.editingMeasurement && identicalMeasurement(payload) !== null) {
    const proceed = window.confirm(
      "Für diesen Zeitpunkt gibt es bereits eine identische Messung (gleiche Werte).\n\n" +
        "Trotzdem als zusätzlichen Datensatz speichern?"
    );
    if (!proceed) {
      errorBox.textContent =
        "Nicht gespeichert: identische Messung ist bereits vorhanden (Original bleibt erhalten).";
      errorBox.hidden = false;
      return;
    }
  }

  try {
    let savedId = state.editingMeasurement;
    if (state.editingMeasurement) {
      await api(`/api/measurements/${state.editingMeasurement}`, { method: "PUT", body: payload });
    } else {
      const created = await api(`/api/persons/${state.personId}/measurements`, {
        method: "POST",
        body: payload,
      });
      savedId = created.id;
      if (medikament) {
        await api(`/api/measurements/${created.id}/intakes`, {
          method: "POST",
          body: {
            medikament,
            anzahl: anzahlRaw ? Number(anzahlRaw) : null,
            typ: typ || null,
          },
        });
      }
    }
    closeMeasurementDialog();
    resetMeasurementForm();
    await loadData();
    flashMeasurementSaved(savedId);
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
}

function minuteKey(iso) {
  return iso ? String(iso).slice(0, 16) : "";
}

function identicalMeasurement(payload) {
  const key = minuteKey(payload.zeitpunkt);
  return (
    state.measurements.find(
      (entry) =>
        minuteKey(entry.zeitpunkt) === key &&
        entry.sys === payload.sys &&
        entry.dia === payload.dia
    ) || null
  );
}

function flashMeasurementSaved(measurementId) {
  const saved = state.measurements.find((entry) => entry.id === measurementId);
  if (!saved) {
    flash("Messung gespeichert (außerhalb des gewählten Zeitraums).", true);
    return;
  }
  const gleicheMinute = state.measurements.filter(
    (entry) => minuteKey(entry.zeitpunkt) === minuteKey(saved.zeitpunkt)
  );
  const identisch = gleicheMinute.filter(
    (entry) => entry.id !== saved.id && entry.sys === saved.sys && entry.dia === saved.dia
  );
  if (identisch.length) {
    flash(
      "Achtung: Eine identische Messung (gleicher Zeitpunkt und gleiche Werte) ist bereits " +
        "vorhanden – bitte einen der Datensätze löschen."
    );
    return;
  }
  if (saved.conflict === "conflict") {
    flash(
      "Achtung: Für diesen Zeitpunkt existiert bereits eine Messung mit anderen Werten " +
        "(Konflikt) – bitte einen der Datensätze bearbeiten oder löschen."
    );
    return;
  }
  flash("Messung gespeichert.", true);
}

async function toggleMeasurementLock(measurement) {
  const locked = measurement.nv === 1;
  try {
    await api(`/api/measurements/${measurement.id}/lock`, {
      method: "PUT",
      body: { nv: locked ? 0 : 1 },
    });
    await loadData();
    flash(
      locked
        ? "Messwert freigegeben – zählt wieder in der Statistik mit."
        : "Messwert gesperrt – wird in der Statistik nicht mehr berücksichtigt.",
      true
    );
  } catch (error) {
    flash(error.message);
  }
}

async function deleteMeasurement(measurement) {
  if (!window.confirm(`Messung vom ${fmtDate(measurement.zeitpunkt)} ${fmtTime(measurement.zeitpunkt)} löschen?`)) {
    return;
  }
  try {
    await api(`/api/measurements/${measurement.id}`, { method: "DELETE" });
    await loadData();
    flash("Messung gelöscht.", true);
  } catch (error) {
    flash(error.message);
  }
}

function renderMeasurements(measurements) {
  state.measurements = measurements;
  const body = el("measurements-table").querySelector("tbody");
  body.innerHTML = "";
  const konflikte = measurements.filter((entry) => entry.conflict === "conflict").length;
  const doppelte = measurements.filter((entry) => entry.conflict === "duplicate").length;
  const gesperrte = measurements.filter((entry) => entry.nv === 1).length;
  const zaehler = [`${measurements.length} Messung(en) im Zeitraum`];
  if (konflikte) zaehler.push(`${konflikte} Konflikt(e)`);
  if (doppelte) zaehler.push(`${doppelte} doppelt`);
  if (gesperrte) zaehler.push(`${gesperrte} gesperrt (nicht in der Statistik)`);
  el("measurements-count").textContent = zaehler.join(" · ");

  if (!measurements.length) {
    const row = document.createElement("tr");
    row.className = "empty-row";
    const cell = document.createElement("td");
    cell.colSpan = 8;
    cell.textContent = "Keine Messwerte im gewählten Zeitraum.";
    row.appendChild(cell);
    body.appendChild(row);
    return;
  }

  measurements.forEach((measurement) => {
    const row = document.createElement("tr");
    if (measurement.conflict === "conflict") row.classList.add("row-conflict");
    if (measurement.conflict === "duplicate") row.classList.add("row-duplicate");
    if (measurement.nv === 1) row.classList.add("row-locked");
    const stufe = stufeFuer(measurement.sys, measurement.dia);

    const addCell = (text, className = "") => {
      const cell = document.createElement("td");
      cell.textContent = text;
      if (className) cell.className = className;
      row.appendChild(cell);
      return cell;
    };

    addCell(fmtDate(measurement.zeitpunkt));
    addCell(fmtTime(measurement.zeitpunkt));
    addCell(num(measurement.sys), "num");
    addCell(num(measurement.dia), "num");
    addCell(measurement.puls ? num(measurement.puls) : "–", "num");

    const stufeCell = addCell(stufe ? stufe.label : "–");
    if (stufe) {
      const dot = document.createElement("span");
      dot.className = "stufe-chip";
      dot.style.background = stufe.color;
      dot.textContent = stufe.label;
      stufeCell.textContent = "";
      stufeCell.appendChild(dot);
    }
    if (measurement.nv === 1) {
      const badge = document.createElement("span");
      badge.className = "status-badge status-locked";
      badge.textContent = "gesperrt";
      badge.title = "Wird in der Statistik nicht berücksichtigt";
      stufeCell.appendChild(badge);
    }
    if (measurement.conflict) {
      const badge = document.createElement("span");
      badge.className = `status-badge status-${measurement.conflict}`;
      badge.textContent = measurement.conflict === "conflict" ? "Konflikt" : "doppelt";
      badge.title =
        measurement.conflict === "conflict"
          ? "Gleicher Zeitpunkt, andere Werte – bitte einen der Datensätze löschen"
          : "Gleicher Zeitpunkt und gleiche Werte – bitte einen Datensatz löschen";
      stufeCell.appendChild(badge);
    }

    addCell(measurement.beschwerden || "", "wrap");

    const actionCell = document.createElement("td");
    actionCell.className = "actions";
    const gesperrt = measurement.nv === 1;
    const frist = `${fmtDate(measurement.editable_until)} ${fmtTime(measurement.editable_until)}`;
    const fristHinweis = ` – nur innerhalb von 24 h nach der Erfassung möglich (Frist endete ${frist})`;

    actionCell.appendChild(
      iconButton({
        icon: "edit",
        label: measurement.editable
          ? "Messwert bearbeiten"
          : `Bearbeiten nicht möglich${fristHinweis}`,
        disabled: !measurement.editable,
        onClick: () => editMeasurement(measurement),
      })
    );
    actionCell.appendChild(
      iconButton({
        icon: "delete",
        label: measurement.editable
          ? "Messwert löschen"
          : `Löschen nicht möglich${fristHinweis}`,
        disabled: !measurement.editable,
        className: "is-danger",
        onClick: () => deleteMeasurement(measurement),
      })
    );
    actionCell.appendChild(
      iconButton({
        icon: gesperrt ? "unlock" : "lock",
        label: gesperrt
          ? "Für die Statistik freigeben (Messwert zählt wieder mit)"
          : "Für die Statistik sperren (Messwert wird nicht berücksichtigt)",
        className: gesperrt ? "is-locked" : "",
        onClick: () => toggleMeasurementLock(measurement),
      })
    );
    row.appendChild(actionCell);
    body.appendChild(row);
  });
}

/* --------------------------------------------------------------- Statistik */

function kpi(label, values, unit, digits = 1) {
  const box = document.createElement("div");
  box.className = "kpi";
  const labelEl = document.createElement("div");
  labelEl.className = "kpi-label";
  labelEl.textContent = label;
  box.appendChild(labelEl);

  const valueEl = document.createElement("div");
  valueEl.className = "kpi-value";
  valueEl.textContent = values.count ? num(values.mean, digits) : "–";
  const unitEl = document.createElement("span");
  unitEl.className = "kpi-unit";
  unitEl.textContent = ` ${unit}`;
  valueEl.appendChild(unitEl);
  box.appendChild(valueEl);

  const detailEl = document.createElement("div");
  detailEl.className = "kpi-detail";
  if (!values.count) {
    detailEl.textContent = "keine Werte";
  } else if (digits === 0) {
    detailEl.textContent = "im gewählten Zeitraum";
  } else {
    detailEl.textContent = `min ${num(values.min)} · max ${num(values.max)} · n=${values.count}`;
  }
  box.appendChild(detailEl);
  return box;
}

function renderStats(summary, breakdown) {
  const kpiRow = el("kpi-row");
  kpiRow.innerHTML = "";
  kpiRow.appendChild(kpi("Systolisch", summary.sys, "mmHg"));
  kpiRow.appendChild(kpi("Diastolisch", summary.dia, "mmHg"));
  kpiRow.appendChild(kpi("Puls", summary.puls, "1/min"));
  kpiRow.appendChild(kpi("Messungen", { count: summary.count, mean: summary.count }, "Stück", 0));

  const rangeText = [
    `${fmtDate(summary.from)} – ${fmtDate(summary.to)}`,
    `${summary.count} Messung(en)`,
  ];
  if (summary.stufe) {
    rangeText.push(`Bereich: ${summary.stufe.label}`);
  }
  el("stats-range").textContent = rangeText.join(" · ");

  const body = el("stufen-table").querySelector("tbody");
  body.innerHTML = "";
  // Anzeige von oben (sehr hoch) nach unten (sehr niedrig)
  [...breakdown.stufen].reverse().forEach((entry) => {
    const row = document.createElement("tr");
    if (!entry.count) row.className = "is-zero";
    const cells = [
      entry.label,
      num(entry.count),
      `${num(entry.share, 1)} %`,
      entry.count ? num(entry.sys.min) : "–",
      entry.count ? num(entry.sys.mean, 1) : "–",
      entry.count ? num(entry.sys.max) : "–",
      entry.count ? num(entry.dia.min) : "–",
      entry.count ? num(entry.dia.mean, 1) : "–",
      entry.count ? num(entry.dia.max) : "–",
      entry.count ? num(entry.puls.mean, 1) : "–",
    ];
    cells.forEach((value, index) => {
      const cell = document.createElement("td");
      cell.textContent = value;
      if (index > 0) cell.className = "num";
      if (index === 0) {
        const dot = document.createElement("span");
        dot.style.display = "inline-block";
        dot.style.width = "8px";
        dot.style.height = "8px";
        dot.style.borderRadius = "50%";
        dot.style.marginRight = "8px";
        dot.style.background = entry.color;
        cell.textContent = "";
        cell.append(dot, document.createTextNode(entry.label));
      }
      row.appendChild(cell);
    });
    body.appendChild(row);
  });

  if (!breakdown.stufen.some((entry) => entry.count)) {
    const row = document.createElement("tr");
    row.className = "empty-row";
    const cell = document.createElement("td");
    cell.colSpan = 9;
    cell.textContent = "Keine Messwerte im gewählten Zeitraum.";
    row.appendChild(cell);
    body.appendChild(row);
  }
}

/* ----------------------------------------------------------------- Diagramm */

const SVG_NS = "http://www.w3.org/2000/svg";

function buildChartSvg(points, config) {
  const width = 900;
  const height = config.height;
  const padLeft = 54;
  const padRight = 26;
  const padTop = 18;
  const padBottom = 44;
  const plotWidth = width - padLeft - padRight;
  const plotHeight = height - padTop - padBottom;

  const times = points.map((point) => new Date(point.zeitpunkt).getTime());
  const values = [];
  points.forEach((point) => {
    config.series.forEach((entry) => {
      const value = point[entry.key];
      if (value !== null && value !== undefined) values.push(value);
    });
  });
  if (!values.length) return null;

  let low = Math.floor((Math.min(...values) - 5) / 10) * 10;
  let high = Math.ceil((Math.max(...values) + 5) / 10) * 10;
  if (high - low < 40) high = low + 40;
  const step = high - low <= 120 ? 20 : 40;

  const timeMin = Math.min(...times);
  const timeMax = Math.max(...times);
  const span = timeMax - timeMin;
  const x = (time) =>
    span === 0 ? padLeft + plotWidth / 2 : padLeft + ((time - timeMin) / span) * plotWidth;
  const y = (value) => padTop + plotHeight - ((value - low) / (high - low)) * plotHeight;

  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", config.ariaLabel);

  const make = (name, attrs, text = null) => {
    const node = document.createElementNS(SVG_NS, name);
    Object.entries(attrs).forEach(([key, value]) => node.setAttribute(key, value));
    if (text !== null) node.textContent = text;
    svg.appendChild(node);
    return node;
  };

  make("rect", {
    x: padLeft,
    y: padTop,
    width: plotWidth,
    height: plotHeight,
    fill: "#fcfcfd",
    stroke: "#dcdfe4",
    "stroke-width": 1,
  });

  // Tagesgrenzen (00:00 Ortszeit) als sehr dünne senkrechte Linien
  const firstDay = new Date(timeMin);
  firstDay.setHours(0, 0, 0, 0);
  for (let day = new Date(firstDay); day.getTime() <= timeMax; day.setDate(day.getDate() + 1)) {
    const moment = day.getTime();
    if (moment < timeMin) continue;
    make("line", {
      x1: x(moment),
      y1: padTop,
      x2: x(moment),
      y2: padTop + plotHeight,
      stroke: "#e6e9ee",
      "stroke-width": 1,
    });
  }

  for (let value = low; value <= high; value += step) {
    const lineY = y(value);
    make("line", {
      x1: padLeft,
      y1: lineY,
      x2: padLeft + plotWidth,
      y2: lineY,
      stroke: "#e6e8ec",
      "stroke-width": 1,
    });
    make(
      "text",
      {
        x: padLeft - 10,
        y: lineY + 4,
        "text-anchor": "end",
        "font-size": 11,
        fill: "#6e737a",
      },
      String(value)
    );
  }

  const spanDays = span / 86400000;
  const tickCount = 5;
  for (let index = 0; index < tickCount; index += 1) {
    const ratio = index / (tickCount - 1);
    const moment = span === 0 ? timeMin : timeMin + span * ratio;
    const label =
      spanDays < 3
        ? new Date(moment).toLocaleString("de-DE", {
            day: "2-digit",
            month: "2-digit",
            hour: "2-digit",
            minute: "2-digit",
          })
        : new Date(moment).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit" });
    make(
      "text",
      {
        x: span === 0 ? padLeft + plotWidth / 2 : padLeft + plotWidth * ratio,
        y: padTop + plotHeight + 18,
        "text-anchor": span === 0 ? "middle" : index === 0 ? "start" : index === tickCount - 1 ? "end" : "middle",
        "font-size": 11,
        fill: "#6e737a",
      },
      label
    );
  }

  make(
    "text",
    { x: padLeft + plotWidth - 6, y: padTop + 14, "text-anchor": "end", "font-size": 11, fill: "#a3a8b0" },
    config.unit
  );

  // Durchschnittslinien (gestrichelt)
  config.series.forEach((entry) => {
    const mean = config.means ? config.means[entry.key] : null;
    if (mean === null || mean === undefined) return;
    const meanY = y(mean);
    make("line", {
      x1: padLeft,
      y1: meanY,
      x2: padLeft + plotWidth,
      y2: meanY,
      stroke: entry.color,
      "stroke-width": 1.2,
      "stroke-dasharray": "6 4",
      opacity: 0.8,
    });
  });

  config.series.forEach((entry) => {
    const coordinates = points
      .filter((point) => point[entry.key] !== null && point[entry.key] !== undefined)
      .map((point) => `${x(new Date(point.zeitpunkt).getTime())},${y(point[entry.key])}`);
    if (coordinates.length > 1) {
      make("polyline", {
        points: coordinates.join(" "),
        fill: "none",
        stroke: entry.color,
        "stroke-width": 2,
        "stroke-linejoin": "round",
      });
    }
    points.forEach((point) => {
      if (point[entry.key] === null || point[entry.key] === undefined) return;
      const circle = make("circle", {
        cx: x(new Date(point.zeitpunkt).getTime()),
        cy: y(point[entry.key]),
        r: 3.2,
        fill: entry.color,
      });
      const title = document.createElementNS(SVG_NS, "title");
      title.textContent = `${entry.label} ${point[entry.key]} – ${fmtDate(point.zeitpunkt)} ${fmtTime(point.zeitpunkt)}`;
      circle.appendChild(title);
    });
  });

  config.series.forEach((entry, index) => {
    const mean = config.means ? config.means[entry.key] : null;
    const legendLabel = mean === null || mean === undefined
      ? entry.label
      : `${entry.label} Ø ${num(mean, 1)}`;
    const originX = padLeft + 4 + index * 150;
    const originY = padTop + 14;
    make("rect", { x: originX, y: originY - 7, width: 10, height: 3, fill: entry.color });
    make("text", { x: originX + 16, y: originY, "font-size": 11, fill: "#202124" }, legendLabel);
  });

  return svg;
}

function chartBlock(title, svg) {
  const block = document.createElement("div");
  block.className = "chart-block";
  const heading = document.createElement("h3");
  heading.textContent = title;
  block.append(heading, svg);
  return block;
}

function renderChart(series) {
  const wrap = el("chart-wrap");
  wrap.innerHTML = "";
  const points = (series && series.points) || [];

  if (!points.length) {
    const empty = document.createElement("div");
    empty.className = "chart-empty";
    empty.textContent = "Keine Messwerte im gewählten Zeitraum.";
    wrap.appendChild(empty);
    return;
  }

  const druck = buildChartSvg(points, {
    height: 340,
    unit: "mmHg",
    ariaLabel: "Verlauf von systolischem und diastolischem Blutdruck",
    series: [
      { key: "sys", color: "#c62828", label: "Systolisch" },
      { key: "dia", color: "#194eb0", label: "Diastolisch" },
    ],
    means: { sys: series.mean_sys, dia: series.mean_dia },
  });
  if (druck) wrap.appendChild(chartBlock("Blutdruck (mmHg)", druck));

  const hasPuls = points.some((point) => point.puls !== null && point.puls !== undefined);
  if (hasPuls) {
    const puls = buildChartSvg(points, {
      height: 260,
      unit: "1/min",
      ariaLabel: "Verlauf des Pulses",
      series: [{ key: "puls", color: "#1e7a45", label: "Puls" }],
      means: { puls: series.mean_puls },
    });
    if (puls) wrap.appendChild(chartBlock("Puls (1/min)", puls));
  }
}

/* --------------------------------------------------------------- Laden/PDF */

async function loadMeasurements() {
  if (!state.personId) {
    renderMeasurements([]);
    return;
  }
  const params = new URLSearchParams();
  const from = localDateToIso(state.from, false);
  const to = localDateToIso(state.to, true);
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  const measurements = await api(`/api/persons/${state.personId}/measurements?${params.toString()}`);
  renderMeasurements(measurements);
}

async function loadStats() {
  if (!state.personId) {
    renderStats(
      { from: new Date().toISOString(), to: new Date().toISOString(), count: 0, sys: { count: 0 }, dia: { count: 0 }, puls: { count: 0 }, stufe: null },
      { stufen: state.stufen.map((stufe) => ({ ...stufe, count: 0, share: 0 })) }
    );
    renderChart({ points: [] });
    return;
  }
  const params = new URLSearchParams();
  const from = localDateToIso(state.from, false);
  const to = localDateToIso(state.to, true);
  if (from) params.set("from", from);
  if (to) params.set("to", to);

  const [summary, breakdown, series] = await Promise.all([
    api(`/api/persons/${state.personId}/analysis/summary?${params.toString()}`),
    api(`/api/persons/${state.personId}/analysis/by-stufe?${params.toString()}`),
    api(`/api/persons/${state.personId}/analysis/timeseries?${params.toString()}`),
  ]);
  renderStats(summary, breakdown);
  renderChart(series);
}

async function loadData() {
  hideFlash();
  setBusy(true);
  try {
    await Promise.all([loadMeasurements(), loadStats()]);
    const person = currentPerson();
    setStatus(
      person
        ? `Verbunden · ${person.vorname} ${person.nachname}`.trim()
        : "Verbunden · keine Person angelegt"
    );
  } catch (error) {
    flash(error.message);
    setStatus("Fehler beim Laden der Daten");
  } finally {
    setBusy(false);
  }
}

function pdfUrl() {
  const parts = [];
  if (el("pdf-values").checked) parts.push("values");
  if (el("pdf-stats").checked) parts.push("stats");
  if (el("pdf-chart").checked) parts.push("chart");
  return parts;
}

function updatePdfState() {
  const parts = pdfUrl();
  const hint = el("pdf-hint");
  el("btn-pdf").disabled = !state.personId || !parts.length;
  if (!state.personId) {
    hint.textContent = "Bitte zuerst eine Person auswählen.";
  } else if (!parts.length) {
    hint.textContent = "Mindestens eine Ausgabe auswählen.";
  } else {
    hint.textContent = `Enthält: ${parts
      .map((part) => ({ values: "Einzelwerte", stats: "Statistik", chart: "Grafik" })[part])
      .join(", ")}`;
  }
}

function downloadPdf() {
  const parts = pdfUrl();
  if (!state.personId || !parts.length) return;
  const params = new URLSearchParams();
  params.set("parts", parts.join(","));
  const from = localDateToIso(state.from, false);
  const to = localDateToIso(state.to, true);
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  window.location.href = `/api/persons/${state.personId}/report.pdf?${params.toString()}`;
}

function xlsParts() {
  const parts = [];
  if (el("xls-values").checked) parts.push("values");
  if (el("xls-stats").checked) parts.push("stats");
  return parts;
}

function updateXlsState() {
  const parts = xlsParts();
  el("btn-xlsx").disabled = !state.personId || !parts.length;
  if (!state.personId) {
    el("xls-hint").textContent = "Bitte zuerst eine Person auswählen.";
  } else if (!parts.length) {
    el("xls-hint").textContent = "Mindestens ein Blatt auswählen.";
  } else {
    el("xls-hint").textContent = `Enthält: ${parts
      .map((part) => ({ values: "Blatt „Messwerte“", stats: "Blatt „Statistik“" })[part])
      .join(" + ")}`;
  }
}

function downloadXlsx() {
  const parts = xlsParts();
  if (!state.personId || !parts.length) return;
  const params = new URLSearchParams();
  params.set("parts", parts.join(","));
  const from = localDateToIso(state.from, false);
  const to = localDateToIso(state.to, true);
  if (from) params.set("from", from);
  if (to) params.set("to", to);
  window.location.href = `/api/persons/${state.personId}/measurements/export.xlsx?${params.toString()}`;
}

/* --------------------------------------------------- Zeitraum-Schnellauswahl */

function setActiveQuick(target) {
  el("quick-range")
    .querySelectorAll(".chip")
    .forEach((chip) => chip.classList.toggle("is-active", chip === target));
}

function applyQuickRange(button) {
  if (button.dataset.free === "1") {
    setActiveQuick(button);
    el("range-from").focus();
    return;
  }
  const days = Number(button.dataset.days || 0);
  const months = Number(button.dataset.months || 0);
  const to = new Date();
  const from = new Date();
  if (days) from.setDate(from.getDate() - (days - 1));
  if (months) from.setMonth(from.getMonth() - months);
  el("range-from").value = toDateInput(from);
  el("range-to").value = toDateInput(to);
  setActiveQuick(button);
  applyRange();
}

/* --------------------------------------------------------- Import (Vorschau) */

const importState = { file: null, lastPreview: null };

function importFormData() {
  if (!importState.file) return null;
  const data = new FormData();
  data.append("file", importState.file, importState.file.name);
  const separator = el("import-separator").value;
  if (separator && separator !== "auto") data.append("separator", separator);
  const encoding = el("import-encoding").value;
  if (encoding && encoding !== "auto") data.append("encoding", encoding);
  const mapping = {};
  const sysColumn = el("import-col-sys").value.trim();
  const diaColumn = el("import-col-dia").value.trim();
  if (sysColumn) mapping.sys = sysColumn;
  if (diaColumn) mapping.dia = diaColumn;
  if (Object.keys(mapping).length) data.append("columns", JSON.stringify(mapping));
  return data;
}

function showImportError(message) {
  const box = el("import-error");
  box.textContent = message;
  box.hidden = !message;
}

function importStatusLabel(status, kind) {
  if (status === "new") return kind === "intake" ? "neue Einnahme" : "neu";
  if (status === "duplicate") return "Duplikat";
  if (status === "conflict") return "Konflikt";
  return "Fehler";
}

function importRowDetail(entry) {
  if (!entry.data) return "";
  if (entry.kind === "intake") {
    const parts = [entry.data.medikament];
    if (entry.data.anzahl !== null && entry.data.anzahl !== undefined) parts.push(`Anzahl ${num(entry.data.anzahl, 1)}`);
    if (entry.data.typ) parts.push(entry.data.typ);
    return parts.join(" · ");
  }
  const parts = [`${entry.data.sys}/${entry.data.dia}`];
  if (entry.data.puls) parts.push(`Puls ${entry.data.puls}`);
  if (entry.data.beschwerden) parts.push(entry.data.beschwerden);
  return parts.join(" · ");
}

function renderImportPreview(data) {
  const body = el("import-table").querySelector("tbody");
  body.innerHTML = "";
  const summary = data.summary;
  const hinweise = [];
  if (data.meta && data.meta.export_file) {
    hinweise.push("Datei stammt aus einem Export dieser App – identische Messungen bleiben unverändert (Original behalten)");
  }
  el("import-summary").textContent =
    `${summary.total} Zeile(n): ${summary.new} neu · ${summary.duplicate} Duplikat(e) · ` +
    `${summary.conflict} Konflikt(e) · ${summary.error} Fehler` +
    (hinweise.length ? ` — ${hinweise.join(" · ")}` : "");

  data.rows.forEach((entry) => {
    const row = document.createElement("tr");
    if (entry.status === "error") row.className = "row-error";
    if (entry.status === "conflict") row.className = "row-conflict";

    const rowCell = document.createElement("td");
    rowCell.textContent = entry.row;
    row.appendChild(rowCell);

    const statusCell = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = `status-badge status-${entry.status}`;
    badge.textContent = importStatusLabel(entry.status, entry.kind);
    statusCell.appendChild(badge);
    row.appendChild(statusCell);

    const dateCell = document.createElement("td");
    const zeitpunkt = entry.data && entry.data.zeitpunkt;
    dateCell.textContent = zeitpunkt ? `${fmtDate(`${zeitpunkt.replace(" ", "T")}Z`)} ${fmtTime(`${zeitpunkt.replace(" ", "T")}Z`)}` : "–";
    row.appendChild(dateCell);

    const dataCell = document.createElement("td");
    dataCell.className = "wrap";
    dataCell.textContent = importRowDetail(entry);
    row.appendChild(dataCell);

    const hintCell = document.createElement("td");
    hintCell.className = "wrap";
    if (entry.error) {
      hintCell.textContent = entry.error;
    } else if (entry.status === "duplicate") {
      hintCell.textContent = entry.duplicate_in_file
        ? "identisch mit einer anderen Zeile dieser Datei – wird übersprungen"
        : `gleich wie Messwert #${entry.duplicate_of} – Original bleibt erhalten`;
    } else if (entry.status === "conflict") {
      hintCell.textContent = `gleicher Zeitpunkt wie #${entry.duplicate_of} – wird zusätzlich angelegt`;
    }
    row.appendChild(hintCell);
    body.appendChild(row);
  });

  el("import-preview").hidden = false;
}

async function previewImport() {
  const file = el("import-file").files[0];
  showImportError("");
  el("import-result").hidden = true;
  if (!state.personId) {
    showImportError("Bitte zuerst eine Person auswählen.");
    return;
  }
  if (!file) {
    showImportError("Bitte eine Excel- oder CSV-Datei auswählen.");
    return;
  }
  importState.file = file;
  const data = importFormData();
  try {
    const response = await fetch(
      `/api/persons/${state.personId}/measurements/import/preview`,
      { method: "POST", body: data }
    );
    const preview = await response.json();
    if (!response.ok) {
      showImportError(preview.error || `Fehler ${response.status}`);
      return;
    }
    if (!preview.ok) {
      el("import-manual-hint").textContent = preview.message || "Format nicht erkannt.";
      el("import-manual").hidden = false;
      el("import-preview").hidden = true;
      showImportError("");
      return;
    }
    importState.lastPreview = preview;
    const meta = preview.meta || {};
    if (meta.format === "csv") {
      el("import-manual-hint").textContent =
        `Erkannt: CSV, Trenner „${meta.separator === "\t" ? "Tab" : meta.separator}“, ` +
        `Kodierung ${meta.encoding}${meta.decimal_comma ? ", Dezimalkomma erlaubt" : ""}.`;
      el("import-manual").hidden = false;
    } else {
      el("import-manual").hidden = true;
    }
    renderImportPreview(preview);
  } catch (error) {
    showImportError(`Vorschau fehlgeschlagen: ${error.message}`);
  }
}

async function runImport() {
  if (!state.personId || !importState.file) return;
  const modeInput = document.querySelector('input[name="import-mode"]:checked');
  const data = importFormData();
  data.append("mode", modeInput ? modeInput.value : "keep");
  const resultBox = el("import-result");
  resultBox.hidden = true;
  try {
    const response = await fetch(
      `/api/persons/${state.personId}/measurements/import`,
      { method: "POST", body: data }
    );
    const result = await response.json();
    if (!response.ok && !result.skipped) {
      showImportError(result.error || `Fehler ${response.status}`);
      return;
    }
    const skipped = result.skipped ? result.skipped.length : 0;
    resultBox.textContent =
      `${result.imported} neu angelegt · ${result.updated} aktualisiert · ` +
      `${result.intakes} Einnahme(n) · ${skipped} übersprungen`;
    resultBox.hidden = false;
    resultBox.classList.toggle("ok-text", response.ok);
    await loadData();
    await previewImport();
  } catch (error) {
    showImportError(`Import fehlgeschlagen: ${error.message}`);
  }
}

async function onPersonChanged() {
  const person = currentPerson();
  const hasPerson = Boolean(person);
  el("person-form").hidden = true;
  el("btn-person-edit").disabled = !hasPerson;
  el("btn-person-delete").disabled = !hasPerson;
  el("btn-measurement-new").disabled = !hasPerson;
  closeMeasurementDialog();
  el("measurement-form").querySelectorAll("input, textarea, button[type=submit]").forEach((input) => {
    input.disabled = !hasPerson;
  });
  if (!hasPerson) {
    resetMeasurementForm();
    state.editingMeasurement = null;
  } else if (!state.editingMeasurement) {
    resetMeasurementForm();
  }
  updatePdfState();
  updateXlsState();
  el("import-manual").hidden = true;
  el("import-preview").hidden = true;
  el("import-file").disabled = !hasPerson;
  await loadData();
}

/* ------------------------------------------------------------------ Aufbau */

function applyRange() {
  const from = el("range-from").value;
  const to = el("range-to").value;
  if (from && to && from > to) {
    flash("Der Zeitraum ist ungültig: „von“ liegt nach „bis“.");
    return;
  }
  state.from = from;
  state.to = to;
  el("range-hint").textContent = from && to ? "" : "Ohne Grenzen: letzte 4 Wochen";
  updatePdfState();
  loadData();
}

async function init() {
  const today = new Date();
  const monthAgo = new Date();
  monthAgo.setDate(today.getDate() - 27);
  setActiveQuick(el("quick-range").querySelector('[data-days="28"]'));
  el("range-from").value = toDateInput(monthAgo);
  el("range-to").value = toDateInput(today);
  state.from = el("range-from").value;
  state.to = el("range-to").value;
  setMeasurementDefaults();

  try {
    state.stufen = await api("/api/warnstufen");
  } catch (error) {
    state.stufen = [];
  }

  el("measurement-form").addEventListener("submit", saveMeasurement);
  el("measurement-form").elements.namedItem("sys").addEventListener("input", updateStufePreview);
  el("measurement-form").elements.namedItem("dia").addEventListener("input", updateStufePreview);
  el("btn-measurement-cancel").addEventListener("click", () => {
    closeMeasurementDialog();
    resetMeasurementForm();
  });
  el("btn-measurement-close").addEventListener("click", () => {
    closeMeasurementDialog();
    resetMeasurementForm();
  });
  el("btn-measurement-new").addEventListener("click", () => {
    resetMeasurementForm();
    openMeasurementDialog();
  });
  el("btn-measurements-toggle").addEventListener("click", toggleMeasurements);
  initTooltips();

  const dialog = measurementDialog();
  if (dialog) {
    // Klick auf den Hintergrund schliesst das Fenster
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) {
        closeMeasurementDialog();
        resetMeasurementForm();
      }
    });
    dialog.addEventListener("close", () => {
      el("measurement-error").hidden = true;
    });
  }
  setMeasurementsOpen(false);

  el("person-form").addEventListener("submit", savePerson);
  el("btn-person-cancel").addEventListener("click", closePersonForm);
  el("btn-person-new").addEventListener("click", () => openPersonForm(null));
  el("btn-person-edit").addEventListener("click", () => openPersonForm(currentPerson()));
  el("btn-person-delete").addEventListener("click", deletePerson);
  el("person-select").addEventListener("change", async (event) => {
    state.personId = Number(event.target.value) || null;
    renderPersonSummary();
    closePersonForm();
    await onPersonChanged();
  });

  el("btn-range-apply").addEventListener("click", applyRange);
  ["range-from", "range-to"].forEach((id) => {
    el(id).addEventListener("change", () => {
      setActiveQuick(el("quick-range").querySelector('[data-free="1"]'));
      applyRange();
    });
  });
  el("quick-range")
    .querySelectorAll(".chip")
    .forEach((chip) => chip.addEventListener("click", () => applyQuickRange(chip)));

  ["pdf-values", "pdf-stats", "pdf-chart"].forEach((id) => {
    el(id).addEventListener("change", updatePdfState);
  });
  el("btn-pdf").addEventListener("click", downloadPdf);
  ["xls-values", "xls-stats"].forEach((id) => {
    el(id).addEventListener("change", updateXlsState);
  });
  el("btn-xlsx").addEventListener("click", downloadXlsx);
  el("btn-import-preview").addEventListener("click", previewImport);
  el("btn-import-retry").addEventListener("click", previewImport);
  el("btn-import-run").addEventListener("click", runImport);
  el("import-file").addEventListener("change", () => {
    importState.file = el("import-file").files[0] || null;
    importState.lastPreview = null;
    el("import-preview").hidden = true;
    showImportError("");
  });

  try {
    await loadPersons();
    el("footer-db").textContent = "SQLite · lokal";
  } catch (error) {
    flash(`Verbindung fehlgeschlagen: ${error.message}`);
    setStatus("Nicht verbunden");
  }
}

document.addEventListener("DOMContentLoaded", init);
