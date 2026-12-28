"""SQLite schema for the repository registry.

The database's application_id identifies it as a registry, and its user_version holds
SCHEMA_VERSION. Any change to these statements needs a new
version and a migration for existing databases.
"""

# "CDPR" in ASCII, for code dataset pipeline registry.
APPLICATION_ID = 0x43445052
SCHEMA_VERSION = 1

SCHEMA_STATEMENTS = (
    """
    CREATE TABLE repository (
        repository_id INTEGER PRIMARY KEY,
        full_name TEXT NOT NULL,
        html_url TEXT NOT NULL,
        description TEXT,
        language TEXT,
        stargazers_count INTEGER NOT NULL,
        forks_count INTEGER NOT NULL,
        updated_at TEXT,
        default_branch TEXT,
        license_spdx_id TEXT,
        size_kb INTEGER,
        is_fork INTEGER CHECK (is_fork IN (0, 1)),
        is_archived INTEGER CHECK (is_archived IN (0, 1)),
        pushed_at TEXT,
        topics TEXT NOT NULL,
        state TEXT NOT NULL
            CHECK (state IN ('discovered', 'pending_review', 'eligible', 'rejected')),
        first_seen_at TEXT NOT NULL,
        last_seen_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX repository_state ON repository (state)",
    """
    CREATE TABLE discovery_run (
        run_id INTEGER PRIMARY KEY AUTOINCREMENT,
        query TEXT NOT NULL,
        config_json TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('running', 'completed', 'failed')),
        started_at TEXT NOT NULL,
        finished_at TEXT,
        result_count INTEGER,
        incomplete_results INTEGER CHECK (incomplete_results IN (0, 1)),
        error TEXT
    )
    """,
    """
    CREATE TABLE discovery_result (
        run_id INTEGER NOT NULL REFERENCES discovery_run (run_id),
        repository_id INTEGER NOT NULL REFERENCES repository (repository_id),
        position INTEGER NOT NULL,
        metadata_json TEXT NOT NULL,
        PRIMARY KEY (run_id, repository_id),
        UNIQUE (run_id, position)
    )
    """,
    "CREATE INDEX discovery_result_repository ON discovery_result (repository_id)",
    """
    CREATE TABLE license_assessment (
        assessment_id INTEGER PRIMARY KEY AUTOINCREMENT,
        repository_id INTEGER NOT NULL REFERENCES repository (repository_id),
        detected_spdx_id TEXT,
        evidence_json TEXT NOT NULL,
        decision TEXT NOT NULL CHECK (decision IN ('allowed', 'denied', 'needs_review')),
        policy_version TEXT NOT NULL,
        reviewer TEXT,
        notes TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX license_assessment_repository ON license_assessment (repository_id)",
    """
    CREATE TABLE state_event (
        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
        repository_id INTEGER NOT NULL REFERENCES repository (repository_id),
        from_state TEXT
            CHECK (from_state IN ('discovered', 'pending_review', 'eligible', 'rejected')),
        to_state TEXT NOT NULL
            CHECK (to_state IN ('discovered', 'pending_review', 'eligible', 'rejected')),
        reason_code TEXT NOT NULL,
        details_json TEXT NOT NULL,
        actor TEXT NOT NULL,
        rule_version TEXT,
        created_at TEXT NOT NULL
    )
    """,
    "CREATE INDEX state_event_repository ON state_event (repository_id)",
    # History tables only accept new rows.
    *(
        f"""
        CREATE TRIGGER {table}_no_{action.lower()} BEFORE {action} ON {table}
        BEGIN
            SELECT RAISE(ABORT, '{table} is append-only');
        END
        """
        for table in ("license_assessment", "state_event")
        for action in ("UPDATE", "DELETE")
    ),
    # INSERT OR REPLACE does not fire delete triggers, so reject IDs that already exist.
    *(
        f"""
        CREATE TRIGGER {table}_no_replace BEFORE INSERT ON {table}
        WHEN EXISTS (SELECT 1 FROM {table} WHERE {key} = NEW.{key})
        BEGIN
            SELECT RAISE(ABORT, '{table} is append-only');
        END
        """
        for table, key in (("license_assessment", "assessment_id"), ("state_event", "event_id"))
    ),
)
