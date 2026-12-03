"""Background automation: scheduled jobs, run history, restart-safe state, daemon."""
import os
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timedelta

from . import config

RETRY_MINUTES = 5
LOOP_SECONDS = 5

_TABLES = """
CREATE TABLE IF NOT EXISTS automation_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_name TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    error TEXT,
    details TEXT
);
CREATE TABLE IF NOT EXISTS job_state (
    job_name TEXT PRIMARY KEY,
    last_run TEXT,
    next_run TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS activity_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    result TEXT,
    timestamp TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    payload_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_at TEXT NOT NULL,
    expires_at TEXT,
    decided_at TEXT
);
"""


def now():
    return datetime.now().isoformat(timespec="seconds")


class Engine:
    def __init__(self, db_path=None):
        db_path = db_path or (config.DATA_DIR / "agent.sqlite3")
        self.db = sqlite3.connect(str(db_path))
        self.db.executescript(_TABLES)
        self.jobs = {}

    def register(self, name, fn, every_minutes=None, at_time=None):
        self.jobs[name] = {"fn": fn, "every_minutes": every_minutes, "at_time": at_time}
        if not self.db.execute("SELECT 1 FROM job_state WHERE job_name=?", (name,)).fetchone():
            with self.db:
                self.db.execute("INSERT INTO job_state (job_name, next_run) VALUES (?, ?)",
                                 (name, now()))

    def _next_run(self, name, retry=False):
        job = self.jobs[name]
        if job["every_minutes"] is not None:
            minutes = RETRY_MINUTES if retry else job["every_minutes"]
            return (datetime.now() + timedelta(minutes=minutes)).isoformat(timespec="seconds")
        hh, mm = map(int, job["at_time"].split(":"))
        due = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
        if due <= datetime.now():
            due += timedelta(days=1)
        return due.isoformat(timespec="seconds")

    def due_jobs(self):
        rows = self.db.execute("SELECT job_name, next_run FROM job_state").fetchall()
        return [name for name, next_run in rows
                if name in self.jobs and next_run <= now()]

    def run_job(self, name):
        started = now()
        with self.db:
            cur = self.db.execute(
                "INSERT INTO automation_runs (job_name, started_at, status) VALUES (?, ?, 'running')",
                (name, started))
        run_id = cur.lastrowid
        failed = False
        try:
            details = self.jobs[name]["fn"](self)
            status, error = "success", None
        except Exception as e:
            details, status, error, failed = None, "failed", str(e), True
        with self.db:
            self.db.execute(
                "UPDATE automation_runs SET finished_at=?, status=?, error=?, details=? WHERE id=?",
                (now(), status, error, str(details)[:500] if details else None, run_id))
            self.db.execute("UPDATE job_state SET last_run=?, next_run=? WHERE job_name=?",
                            (started, self._next_run(name, retry=failed), name))
        if failed:
            self.log("scheduler", f"job {name} failed", error)
        return {"id": run_id, "status": status, "details": details, "error": error}

    def loop(self):
        from . import bot
        bot.start()  # telegram chat + approval buttons live in this process
        print(f"engine loop started - jobs: {', '.join(self.jobs)}")
        while True:
            for name in self.due_jobs():
                result = self.run_job(name)
                print(f"  [{datetime.now():%H:%M:%S}] {name}: {result['status']}"
                      + (f" - {result['details']}" if result["details"] else "")
                      + (f" - ERROR {result['error']}" if result["error"] else ""))
            time.sleep(LOOP_SECONDS)

    def log(self, actor, action, result="", target=""):
        with self.db:
            self.db.execute(
                "INSERT INTO activity_log (actor, action, target, result, timestamp) "
                "VALUES (?,?,?,?,?)", (actor, action, target, result, now()))

    def recent_runs(self, failed_only=False, n=20):
        query = ("SELECT job_name, started_at, finished_at, status, error, details "
                 "FROM automation_runs")
        if failed_only:
            query += " WHERE status IN ('failed', 'running')"
        return self.db.execute(query + " ORDER BY id DESC LIMIT ?", (n,)).fetchall()

    def next_scheduled(self):
        return self.db.execute(
            "SELECT job_name, last_run, next_run FROM job_state ORDER BY next_run").fetchall()


PIDFILE = config.DATA_DIR / "daemon.pid"
LOGFILE = config.DATA_DIR / "daemon.log"


def _pid_alive(pid):
    """True if a process with this pid exists. Works on Windows and Linux/macOS."""
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"],
                             capture_output=True, timeout=10).stdout.decode()
        return str(pid) in out
    try:
        os.kill(pid, 0)  # signal 0 checks existence, sends nothing
        return True
    except PermissionError:
        return True  # exists, just owned by another user
    except OSError:
        return False


def daemon_start():
    if PIDFILE.exists():
        print(f"daemon seems to be running (pidfile {PIDFILE}); 'daemon stop' first")
        return
    log = open(LOGFILE, "ab")
    cmd = [sys.executable, "-u", "-m", "daily_agent", "daemon", "run"]
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}  # non-ascii text in the log must not crash
    if os.name == "nt":
        flags = (subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP)
        proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                creationflags=flags, env=env)
    else:  # linux / macos: detach from the terminal or closing it would kill the daemon
        proc = subprocess.Popen(cmd, stdout=log, stderr=log,
                                start_new_session=True, env=env)
    PIDFILE.write_text(str(proc.pid))
    print(f"daemon started, pid {proc.pid}, log: {LOGFILE}")


def daemon_status():
    pid = PIDFILE.read_text().strip() if PIDFILE.exists() else None
    alive = _pid_alive(int(pid)) if pid else False
    print(f"daemon pid: {pid or '-'} ({'RUNNING' if alive else 'not running'})")

    engine = Engine()
    print("\nnext scheduled runs:")
    for name, last, nxt in engine.next_scheduled():
        print(f"  {name:<16} last: {last or '-':<20} next: {nxt}")
    print("\nrecent runs:")
    for row in engine.recent_runs(n=10):
        print(f"  {row[1]}  {row[0]:<16} {row[3]:<8} {row[4] or row[5] or ''}")
    pending = engine.db.execute(
        "SELECT COUNT(*) FROM approvals WHERE status='pending'").fetchone()[0]
    print(f"\npending approvals: {pending}")


def daemon_stop():
    if not PIDFILE.exists():
        print("daemon is not running")
        return
    pid = int(PIDFILE.read_text().strip())
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True)
    else:  # linux / macos
        import signal
        try:
            os.kill(pid, signal.SIGTERM)  # ask it to exit; SIGKILL is rarely needed
        except OSError:
            pass  # already gone
    PIDFILE.unlink()
    print(f"daemon stopped (pid {pid})")


def build_default_engine():
    from .jobs import autoreply_monitor, calendar_router, daily_briefing, email_monitor
    engine = Engine()
    engine.register("email_monitor", email_monitor, every_minutes=10)  # poll every 10 minutes
    engine.register("daily_briefing", daily_briefing, at_time="08:00")  # daily briefing time
    engine.register("autoreply_monitor", autoreply_monitor, every_minutes=30)  # draft + telegram
    engine.register("calendar_router", calendar_router, every_minutes=30)  # mail -> appointments
    return engine
