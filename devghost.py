import argparse
import json
import random
import sqlite3
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

try:
    import keyboard
except ImportError:
    keyboard = None

APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "devghost.json"
DB_FILE = APP_DIR / "devghost.db"
DEFAULT_CONFIG = {
    "workspace": str(Path.home() / "DevGhostWorkspace"),
    "vscode": "code",
    "browser": "",
    "session_minutes": 30,
    "break_min_seconds": 45,
    "break_max_seconds": 150,
    "topics": [
        "Python project structure",
        "JavaScript DOM manipulation",
        "CSS responsive layout",
        "Git branching basics",
        "HTML accessibility"
    ],
    "open_urls": [
        "https://developer.mozilla.org/",
        "https://docs.python.org/3/",
        "https://www.youtube.com/results?search_query=programming+tutorial"
    ]
}

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def connect():
    db = sqlite3.connect(DB_FILE)
    db.execute("""CREATE TABLE IF NOT EXISTS activity(
        id INTEGER PRIMARY KEY,
        happened_at TEXT NOT NULL,
        action TEXT NOT NULL,
        detail TEXT NOT NULL
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS sessions(
        id INTEGER PRIMARY KEY,
        started_at TEXT NOT NULL,
        ended_at TEXT,
        status TEXT NOT NULL
    )""")
    db.commit()
    return db

def log(action, detail=""):
    with connect() as db:
        db.execute("INSERT INTO activity(happened_at,action,detail) VALUES(?,?,?)",
                   (now(), action, str(detail)))

def load_config():
    if not CONFIG_FILE.exists():
        CONFIG_FILE.write_text(json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8")
        print(f"Created configuration: {CONFIG_FILE}")
    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
    for key, value in DEFAULT_CONFIG.items():
        config.setdefault(key, value)
    return config

def make_workspace(config):
    root = Path(config["workspace"]).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    for folder in ("Projects", "Notes", "References", "Archive"):
        (root / folder).mkdir(exist_ok=True)
    starter = root / "Projects" / "starter-site"
    starter.mkdir(exist_ok=True)
    files = {
        "index.html": "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<title>Starter Site</title>\n<link rel=\"stylesheet\" href=\"style.css\">\n</head>\n<body>\n<main><h1>Hello, developer.</h1><p>Your DevGhost workspace is ready.</p></main>\n<script src=\"app.js\"></script>\n</body>\n</html>\n",
        "style.css": "body{font-family:system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#171321;color:#f5efff}main{max-width:42rem;padding:3rem}h1{color:#d9a7ff}\n",
        "app.js": "console.log('Starter site ready');\n"
    }
    for name, body in files.items():
        path = starter / name
        if not path.exists():
            path.write_text(body, encoding="utf-8")
            log("created_file", path)
    log("workspace_ready", root)
    return root, starter

def open_editor(config, folder):
    try:
        subprocess.Popen([config["vscode"], str(folder)])
        log("opened_vscode", folder)
        return True
    except (OSError, ValueError) as exc:
        log("vscode_error", exc)
        print(f"Could not launch VS Code: {exc}")
        return False

def open_browser(config, url):
    try:
        if config.get("browser"):
            subprocess.Popen([config["browser"], url])
        else:
            webbrowser.open_new_tab(url)
        log("opened_url", url)
    except OSError as exc:
        log("browser_error", exc)
        print(f"Could not open browser: {exc}")

def run_session(config, minutes=None):
    duration = max(1, int(minutes if minutes is not None else config["session_minutes"])) * 60
    root, project = make_workspace(config)
    open_editor(config, project)
    topics = list(config.get("topics") or DEFAULT_CONFIG["topics"])
    urls = list(config.get("open_urls") or DEFAULT_CONFIG["open_urls"])
    started = time.monotonic()
    with connect() as db:
        cursor = db.execute("INSERT INTO sessions(started_at,status) VALUES(?,?)",
                            (now(), "running"))
        session_id = cursor.lastrowid
    print("DevGhost session started. Press F8 to stop safely.")
    log("session_started", f"id={session_id}; workspace={root}")
    try:
        while time.monotonic() - started < duration:
            if keyboard and keyboard.is_pressed("F8"):
                print("Stop requested.")
                break
            topic = random.choice(topics)
            search_url = "https://www.youtube.com/results?search_query=" + topic.replace(" ", "+")
            open_browser(config, search_url)
            if keyboard:
                print("F8 stops the session.")
            remaining = duration - (time.monotonic() - started)
            pause = random.randint(
                max(5, int(config["break_min_seconds"])),
                max(6, int(config["break_max_seconds"]))
            )
            time.sleep(min(pause, max(1, remaining)))
            if keyboard and keyboard.is_pressed("F8"):
                print("Stop requested.")
                break
            reference = random.choice(urls)
            open_browser(config, reference)
            remaining = duration - (time.monotonic() - started)
            if remaining <= 0:
                break
            time.sleep(min(random.randint(8, 25), max(1, remaining)))
    except KeyboardInterrupt:
        print("\nInterrupted.")
    finally:
        with connect() as db:
            db.execute("UPDATE sessions SET ended_at=?,status=? WHERE id=?",
                       (now(), "stopped", session_id))
        log("session_stopped", f"id={session_id}")
        print("Session ended. Your workspace and activity log are saved.")

def show_status():
    with connect() as db:
        sessions = db.execute(
            "SELECT started_at,ended_at,status FROM sessions ORDER BY id DESC LIMIT 5"
        ).fetchall()
        activities = db.execute(
            "SELECT happened_at,action,detail FROM activity ORDER BY id DESC LIMIT 10"
        ).fetchall()
    print("\nRecent sessions")
    for row in sessions:
        print(" | ".join(str(value or "running") for value in row))
    print("\nRecent activity")
    for row in activities:
        print(" | ".join(str(value) for value in row))

def main():
    parser = argparse.ArgumentParser(description="DevGhost Windows workstation helper")
    parser.add_argument("command", choices=("init", "run", "status"), nargs="?", default="init")
    parser.add_argument("--minutes", type=int)
    args = parser.parse_args()
    if sys.platform != "win32":
        print("DevGhost currently targets Windows.")
        raise SystemExit(1)
    config = load_config()
    connect().close()
    if args.command == "init":
        root, project = make_workspace(config)
        print(f"Workspace: {root}\nStarter project: {project}")
        print(f"Edit settings in: {CONFIG_FILE}")
    elif args.command == "run":
        run_session(config, args.minutes)
    else:
        show_status()

if __name__ == "__main__":
    main()
