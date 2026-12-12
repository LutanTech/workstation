import argparse
import json
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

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
    "port": 5500,
    "session_minutes": 60,
    "ai_provider": "grok",
    "ai_api_key": "",
    "ai_model": "",
    "topics": ["Python project structure", "JavaScript DOM manipulation", "CSS responsive layout", "Git branching basics", "HTML accessibility"],
    "open_urls": ["https://developer.mozilla.org/", "https://docs.python.org/3/"]
}

def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")

def connect():
    db = sqlite3.connect(DB_FILE)
    db.execute("CREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY,happened_at TEXT NOT NULL,action TEXT NOT NULL,detail TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS sessions(id INTEGER PRIMARY KEY,started_at TEXT NOT NULL,ended_at TEXT,status TEXT NOT NULL)")
    db.commit()
    return db

def log(action, detail=""):
    with connect() as db:
        db.execute("INSERT INTO activity(happened_at,action,detail) VALUES(?,?,?)", (now(), action, str(detail)))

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
    for folder in ("Projects", "Notes", "References", "Archive"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    project = root / "Projects" / "starter-site"
    project.mkdir(parents=True, exist_ok=True)
    files = {
        "index.html": "<!doctype html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n<title>Starter Site</title>\n<link rel=\"stylesheet\" href=\"style.css\">\n</head>\n<body>\n<main><h1>Hello, developer.</h1><p>Your DevGhost workspace is ready.</p></main>\n<script src=\"app.js\"></script>\n</body>\n</html>\n",
        "style.css": "body{font-family:system-ui,sans-serif;margin:0;min-height:100vh;display:grid;place-items:center;background:#171321;color:#f5efff}main{max-width:42rem;padding:3rem}h1{color:#d9a7ff}\n",
        "app.js": "console.log('Starter site ready');\n"
    }
    for name, body in files.items():
        path = project / name
        if not path.exists():
            path.write_text(body, encoding="utf-8")
            log("created_file", path)
    log("workspace_ready", root)
    return root, project

def create_project(config, name):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _().]{0,59}", name):
        print("Use a project name with letters, numbers, spaces, underscores, dots or parentheses.")
        return
    root, starter = make_workspace(config)
    project = root / "Projects" / name
    try:
        shutil.copytree(starter, project)
    except FileExistsError:
        print(f"Project already exists: {project}")
        return
    log("created_project", project)
    print(f"Created project: {project}")
    open_editor(config, project)

def list_projects(config):
    root = Path(config["workspace"]).expanduser().resolve() / "Projects"
    root.mkdir(parents=True, exist_ok=True)
    projects = sorted(path for path in root.iterdir() if path.is_dir())
    if not projects:
        print("No projects yet.")
        return
    print("Projects")
    for project in projects:
        print(f"  {project.name}")

def open_project(config, name):
    if not name:
        print("Usage: py devghost.py open <project-name>")
        return
    root = Path(config["workspace"]).expanduser().resolve() / "Projects"
    project = (root / name).resolve()
    if project.parent != root.resolve() or not project.is_dir():
        print(f"Project not found: {name}")
        return
    open_editor(config, project)

def open_editor(config, folder):
    try:
        subprocess.Popen([config["vscode"], str(folder)])
        log("opened_vscode", folder)
        return True
    except (OSError, ValueError) as exc:
        print(f"Could not launch VS Code: {exc}")
        log("vscode_error", exc)
        return False

def open_browser(config, url):
    try:
        if config.get("browser"):
            subprocess.Popen([config["browser"], url])
        else:
            webbrowser.open_new_tab(url)
        log("opened_url", url)
    except OSError as exc:
        print(f"Could not open browser: {exc}")
        log("browser_error", exc)

def wait_or_stop(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if keyboard and keyboard.is_pressed("F8"):
            return True
        time.sleep(min(1, max(0, end - time.monotonic())))
    return False

def run_session(config, minutes=None):
    duration = min(240, max(1, int(minutes if minutes is not None else config["session_minutes"]))) * 60
    root, project = make_workspace(config)
    if not open_editor(config, project):
        return
    port = int(config["port"])
    server = subprocess.Popen(
        [sys.executable, "-m", "http.server", str(port), "--bind", "127.0.0.1", "--directory", str(project)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL
    )
    started = time.monotonic()
    with connect() as db:
        session_id = db.execute("INSERT INTO sessions(started_at,status) VALUES(?,?)", (now(), "running")).lastrowid
    log("session_started", f"id={session_id}; project={project}; preview_port={port}")
    open_browser(config, f"http://127.0.0.1:{port}")
    print(f"Workspace: {root}")
    print(f"Preview: http://127.0.0.1:{port}")
    print("Work in VS Code. Press F8 or Ctrl+C to stop the preview and session.")
    try:
        if keyboard:
            wait_or_stop(duration)
        else:
            time.sleep(duration)
    except KeyboardInterrupt:
        print("\nStop requested.")
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        with connect() as db:
            db.execute("UPDATE sessions SET ended_at=?,status=? WHERE id=?", (now(), "stopped", session_id))
        log("session_stopped", f"id={session_id}")
        print("Session ended. Preview server stopped and activity saved.")

def research(config, query):
    topics = [query] if query else config.get("topics", [])
    for topic in topics:
        open_browser(config, "https://www.youtube.com/results?search_query=" + quote_plus(topic))
    for url in config.get("open_urls", []):
        open_browser(config, url)

def show_status():
    with connect() as db:
        sessions = db.execute("SELECT started_at,ended_at,status FROM sessions ORDER BY id DESC LIMIT 5").fetchall()
        activities = db.execute("SELECT happened_at,action,detail FROM activity ORDER BY id DESC LIMIT 10").fetchall()
    print("\nRecent sessions")
    for row in sessions:
        print(" | ".join(str(value or "running") for value in row))
    print("\nRecent activity")
    for row in activities:
        print(" | ".join(str(value) for value in row))

def automation_cycle(config, project, cycle):
    tasks = [
        ("HTML structure", "Create a semantic page section with a heading, description and accessible navigation.", "export function renderSection(title, description){\n    const section=document.createElement('section');\n    const heading=document.createElement('h2');\n    const text=document.createElement('p');\n    heading.textContent=title;\n    text.textContent=description;\n    section.append(heading,text);\n    return section;\n}\n"),
        ("CSS layout", "Build a responsive card layout using CSS Grid.", ".card-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:1rem}\n.card{padding:1.25rem;border:1px solid #ddd;border-radius:12px}\n"),
        ("JavaScript interaction", "Add a reusable accessible button interaction.", "export function setButtonState(button,active){\n    button.setAttribute('aria-pressed',String(Boolean(active)));\n    button.classList.toggle('is-active',Boolean(active));\n}\n"),
        ("Form validation", "Validate required form fields without relying on browser alerts.", "export function validateForm(form){\n    const invalid=[...form.querySelectorAll('[required]')].filter(field=>!field.value.trim());\n    invalid.forEach(field=>field.setAttribute('aria-invalid','true'));\n    return invalid.length===0;\n}\n"),
        ("Project documentation", "Document the modules and how to run the project.", "# Automation Lab\n\nThis project is maintained by DevGhost's bounded local automation session.\n\n## Modules\n\nEach cycle adds one small, reviewable frontend exercise.\n")
    ]
    title, objective, source = tasks[(cycle-1)%len(tasks)]
    tasks_dir = project / "automation" / "tasks"
    modules_dir = project / "automation" / "modules"
    tasks_dir.mkdir(parents=True,exist_ok=True)
    modules_dir.mkdir(parents=True,exist_ok=True)
    task_file = tasks_dir / f"task_{cycle:03}.md"
    extension = ("js","css","js","js","md")[(cycle-1)%len(tasks)]
    module_file = modules_dir / f"module_{cycle:03}.{extension}"
    task_file.write_text(f"# Cycle {cycle}: {title}\n\n{objective}\n\nStatus: generated for review.\n",encoding="utf-8")
    module_file.write_text(source,encoding="utf-8")
    log("automation_cycle",f"cycle={cycle}; task={title}")
    return title, task_file

def launch_preview(project, port):
    return subprocess.Popen([sys.executable,"-m","http.server",str(port),"--bind","127.0.0.1","--directory",str(project)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def run_automation(config, minutes, report, stop_event):
    duration=min(240,max(1,int(minutes)))*60
    root, starter=make_workspace(config)
    project=root/"Projects"/"AutomationLab"
    project.mkdir(parents=True,exist_ok=True)
    for name in ("index.html","style.css","app.js"):
        source=starter/name
        target=project/name
        if not target.exists():
            shutil.copy2(source,target)
    if not open_editor(config,project):
        report("Could not start VS Code. Automation stopped.")
        return
    try:
        server=launch_preview(project,int(config["port"]))
    except OSError as exc:
        report(f"Could not start preview server: {exc}")
        return
    started=time.monotonic()
    cycle=0
    report(f"Running in {project}")
    open_browser(config,f"http://127.0.0.1:{int(config['port'])}")
    report("Preview is live. Automation is running.")
    try:
        while not stop_event.is_set() and time.monotonic()-started<duration:
            cycle+=1
            title,task=automation_cycle(config,project,cycle)
            report(f"Cycle {cycle}: {title} | {task.name}")
            remaining=duration-(time.monotonic()-started)
            if remaining<=0 or stop_event.wait(min(120,remaining)):
                break
    finally:
        server.terminate()
        try:
            server.wait(timeout=5)
        except subprocess.TimeoutExpired:
            server.kill()
        log("automation_stopped",f"cycles={cycle}")
        report(f"Stopped. Completed {cycle} automation cycles.")

def launch_dashboard(config):
    import tkinter as tk
    from tkinter import ttk
    import threading
    root=tk.Tk()
    root.title("DevGhost Workstation")
    root.geometry("620x460")
    root.minsize(520,380)
    root.configure(bg="#171321")
    stop_event=threading.Event()
    worker=None
    status=tk.StringVar(value="Ready")
    duration=tk.IntVar(value=int(config["session_minutes"]))
    style=ttk.Style(root)
    style.theme_use("clam")
    style.configure("TFrame",background="#171321")
    style.configure("TLabel",background="#171321",foreground="#f5efff",font=("Segoe UI",10))
    style.configure("Title.TLabel",font=("Segoe UI",22,"bold"),foreground="#d9a7ff")
    style.configure("TButton",font=("Segoe UI",10,"bold"),padding=9)
    frame=ttk.Frame(root,padding=24)
    frame.pack(fill="both",expand=True)
    ttk.Label(frame,text="DevGhost",style="Title.TLabel").pack(anchor="w")
    ttk.Label(frame,text="Automated workstation session").pack(anchor="w",pady=(2,22))
    controls=ttk.Frame(frame)
    controls.pack(fill="x")
    ttk.Label(controls,text="Run duration (minutes)").pack(side="left")
    ttk.Spinbox(controls,from_=1,to=240,textvariable=duration,width=7).pack(side="left",padx=12)
    buttons=ttk.Frame(frame)
    buttons.pack(fill="x",pady=18)
    start_button=ttk.Button(buttons,text="START")
    stop_button=ttk.Button(buttons,text="STOP",state="disabled")
    start_button.pack(side="left",fill="x",expand=True,padx=(0,6))
    stop_button.pack(side="left",fill="x",expand=True,padx=(6,0))
    ttk.Label(frame,textvariable=status,font=("Segoe UI",11,"bold")).pack(anchor="w",pady=(4,10))
    panel=tk.Text(frame,height=11,bg="#211b2e",fg="#eee5fa",insertbackground="#eee5fa",relief="flat",wrap="word",font=("Consolas",9),padx=12,pady=10)
    panel.pack(fill="both",expand=True)
    panel.insert("end","DevGhost is idle. Your workspace and existing projects will not be overwritten.\n")
    panel.configure(state="disabled")
    def report(message):
        def append():
            panel.configure(state="normal")
            panel.insert("end",message+"\n")
            panel.see("end")
            panel.configure(state="disabled")
            status.set(message)
        root.after(0,append)
    def start():
        nonlocal worker
        if worker and worker.is_alive():
            return
        try:
            selected=max(1,min(240,int(duration.get())))
        except (ValueError,tk.TclError):
            status.set("Enter a duration between 1 and 240 minutes.")
            return
        stop_event.clear()
        start_button.configure(state="disabled")
        stop_button.configure(state="normal")
        def execute():
            try:
                run_automation(config,selected,report,stop_event)
            finally:
                root.after(0,lambda:(start_button.configure(state="normal"),stop_button.configure(state="disabled")))
        worker=threading.Thread(target=execute,daemon=True)
        worker.start()
    def stop():
        stop_event.set()
        status.set("Stopping after the current operation...")
        stop_button.configure(state="disabled")
    def close():
        stop_event.set()
        root.destroy()
    start_button.configure(command=start)
    stop_button.configure(command=stop)
    root.protocol("WM_DELETE_WINDOW",close)
    root.mainloop()

def main():
    parser = argparse.ArgumentParser(description="DevGhost Windows workstation helper")
    parser.add_argument("command", choices=("init", "run", "research", "status", "create", "projects", "open", "gui"), nargs="?", default="gui")
    parser.add_argument("name", nargs="?")
    parser.add_argument("--minutes", type=int)
    parser.add_argument("--query", default="")
    args = parser.parse_args()
    if sys.platform != "win32":
        print("DevGhost currently targets Windows.")
        raise SystemExit(1)
    config = load_config()
    connect().close()
    if args.command == "gui":
        launch_dashboard(config)
    elif args.command == "init":
        root, project = make_workspace(config)
        print(f"Workspace: {root}\nStarter project: {project}")
        print(f"Configuration: {CONFIG_FILE}")
    elif args.command == "run":
        run_session(config, args.minutes)
    elif args.command == "research":
        research(config, args.query)
    elif args.command == "create":
        if not args.name:
            print("Usage: py devghost.py create <project-name>")
        else:
            create_project(config, args.name)
    elif args.command == "projects":
        list_projects(config)
    elif args.command == "open":
        open_project(config, args.name)
    else:
        show_status()

if __name__ == "__main__":
    main()
