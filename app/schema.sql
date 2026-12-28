CREATE EXTENSION IF NOT EXISTS pg_trgm;

CREATE TABLE IF NOT EXISTS species (
  id          serial PRIMARY KEY,
  name        text UNIQUE NOT NULL,
  gruppe      text NOT NULL,
  synonyms    text[] NOT NULL DEFAULT '{}',
  traits      jsonb NOT NULL DEFAULT '{}',   -- {merkmal: {typ: [...], mgl: [...]}}
  notes       text NOT NULL DEFAULT '',
  beleg       text NOT NULL DEFAULT '',      -- URL oder leer = nicht gegengeprueft
  edited      boolean NOT NULL DEFAULT false
);

CREATE TABLE IF NOT EXISTS cases (
  id          serial PRIMARY KEY,
  runde       text NOT NULL DEFAULT '',
  title       text NOT NULL,
  vignette    text NOT NULL DEFAULT '',
  traits      jsonb NOT NULL DEFAULT '{}',   -- {merkmal: {values: [...], src: user|text|bild}}
  answer_id   int REFERENCES species(id) ON DELETE SET NULL,
  solution_id int REFERENCES species(id) ON DELETE SET NULL,
  solution_rank int,                          -- Rang der Loesung, als sie eingetragen wurde
  created     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS images (
  id          serial PRIMARY KEY,
  case_id     int REFERENCES cases(id) ON DELETE CASCADE,
  species_id  int REFERENCES species(id) ON DELETE CASCADE,
  origin_case int,                            -- Referenz stammt aus eigenem Fall
  status      text NOT NULL,                  -- fall | offen | referenz | verworfen
  kind        text NOT NULL DEFAULT 'unklar',
  file        text NOT NULL,
  sha256      text NOT NULL,
  caption     text NOT NULL DEFAULT '',
  author      text NOT NULL DEFAULT '',
  license     text NOT NULL DEFAULT '',
  source_url  text NOT NULL DEFAULT '',
  findings    jsonb,
  embedding   real[],
  embed_model text,
  created     timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE images ADD COLUMN IF NOT EXISTS remote text;     -- Bildadresse, verhindert doppelte Downloads
ALTER TABLE images ADD COLUMN IF NOT EXISTS orig text;       -- Datei vor dem Zuschneiden
ALTER TABLE cases ADD COLUMN IF NOT EXISTS text_read text;    -- Modell + Pruefsumme des zuletzt gelesenen Vignettentexts
CREATE INDEX IF NOT EXISTS images_case ON images(case_id);
CREATE INDEX IF NOT EXISTS images_species ON images(species_id, status);
CREATE INDEX IF NOT EXISTS images_sha ON images(sha256);

CREATE TABLE IF NOT EXISTS mycobank (
  mb          text,
  name        text NOT NULL,
  authors     text,
  rank        text,
  year        text,
  status      text,
  current     text,
  synonymy    text,
  link        text
);
CREATE INDEX IF NOT EXISTS mycobank_name ON mycobank (lower(name));
CREATE INDEX IF NOT EXISTS mycobank_current ON mycobank (lower(current));
CREATE INDEX IF NOT EXISTS mycobank_trgm ON mycobank USING gin (name gin_trgm_ops);

CREATE TABLE IF NOT EXISTS settings (key text PRIMARY KEY, value text NOT NULL);

-- Modellvergleich: was ein Modell an einem aufgeloesten Fall abgelesen hat. Raenge werden bei der Anzeige berechnet.
CREATE TABLE IF NOT EXISTS bench (
  case_id     int REFERENCES cases(id) ON DELETE CASCADE,
  model       text NOT NULL,
  input_hash  text NOT NULL,
  traits      jsonb NOT NULL,
  seconds     real NOT NULL,
  fehler      int NOT NULL DEFAULT 0,
  created     timestamptz NOT NULL DEFAULT now(),
  PRIMARY KEY (case_id, model)
);
