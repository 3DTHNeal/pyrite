-- A database as Pyrite 0.2.0 made it: its own store.connect(), a few fictional rows, then iterdump().
BEGIN TRANSACTION;
CREATE TABLE briefings (
    id INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    body TEXT NOT NULL
);
INSERT INTO "briefings" VALUES(1,'2026-12-02T10:00:00+00:00','Judged 3 postings.');
CREATE TABLE claude_runs (
    id INTEGER PRIMARY KEY,
    job_id INTEGER REFERENCES jobs (id),
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    ok INTEGER NOT NULL DEFAULT 1,
    seconds REAL DEFAULT 0,
    turns INTEGER,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_usd REAL
);
INSERT INTO "claude_runs" VALUES(1,1,'2026-12-02T10:00:00+00:00','tailor',1,30.0,NULL,NULL,NULL,NULL);
CREATE TABLE events (
    id INTEGER PRIMARY KEY,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    ts TEXT NOT NULL,
    kind TEXT NOT NULL,
    detail TEXT DEFAULT ''
);
INSERT INTO "events" VALUES(1,2,'2026-12-02T10:00:00+00:00','tailor_requested','You asked for this one next');
INSERT INTO "events" VALUES(2,4,'2026-12-02T10:00:00+00:00','applied','');
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY,
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    dedupe_key TEXT,
    company TEXT NOT NULL,
    title TEXT NOT NULL,
    location TEXT DEFAULT '',
    location_kind TEXT DEFAULT '',
    workplace TEXT DEFAULT '',
    url TEXT DEFAULT '',
    description TEXT DEFAULT '',
    comp TEXT DEFAULT '',
    posted_at TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    posting_closed_at TEXT,
    score INTEGER DEFAULT 0,
    score_reasons TEXT DEFAULT '[]',
    track TEXT DEFAULT '',
    flags TEXT DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'new',
    status_changed_at TEXT,
    fit TEXT DEFAULT '',
    fit_reason TEXT DEFAULT '',
    priority INTEGER DEFAULT 0,
    app_folder TEXT DEFAULT '',
    files TEXT DEFAULT '[]',
    check_result TEXT DEFAULT '',
    ready_at TEXT,
    applied_at TEXT,
    response_at TEXT,
    interview_at TEXT,
    offer_at TEXT,
    closed_out_at TEXT,
    next_action TEXT DEFAULT '',
    next_action_date TEXT,
    notes TEXT DEFAULT '',
    first_posted_at TEXT,
    reposts INTEGER DEFAULT 0,
    redates INTEGER DEFAULT 0,
    last_reposted_at TEXT, sent_files TEXT, sent_ack TEXT, offer_terms TEXT,
    UNIQUE (source_key, source_id)
);
INSERT INTO "jobs" VALUES(1,'greenhouse:tern','1',NULL,'Tern Logistics Robotics','Staff Firmware Engineer','','','','','','','2026-11-30','2026-12-01T10:00:00+00:00','2026-12-02T10:00:00+00:00',NULL,0,'[]','','[]','shortlisted',NULL,'','Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason and then som',0,'','[]','',NULL,NULL,NULL,NULL,NULL,NULL,'',NULL,'',NULL,0,0,NULL,NULL,NULL,NULL);
INSERT INTO "jobs" VALUES(2,'manual','m1',NULL,'Quill Robotics','Controls Lead','','','','','','','2026-11-30','2026-12-01T10:00:00+00:00','2026-12-02T10:00:00+00:00',NULL,0,'[]','','[]','new',NULL,'','Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason and then som',1,'','[]','',NULL,NULL,NULL,NULL,NULL,NULL,'',NULL,'',NULL,0,0,NULL,NULL,NULL,NULL);
INSERT INTO "jobs" VALUES(3,'manual','m2',NULL,'Kestrel Controls','Robotics Engineer','','','','','','','2026-11-30','2026-12-01T10:00:00+00:00','2026-12-02T10:00:00+00:00',NULL,0,'[]','','[]','new',NULL,'','Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason and then som',1,'','[]','',NULL,NULL,NULL,NULL,NULL,NULL,'',NULL,'',NULL,0,0,NULL,NULL,NULL,NULL);
INSERT INTO "jobs" VALUES(4,'greenhouse:tern','2',NULL,'Tern Logistics Robotics','Embedded Lead','','','','','','','2026-11-30','2026-12-01T10:00:00+00:00','2026-12-02T10:00:00+00:00',NULL,0,'[]','','[]','applied',NULL,'','Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason Long reason and then som',0,'','[]','',NULL,NULL,NULL,NULL,NULL,NULL,'',NULL,'',NULL,0,0,NULL,NULL,NULL,NULL);
CREATE TABLE listings (
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    job_id INTEGER NOT NULL REFERENCES jobs (id),
    location TEXT DEFAULT '',
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    posted_at TEXT,
    PRIMARY KEY (source_key, source_id)
);
CREATE TABLE mail_alerts (
    id INTEGER PRIMARY KEY,
    message_id TEXT NOT NULL UNIQUE,
    ts TEXT NOT NULL,
    job_id INTEGER REFERENCES jobs (id),
    sender TEXT DEFAULT '',
    subject TEXT DEFAULT '',
    date TEXT,
    reasons TEXT DEFAULT '[]',
    dismissed_at TEXT,
    excerpt TEXT DEFAULT ''
);
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
INSERT INTO "meta" VALUES('scoring_version','4');
CREATE TABLE rejected (
    source_key TEXT NOT NULL,
    source_id TEXT NOT NULL,
    reason TEXT,
    ts TEXT NOT NULL,
    PRIMARY KEY (source_key, source_id)
);
CREATE TABLE reply_mail (
    detail TEXT PRIMARY KEY,
    ts TEXT NOT NULL,
    kind TEXT DEFAULT '',
    excerpt TEXT DEFAULT ''
);
CREATE TABLE runs (
    id INTEGER PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    stats TEXT DEFAULT '{}'
);
CREATE TABLE source_status (
    source_key TEXT PRIMARY KEY,
    company TEXT,
    last_run TEXT,
    last_ok TEXT,
    last_error TEXT DEFAULT '',
    last_count INTEGER DEFAULT 0,
    tracked_since TEXT,
    left_out TEXT
);
CREATE TABLE tasks (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    finished_at TEXT,
    ok INTEGER,
    detail TEXT DEFAULT '',
    problem TEXT,
    cleared_at TEXT
);
INSERT INTO "tasks" VALUES(1,'sweep','2026-12-02T10:00:00+00:00','2026-12-02T10:00:00+00:00','2026-12-02T10:01:00+00:00',1,'done',NULL,NULL);
CREATE TABLE work_search (
    id INTEGER PRIMARY KEY,
    day TEXT NOT NULL,
    kind TEXT NOT NULL,
    employer TEXT DEFAULT '',
    position TEXT DEFAULT '',
    method TEXT DEFAULT '',
    contact TEXT DEFAULT '',
    result TEXT DEFAULT '',
    note TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    removed_at TEXT
);
CREATE TABLE work_search_off (
    activity TEXT NOT NULL,
    day TEXT NOT NULL,
    removed_at TEXT NOT NULL,
    PRIMARY KEY (activity, day)
);
CREATE INDEX jobs_status ON jobs (status);
CREATE INDEX jobs_dedupe ON jobs (dedupe_key);
CREATE INDEX events_job ON events (job_id);
CREATE INDEX listings_job ON listings (job_id);
CREATE INDEX work_search_day ON work_search (day);
COMMIT;
