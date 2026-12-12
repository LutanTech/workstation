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
    "ai_provider": "groq",
    "ai_api_key": "",
    "ai_model": "openai/gpt-oss-120b",
    "action_delay": 3,
    "project_goal": "Build a complete web application with a frontend, backend and API.",
    "project_name": "MyProject",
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

def find_editor(config):
    configured=str(config.get("vscode","")).strip()
    candidates=[]
    if configured:
        resolved=shutil.which(configured)
        if resolved:
            candidates.append(resolved)
        elif Path(configured).is_file():
            candidates.append(str(Path(configured).resolve()))
    for command in ("code","cursor"):
        resolved=shutil.which(command)
        if resolved and resolved not in candidates:
            candidates.append(resolved)
    local=Path.home()/"AppData"/"Local"/"Programs"
    candidates.extend([
        str(local/"Microsoft VS Code"/"Code.exe"),
        str(local/"Cursor"/"Cursor.exe"),
        str(Path("C:/Program Files/Microsoft VS Code/Code.exe")),
        str(Path("C:/Program Files/Cursor/Cursor.exe"))
    ])
    for candidate in candidates:
        if Path(candidate).is_file() or shutil.which(candidate):
            return candidate
    return None

def open_editor(config, folder):
    editor=find_editor(config)
    if not editor:
        message="Could not find VS Code or Cursor. Install one or set the full executable path in devghost.json under vscode."
        print(message)
        log("editor_error",message)
        return False
    try:
        subprocess.Popen([editor,str(folder)])
        log("opened_editor",f"{editor}: {folder}")
        return True
    except (OSError,ValueError) as exc:
        print(f"Could not launch editor: {exc}")
        log("editor_error",exc)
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

def safe_project_path(project, relative):
    path=(project/relative).resolve()
    if path==project.resolve() or project.resolve() not in path.parents:
        raise ValueError("Path must stay inside the active project.")
    blocked={".git","node_modules","__pycache__",".venv","venv"}
    if any(part in blocked for part in path.parts) or path.name.lower() in {".env",".env.local","devghost.json","devghost.db"}:
        raise ValueError("That path is protected.")
    return path

def groq_request(config, messages, tools):
    import requests
    key=str(config.get("ai_api_key","")).strip()
    if not key:
        raise RuntimeError("Add your API key in DevGhost settings first.")
    payload={"model":config.get("ai_model") or "openai/gpt-oss-120b","messages":messages,"tools":tools,"tool_choice":"auto","temperature":0.3,"max_completion_tokens":1800}
    for attempt in range(4):
        try:
            response=requests.post("https://api.groq.com/openai/v1/chat/completions",headers={"Authorization":f"Bearer {key}","Content-Type":"application/json"},json=payload,timeout=120)
            if response.status_code==429 and attempt<3:
                match=re.search(r"try again in ([0-9.]+)s",response.text,re.I)
                delay=min(60,max(2,float(match.group(1)) if match else 20))
                print(f"Groq rate limit reached. Retrying in {delay:g} seconds...")
                time.sleep(delay)
                continue
            response.raise_for_status()
            data=response.json()
            break
        except requests.HTTPError as exc:
            response=exc.response
            detail=response.text[:3000] if response is not None else str(exc)
            request_id=response.headers.get("x-request-id","unknown") if response is not None else "unknown"
            code=response.status_code if response is not None else "error"
            raise RuntimeError(f"Groq API returned HTTP {code} (request {request_id}): {detail}") from exc
        except requests.RequestException as exc:
            raise RuntimeError(f"Could not reach Groq API: {exc}") from exc
    choices=data.get("choices") or []
    if not choices:
        raise RuntimeError("Groq returned no response choices.")
    return choices[0]["message"]

def agent_tools():
    definitions=[
        ("list_files","List project files and directories.",{"type":"object","properties":{"directory":{"type":"string","description":"Relative directory. Use . for project root."}},"required":["directory"]}),
        ("read_file","Read a UTF-8 project file.",{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}),
        ("write_file","Create or update a UTF-8 project file.",{"type":"object","properties":{"path":{"type":"string"},"content":{"type":"string"}},"required":["path","content"]}),
        ("create_directory","Create a project directory.",{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}),
        ("run_check","Run a project check or install declared dependencies. Allowed: python -m compileall ., python -m pytest, node --check <relative-js-file>, npm test, npm run build, npm install, python -m pip install -r requirements.txt, git status --short.",{"type":"object","properties":{"command":{"type":"string"},"target":{"type":"string"}},"required":["command"]}),
        ("finish_goal","Mark the requested project goal complete when implementation and checks are genuinely finished.",{"type":"object","properties":{"summary":{"type":"string"}},"required":["summary"]})
    ]
    return [{"type":"function","function":{"name":name,"description":description,"parameters":schema}} for name,description,schema in definitions]

def execute_agent_tool(name, arguments, project):
    if name=="finish_goal":
        return {"finished":True,"summary":str(arguments.get("summary","Goal marked complete."))}
    if name=="list_files":
        relative=arguments.get("directory",".")
        directory=project.resolve() if relative=="." else safe_project_path(project,relative)
        if not directory.is_dir():
            return {"error":"Directory not found."}
        entries=[]
        for path in sorted(directory.rglob("*")):
            if len(entries)>=250: break
            if any(part in {".git","node_modules","__pycache__",".venv","venv"} for part in path.parts): continue
            entries.append({"path":str(path.relative_to(project)),"type":"directory" if path.is_dir() else "file"})
        return {"entries":entries}
    if name=="read_file":
        path=safe_project_path(project,arguments["path"])
        if not path.is_file(): return {"error":"File not found."}
        if path.stat().st_size>50000: return {"error":"File exceeds the 50 KB read limit."}
        return {"path":str(path.relative_to(project)),"content":path.read_text(encoding="utf-8",errors="replace")}
    if name=="write_file":
        path=safe_project_path(project,arguments["path"])
        content=str(arguments["content"])
        if len(content)>100000: return {"error":"File exceeds the 100 KB write limit."}
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(content,encoding="utf-8")
        log("agent_write_file",path)
        return {"written":str(path.relative_to(project)),"bytes":len(content.encode("utf-8"))}
    if name=="create_directory":
        path=safe_project_path(project,arguments["path"])
        path.mkdir(parents=True,exist_ok=True)
        return {"created":str(path.relative_to(project))}
    if name=="run_check":
        command=str(arguments.get("command","")).strip()
        target=str(arguments.get("target","")).strip()
        if command=="python -m compileall .":
            args=[sys.executable,"-m","compileall","."]
        elif command=="python -m pytest":
            args=[sys.executable,"-m","pytest"]
        elif command=="node --check" and target:
            args=["node","--check",str(safe_project_path(project,target))]
        elif command=="npm test":
            args=["npm","test"]
        elif command=="npm run build":
            args=["npm","run","build"]
        elif command=="npm install":
            args=["npm","install","--ignore-scripts"]
        elif command=="python -m pip install -r requirements.txt":
            args=[sys.executable,"-m","pip","install","-r","requirements.txt"]
        elif command=="git status --short":
            args=["git","status","--short"]
        else:
            return {"error":"Command is not on the allowed validation list."}
        try:
            result=subprocess.run(args,cwd=project,capture_output=True,text=True,timeout=90,shell=False)
            return {"exit_code":result.returncode,"stdout":result.stdout[-12000:],"stderr":result.stderr[-12000:]}
        except (OSError,subprocess.TimeoutExpired) as exc:
            return {"error":str(exc)}
    return {"error":"Unknown tool."}

def run_agent_turn(config, project, goal, history, report, stop_event):
    tools=agent_tools()
    for _ in range(4):
        if stop_event.is_set(): return False
        message=groq_request(config,history,tools)
        history.append(message)
        calls=message.get("tool_calls") or []
        if not calls:
            content=message.get("content") or "Groq returned no text."
            report(content[:2500])
            return False
        for call in calls:
            if stop_event.is_set(): return False
            name=call["function"]["name"]
            try:
                arguments=json.loads(call["function"].get("arguments") or "{}")
                result=execute_agent_tool(name,arguments,project)
            except Exception as exc:
                result={"error":str(exc)}
            log("agent_tool",f"{name}: {str(result)[:500]}")
            if result.get("finished"):
                report(result.get("summary","Goal completed."))
                return True
            history.append({"role":"tool","tool_call_id":call["id"],"content":json.dumps(result,ensure_ascii=False)[:16000]})
            report(f"Action: {name}")
            if stop_event.wait(max(0,float(config.get("action_delay",3)))): return False
    report("Agent reached the action limit for this turn. Continuing with a fresh planning turn.")
    return False

def run_automation(config, minutes, goal, project_name, report, stop_event):
    duration=min(240,max(1,int(minutes)))*60
    root,starter=make_workspace(config)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _().]{0,59}",project_name):
        report("Project name is invalid. Use letters, numbers, spaces, underscores, dots or parentheses.")
        return
    projects=(root/"Projects").resolve()
    project=(projects/project_name).resolve()
    if project.parent!=projects:
        report("Project path is outside the DevGhost workspace. Automation stopped.")
        return
    project.mkdir(parents=True,exist_ok=True)
    for name in ("index.html","style.css","app.js"):
        source=starter/name
        target=project/name
        if not target.exists(): shutil.copy2(source,target)
    if not open_editor(config,project):
        report("Could not start VS Code. Automation stopped.")
        return
    try:
        server=launch_preview(project,int(config["port"]))
    except OSError as exc:
        report(f"Could not start preview server: {exc}")
        return
    started=time.monotonic()
    report(f"Project workspace: {project}")
    open_browser(config,f"http://127.0.0.1:{int(config['port'])}")
    report("Connecting to the AI agent...")
    system_prompt=("You are DevGhost, an autonomous software development agent working on the user's local project. "
    "Your objective is to complete the user's goal, not to perform a fixed sequence of exercises. "
    "Inspect the existing project first. Make a practical plan, then choose the next best action based on dependencies, current files and test results. "
    "Work across frontend, backend, APIs, data storage, accessibility, documentation and tests when relevant. "
    "Use the supplied tools to inspect, create and modify files and run allowed validation commands. "
    "Make coherent, integrated changes rather than disconnected snippets. Recheck files after changes and fix failures. "
    "Do not claim work is complete unless the application meets the goal and relevant checks pass. "
    "Do not access files outside the active project. Do not request, read or store secrets. Never write API keys or credentials into project files. "
    "Do not delete user files. Avoid overwriting existing project files without first reading them. "
    "You may choose tasks in any useful order; do not follow a repetitive cycle. "
    "When the goal is complete, call finish_goal. If blocked, explain the blocker instead of pretending.")
    history=[{"role":"system","content":system_prompt},{"role":"user","content":f"Project goal: {goal}\n\nProject directory: {project}\n\nStart by inspecting the project and independently decide the best implementation plan. Continue working until the goal is complete, I stop you or the time limit expires."}]
    log("automation_started",f"goal={goal}; project={project}")
    try:
        while not stop_event.is_set() and time.monotonic()-started<duration:
            if run_agent_turn(config,project,goal,history,report,stop_event):
                report("Goal marked complete by the agent.")
                break
            remaining=duration-(time.monotonic()-started)
            if remaining>0 and not stop_event.wait(min(8,remaining)):
                history.append({"role":"user","content":"Continue toward the project goal. Inspect the current state and choose the next useful action. Do not repeat completed work."})
    except Exception as exc:
        report(f"Agent error: {exc}")
        log("agent_error",exc)
    finally:
        server.terminate()
        try: server.wait(timeout=5)
        except subprocess.TimeoutExpired: server.kill()
        log("automation_stopped",f"elapsed={int(time.monotonic()-started)} seconds")
        report("Session stopped. Project files and progress remain saved.")

def launch_preview(project, port):
    return subprocess.Popen([sys.executable,"-m","http.server",str(port),"--bind","127.0.0.1","--directory",str(project)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def launch_dashboard(config):
    import tkinter as tk
    from tkinter import ttk
    import threading
    root=tk.Tk()
    root.title("DevGhost Workstation")
    root.geometry("680x700")
    root.minsize(560,620)
    root.configure(bg="#171321")
    stop_event=threading.Event()
    worker=None
    status=tk.StringVar(value="Ready")
    duration=tk.IntVar(value=int(config["session_minutes"]))
    api_key=tk.StringVar(value=str(config.get("ai_api_key","")))
    model=tk.StringVar(value=str(config.get("ai_model","openai/gpt-oss-120b")))
    action_delay=tk.DoubleVar(value=float(config.get("action_delay",3)))
    goal=tk.StringVar(value=str(config.get("project_goal","Build a complete web application with a frontend, backend and API.")))
    project_name=tk.StringVar(value=str(config.get("project_name","MyProject")) )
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
    settings=ttk.Frame(frame)
    settings.pack(fill="x",pady=(12,0))
    ttk.Label(settings,text="Groq API key").pack(anchor="w")
    ttk.Entry(settings,textvariable=api_key,show="*",width=70).pack(fill="x",pady=(3,8))
    ttk.Label(settings,text="Model").pack(anchor="w")
    ttk.Entry(settings,textvariable=model).pack(fill="x",pady=(3,8))
    ttk.Label(settings,text="Pause between actions (seconds)").pack(anchor="w")
    ttk.Spinbox(settings,from_=0,to=15,increment=0.5,textvariable=action_delay).pack(fill="x",pady=(3,8))
    ttk.Label(settings,text="Project name").pack(anchor="w")
    ttk.Entry(settings,textvariable=project_name).pack(fill="x",pady=(3,8))
    ttk.Label(settings,text="Project goal").pack(anchor="w")
    ttk.Entry(settings,textvariable=goal).pack(fill="x",pady=(3,8))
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
        selected_goal=goal.get().strip()
        selected_project=project_name.get().strip()
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _().]{0,59}",selected_project):
            status.set("Enter a valid project name using letters, numbers, spaces, underscores, dots or parentheses.")
            return
        if not selected_goal:
            status.set("Enter a project goal first.")
            return
        config["ai_api_key"]=api_key.get().strip()
        config["ai_model"]=model.get().strip() or "openai/gpt-oss-120b"
        config["action_delay"]=max(0,min(15,float(action_delay.get())))
        config["project_goal"]=selected_goal
        config["project_name"]=selected_project
        CONFIG_FILE.write_text(json.dumps(config,indent=2),encoding="utf-8")
        if not config["ai_api_key"]:
            status.set("Enter your Groq API key first.")
            return
        stop_event.clear()
        start_button.configure(state="disabled")
        stop_button.configure(state="normal")
        def execute():
            try:
                run_automation(config,selected,selected_goal,selected_project,report,stop_event)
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
