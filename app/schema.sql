CREATE TABLE IF NOT EXISTS persons (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    nachname TEXT NOT NULL,
    vorname TEXT NOT NULL,
    geburtsjahr INTEGER,
    hausarzt_name TEXT,
    hausarzt_telefon TEXT,
    hausarzt_email TEXT,
    rezept_email_vorlage TEXT,
    bluetooth_device_id TEXT,
    aktiv INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS medications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    einheit TEXT,
    verordnung TEXT,
    bestand REAL,
    bestand_melde_schwelle REAL,
    aktiv INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS measurements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    zeitpunkt TEXT NOT NULL DEFAULT (datetime('now')),
    sys INTEGER NOT NULL,
    dia INTEGER NOT NULL,
    puls INTEGER,
    beschwerden TEXT,
    aktiv INTEGER NOT NULL DEFAULT 1,
    nv INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS intakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    measurement_id INTEGER NOT NULL REFERENCES measurements(id) ON DELETE CASCADE,
    medikament TEXT NOT NULL,
    anzahl REAL,
    typ TEXT
);

CREATE TABLE IF NOT EXISTS reminders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id INTEGER NOT NULL REFERENCES persons(id) ON DELETE CASCADE,
    typ TEXT NOT NULL CHECK (typ IN ('medikament', 'rezept')),
    uhrzeit TEXT NOT NULL,
    aktiv INTEGER NOT NULL DEFAULT 1,
    letzter_versand TEXT
);

CREATE INDEX IF NOT EXISTS idx_measurements_person_time
    ON measurements(person_id, zeitpunkt);
CREATE INDEX IF NOT EXISTS idx_medications_person
    ON medications(person_id);
CREATE INDEX IF NOT EXISTS idx_intakes_measurement
    ON intakes(measurement_id);
CREATE INDEX IF NOT EXISTS idx_reminders_person
    ON reminders(person_id);
