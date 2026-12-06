import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import time


class Store:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.conn() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS provider_pauses(source TEXT PRIMARY KEY,until REAL NOT NULL,reason TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS alerts(
                    id INTEGER PRIMARY KEY, owner TEXT NOT NULL, metric TEXT NOT NULL,
                    target TEXT NOT NULL, op TEXT NOT NULL, threshold REAL NOT NULL,
                    channel TEXT NOT NULL, created INTEGER NOT NULL, active INTEGER DEFAULT 0,
                    last_value REAL, checked INTEGER);
                CREATE INDEX IF NOT EXISTS alerts_owner ON alerts(owner);
                CREATE TABLE IF NOT EXISTS events(
                    id INTEGER PRIMARY KEY, alert_id INTEGER NOT NULL REFERENCES alerts(id),
                    value REAL NOT NULL, created INTEGER NOT NULL, status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS cohort_marks(cohort TEXT NOT NULL,hours INTEGER NOT NULL,
                    address TEXT NOT NULL,model TEXT NOT NULL,summary TEXT NOT NULL,
                    PRIMARY KEY(cohort,hours,address,model));
                CREATE TABLE IF NOT EXISTS cohorts(id TEXT PRIMARY KEY, captured INTEGER NOT NULL,
                    members TEXT NOT NULL, source TEXT NOT NULL);
            """)

    @contextmanager
    def conn(self):
        conn = sqlite3.connect(self.path, timeout=5)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def paused(self, source):
        with self.conn() as db:
            row = db.execute(
                "SELECT until,reason FROM provider_pauses WHERE source=? AND until>?",
                (source, time()),
            ).fetchone()
            return tuple(row) if row else (0, "")

    def pause(self, source, until, reason):
        with self.conn() as db:
            db.execute(
                "INSERT INTO provider_pauses VALUES(?,?,?) ON CONFLICT(source) DO UPDATE SET until=excluded.until,reason=excluded.reason WHERE excluded.until>provider_pauses.until",
                (source, until, reason),
            )

    def remove(self, owner, rule_id):
        with self.conn() as db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT id FROM alerts WHERE owner=? AND id=?", (owner, rule_id)
            ).fetchone():
                return False
            db.execute("DELETE FROM events WHERE alert_id=?", (rule_id,))
            db.execute("DELETE FROM alerts WHERE id=?", (rule_id,))
            return True

    def create(self, owner, rule):
        with self.conn() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT count(*) FROM alerts").fetchone()[0] >= 512:
                raise ValueError("This instance has reached its rule capacity")
            if (
                db.execute(
                    "SELECT count(*) FROM alerts WHERE owner=?", (owner,)
                ).fetchone()[0]
                >= 32
            ):
                raise ValueError("Workspace limit is 32 rules")
            fields = [
                rule[k] for k in ("metric", "target", "op", "threshold", "channel")
            ]
            cur = db.execute(
                "INSERT INTO alerts(owner,metric,target,op,threshold,channel,created) VALUES(?,?,?,?,?,?,?)",
                (owner, *fields, int(time())),
            )
            return cur.lastrowid

    def rules(self, owner=None):
        with self.conn() as db:
            sql = "SELECT id,metric,target,op,threshold,channel,created,active,last_value,checked FROM alerts"
            where, params = (
                (" WHERE owner=?", (owner,)) if owner is not None else ("", ())
            )
            return [
                dict(r) for r in db.execute(sql + where + " ORDER BY id DESC", params)
            ]

    def evaluate(self, rule, value):
        """Atomic edge detection. One outbox record per crossing."""
        with self.conn() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute(
                "SELECT active FROM alerts WHERE id=?", (rule["id"],)
            ).fetchone()
            active = (
                value >= rule["threshold"]
                if rule["op"] == "gte"
                else value <= rule["threshold"]
            )
            db.execute(
                "UPDATE alerts SET active=?, last_value=?, checked=? WHERE id=?",
                (active, value, int(time()), rule["id"]),
            )
            if active and not current[0]:
                db.execute(
                    "INSERT INTO events(alert_id,value,created,status) VALUES(?,?,?,?)",
                    (
                        rule["id"],
                        value,
                        int(time()),
                        "recorded" if rule["channel"] == "desk" else "pending",
                    ),
                )

    def events(self, owner):
        with self.conn() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT e.* FROM events e JOIN alerts a ON e.alert_id=a.id WHERE a.owner=? ORDER BY e.id DESC LIMIT 32",
                    (owner,),
                )
            ]

    def capture(self, key, ts, members, source):
        with self.conn() as db:
            db.execute(
                "INSERT INTO cohorts VALUES(?,?,?,?)",
                (key, ts, json.dumps(members), source),
            )

    def saved_mark(self, key):
        with self.conn() as db:
            row = db.execute(
                "SELECT summary FROM cohort_marks WHERE cohort=? AND hours=? AND address=? AND model=?",
                key,
            ).fetchone()
            return json.loads(row[0]) if row else None

    def save_mark(self, key, item):
        with self.conn() as db:
            db.execute(
                "INSERT OR IGNORE INTO cohort_marks VALUES(?,?,?,?,?)",
                (*key, json.dumps(item)),
            )

    def cohorts(self):
        with self.conn() as db:
            return [
                dict(
                    id=r["id"],
                    captured=r["captured"],
                    count=r["n"],
                    first_exit=((r["captured"] + 3599) // 3600 + 1) * 3600,
                )
                for r in db.execute(
                    "SELECT id,captured,json_array_length(members) AS n FROM cohorts ORDER BY captured DESC"
                )
            ]

    def cohort(self, key):
        with self.conn() as db:
            row = db.execute("SELECT * FROM cohorts WHERE id=?", (key,)).fetchone()
            if row:
                return {**dict(row), "members": json.loads(row["members"])}
