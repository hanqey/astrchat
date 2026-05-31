#!/usr/bin/env python3

import json, math, os, sys, uuid, ssl, queue, threading, tkinter as tk
from tkinter import ttk, messagebox
from pathlib import Path
from datetime import datetime
import urllib.request, urllib.error

if getattr(sys, 'frozen', False):
    BASE_DIR = Path(os.path.dirname(sys.executable))
else:
    BASE_DIR = Path(__file__).parent
CONFIG_FILE = BASE_DIR / "config.json"
SESSIONS_FILE = BASE_DIR / "sessions.json"

T = {
    "bg": "#EDF5EC", "chat_bg": "#F9FBF9",
    "sidebar_bg": "#D9EDD7", "sidebar_active": "#C5E1C3",
    "sidebar_hover": "#E2F2E0", "sidebar_text": "#2E4A2E",
    "sidebar_time": "#6B8E6B",
    "user_bubble": "#C5E1C3", "bot_bubble": "#F0F4F0",
    "user_text": "#1A2E1A", "bot_text": "#1A2E1A",
    "input_bg": "#FFFFFF", "input_fg": "#1A2E1A",
    "accent": "#5B8C5A", "accent_dark": "#3D6B3C",
    "accent_light": "#7ECB76", "gold": "#C8A96E",
    "send_btn": "#5B8C5A", "send_btn_text": "#FFFFFF",
    "send_btn_hover": "#4A7A49",
    "status_bg": "#E2F0E0", "status_fg": "#5B7A5B",
    "separator": "#C5D9C3", "time_fg": "#8FAF8F",
    "error_fg": "#C5554A", "thinking_dot": "#7ECB76",
    "header_bg": "#4A7A49",
    "font": ("Microsoft YaHei UI", 10),
    "font_small": ("Microsoft YaHei UI", 9),
    "font_time": ("Microsoft YaHei UI", 8),
    "font_bold": ("Microsoft YaHei UI", 11, "bold"),
    "font_header": ("Microsoft YaHei UI", 13, "bold"),
    "font_input": ("Microsoft YaHei UI", 11),
}

def load_json(path: Path, default=None):
    if path.exists():
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default if default is not None else {}

def save_json(path: Path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)

def load_config():
    cfg = load_json(CONFIG_FILE, {})
    if os.environ.get("ASTRBOT_API_KEY"):
        cfg["api_key"] = os.environ["ASTRBOT_API_KEY"]
    if os.environ.get("ASTRBOT_BASE_URL"):
        cfg["base_url"] = os.environ["ASTRBOT_BASE_URL"]
    return cfg

def load_sessions():
    raw = load_json(SESSIONS_FILE, {})
    return {k: v for k, v in raw.items() if isinstance(k, str) and isinstance(v, dict)}

def set_bg(widget, color):
    try:
        widget.configure(bg=color)
    except Exception:
        pass
    for c in widget.winfo_children():
        set_bg(c, color)


def sse_thread(api_key, message, username, session_id, base_url, outq):
    payload = {
        "username": username,
        "session_id": session_id,
        "message": [{"type": "plain", "text": message}],
        "stream": True,
    }
    data = json.dumps(payload).encode("utf-8")
    url = f"{base_url.rstrip('/')}/api/v1/chat"

    req = urllib.request.Request(url, data=data, headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }, method="POST")

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    try:
        with urllib.request.urlopen(req, context=ctx, timeout=120) as resp:
            code = resp.getcode()
            if code != 200:
                body = resp.read().decode("utf-8", errors="replace")
                outq.put({"type": "error", "text": f"HTTP {code}: {body[:300]}"})
                return

            for raw in resp:
                try:
                    line = raw.decode("utf-8", errors="replace").strip()
                except Exception:
                    continue

                if not line or line.startswith(":"):
                    continue
                if not line.startswith("data:"):
                    continue

                try:
                    obj = json.loads(line[5:].strip())
                except json.JSONDecodeError:
                    continue

                t = obj.get("type", "")
                if t == "plain":
                    if obj.get("chain_type") is not None:
                        continue
                    chunk = obj.get("data", "")
                    if chunk:
                        outq.put({"type": "chunk", "text": chunk})
                elif t in ("end", "complete"):
                    outq.put({"type": "done"})
                    return

        outq.put({"type": "done"})

    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        outq.put({"type": "error", "text": f"HTTP {e.code}: {body[:300]}"})
    except urllib.error.URLError as e:
        outq.put({"type": "error", "text": f"连接失败: {e.reason}\nAstrBot 是否在运行？"})
    except Exception as e:
        outq.put({"type": "error", "text": f"错误: {e}"})


class MessageStore:
    def __init__(self):
        self.history = {}

    def add(self, sid, is_user, text, sessions):
        ts = datetime.now().strftime("%H:%M")
        self.history.setdefault(sid, []).append((is_user, text, ts))
        # 同步写入 sessions 字典（由外部统一 save_json）
        if sid in sessions:
            sessions[sid]["messages"] = [list(m) for m in self.history[sid]]

    def get(self, sid):
        return self.history.get(sid, [])

    def delete(self, sid):
        self.history.pop(sid, None)

    def load_from(self, sessions):
        for sid, ses in sessions.items():
            msgs = ses.pop("messages", []) 
            if msgs:
                self.history[sid] = [(m[0], m[1], m[2]) for m in msgs]


class Bubble(tk.Frame):
    def __init__(self, parent, text, is_user, timestamp, width=500, **kw):
        super().__init__(parent, bg=T["chat_bg"], **kw)
        self.is_user = is_user
        self.bubble_w = 0  
        self.inner = tk.Frame(self, bg=T["user_bubble"] if is_user else T["bot_bubble"],
                              bd=0, highlightthickness=0)
        self.label = tk.Label(self.inner, text=text, font=T["font"],
                              fg=T["user_text"], justify="left", anchor="w",
                              bg=T["user_bubble"] if is_user else T["bot_bubble"],
                              wraplength=width - 60, padx=10, pady=6)
        self.label.pack(anchor="w")
        self.time_lbl = tk.Label(self, text=timestamp, font=T["font_time"],
                                 fg=T["time_fg"], bg=T["chat_bg"], anchor="w")
        if is_user:
            self.inner.pack(anchor="e", padx=(40, 10), pady=(6, 0))
            self.time_lbl.pack(anchor="e", padx=(40, 14), pady=(2, 4))
        else:
            self.inner.pack(anchor="w", padx=(10, 40), pady=(6, 0))
            self.time_lbl.pack(anchor="w", padx=(14, 40), pady=(2, 4))
        self.pack(fill="x")
    def set_text(self, text, width=None):
        self.label.configure(text=text)
        if width:
            self.label.configure(wraplength=width - 60)
    def set_timestamp(self, ts):
        self.time_lbl.configure(text=ts)
class Thinking(tk.Canvas):
    def __init__(self, parent, width=500, **kw):
        super().__init__(parent, width=width, height=60, **kw)
        self.configure(bg=T["chat_bg"], highlightthickness=0, bd=0)
        self._d = 0
        self._active = True
        self._dots = []
        r = 14
        cx, cy = 30, 30
        for a in (0, 90, 180, 270):
            rad = math.radians(a)
            ex = cx + int(r * 0.55 * math.cos(rad))
            ey = cy + int(r * 0.55 * math.sin(rad))
            self.create_oval(ex - r * 0.35, ey - r * 0.35, ex + r * 0.35, ey + r * 0.35,
                             fill=T["accent_light"], outline="")
        self.create_oval(cx - r * 0.2, cy - r * 0.2, cx + r * 0.2, cy + r * 0.2,
                         fill=T["gold"], outline="")
        self.create_text(55, 18, text="正在思考", anchor="w", font=T["font"], fill=T["accent"])
        for i in range(3):
            d = self.create_oval(55 + i * 18, 42, 61 + i * 18, 48,
                                 fill=T["thinking_dot"], outline="", state="hidden")
            self._dots.append(d)
        self._animate()

    def stop(self):
        self._active = False

    def _animate(self):
        if not self._active:
            return
        try:
            n = self._d % 4
            for i, d in enumerate(self._dots):
                st = "normal" if i < n else "hidden"
                self.itemconfigure(d, state=st)
            self._d += 1
            self.after(400, self._animate)
        except tk.TclError:
            pass
#上面这一段应该已经没用了，出了一点点问题，但是删了之后又出问题了，所以就留了这么依托
class SettingsDialog(tk.Toplevel):
    def __init__(self, parent, cfg, callback):
        super().__init__(parent)
        self.title("设置")
        self.geometry("440x340")
        self.resizable(False, False)
        self.configure(bg=T["bg"])
        self.transient(parent)
        self.grab_set()
        self.cfg = cfg
        self.cb = callback
        self.update_idletasks()
        pw = parent.winfo_width(); ph = parent.winfo_height()
        x = parent.winfo_x() + (pw - 440) // 2
        y = parent.winfo_y() + (ph - 340) // 2
        self.geometry(f"+{x}+{y}")
        self._build()
    def _build(self):
        hdr = tk.Frame(self, bg=T["accent"], height=36)
        hdr.pack(fill="x")
        tk.Label(hdr, text="⚙  AstrChat 设置", font=T["font_header"],
                 fg="white", bg=T["accent"]).pack(side="left", padx=15, pady=5)
        body = tk.Frame(self, bg=T["bg"])
        body.pack(fill="both", expand=True, padx=12, pady=8)
        ttk.Label(body, text="API Key:", font=T["font"]).pack(anchor="w", pady=(4, 0))
        self.kv = tk.StringVar(value=self.cfg.get("api_key", ""))
        self.ke = ttk.Entry(body, textvariable=self.kv, width=50, show="*")
        self.ke.pack(fill="x", pady=(2, 0))
        ttk.Label(body, text="在 AstrBot WebUI 设置中创建（需 chat scope）",
                  font=T["font_small"], foreground=T["time_fg"]).pack(anchor="w")
        self.show_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(body, text="显示", variable=self.show_var,
                        command=lambda: self.ke.configure(
                            show="" if self.show_var.get() else "*")).pack(anchor="w", pady=2)
        ttk.Label(body, text="服务地址:", font=T["font"]).pack(anchor="w", pady=(6, 0))
        self.uv = tk.StringVar(value=self.cfg.get("base_url", "http://localhost:6185"))
        ttk.Entry(body, textvariable=self.uv, width=50).pack(fill="x", pady=2)
        ttk.Label(body, text="用户名:", font=T["font"]).pack(anchor="w", pady=(6, 0))
        self.nv = tk.StringVar(value=self.cfg.get("username", "gui_user"))
        ttk.Entry(body, textvariable=self.nv, width=50).pack(fill="x", pady=2)
        bf = tk.Frame(body, bg=T["bg"])
        bf.pack(fill="x", pady=(12, 0))
        # 用 Label 模拟按钮（ttk.Button 在 Win11 某些主题不可靠）
        for txt, cmd, clr in [("取消", self.destroy, "#999"), ("保存", self._save, T["accent"])]:
            btn = tk.Label(bf, text=txt, font=T["font_bold"], fg="white", bg=clr,
                           padx=16, pady=4, cursor="hand2")
            btn.pack(side="right", padx=5)
            btn.bind("<Button-1>", lambda e, c=cmd: c())
            btn.bind("<Enter>", lambda e, b=btn, c=clr: b.configure(bg=T["accent_dark"] if c == T["accent"] else "#777"))
            btn.bind("<Leave>", lambda e, b=btn, c=clr: b.configure(bg=clr))
    def _save(self):
        self.cfg["api_key"] = self.kv.get()
        self.cfg["base_url"] = self.uv.get()
        self.cfg["username"] = self.nv.get()
        save_json(CONFIG_FILE, self.cfg)
        self.cb()
        self.destroy()

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("AstrChat")
        self.root.geometry("880x640")
        self.root.minsize(640, 420)
        self.root.configure(bg=T["bg"])

        self.cfg = load_config()
        self.sessions = load_sessions()
        self.store = MessageStore()
        self.store.load_from(self.sessions)
        self.active = None
        self.q = queue.Queue()
        self.accum = ""
        self.bubble = None

        if not self.sessions:
            sid = self._new_sid()
            self.sessions[sid] = {"title": "新对话", "last_msg": "", "updated_at": datetime.now().isoformat()}
            save_json(SESSIONS_FILE, self.sessions)
        self.active = list(self.sessions.keys())[-1]

        self._build_sidebar()
        self._build_main()
        self._poll()
        self.input.focus_set()
    def _new_sid(self):
        return str(uuid.uuid4())[:8]
    
    def _switch(self, sid):
        if sid == self.active:
            return
        self.active = sid
        while not self.q.empty():
            try: self.q.get_nowait()
            except: pass
        self._clear_chat()
        self._load_history(sid)
        self._refresh_side()
        title = self.sessions[sid]["title"]
        self.title_label.configure(text=title)
        self._status(f"已切换到「{title}」")
        self.input.focus_set()

    def _new_session(self):
        sid = self._new_sid()
        self.sessions[sid] = {"title": "新对话", "last_msg": "", "updated_at": datetime.now().isoformat()}
        save_json(SESSIONS_FILE, self.sessions)
        self.active = sid
        self._clear_chat()
        self._refresh_side()
        self.title_label.configure(text="新对话")
        self._status("新会话已创建")
        self.input.focus_set()

    def _delete_session(self, sid):
        if len(self.sessions) <= 1:
            return
        self.sessions.pop(sid, None)
        self.store.delete(sid)
        save_json(SESSIONS_FILE, self.sessions)
        if self.active == sid:
            self.active = list(self.sessions.keys())[-1]
            self._clear_chat()
            self._load_history(self.active)
            self.title_label.configure(text=self.sessions[self.active]["title"])
        self._refresh_side()

    def _rename(self, sid, title):
        if sid in self.sessions:
            self.sessions[sid]["title"] = title
            save_json(SESSIONS_FILE, self.sessions)
            if sid == self.active:
                self.title_label.configure(text=title)
            self._refresh_side()

    def _build_sidebar(self):
        w = 220
        sb = tk.Frame(self.root, bg=T["sidebar_bg"], width=w)
        sb.pack(side="left", fill="y")
        sb.pack_propagate(False)

        hdr = tk.Frame(sb, bg=T["accent_dark"], height=50)
        hdr.pack(fill="x"); hdr.pack_propagate(False)

        cv = tk.Canvas(hdr, width=30, height=50, bg=T["accent_dark"], highlightthickness=0, bd=0)
        cv.pack(side="left", padx=(8, 0))
        self._flower(cv, 15, 25, 12)

        tk.Label(hdr, text="会话列表", font=T["font_bold"], fg="white", bg=T["accent_dark"]).pack(side="left", padx=4, pady=12)

        tk.Button(hdr, text="+", font=("Microsoft YaHei UI", 14, "bold"),
                  fg="white", bg=T["accent_dark"], bd=0,
                  activebackground=T["accent"], activeforeground="white",
                  cursor="hand2", command=self._new_session).pack(side="right", padx=10, pady=10)

        lb = tk.Frame(sb, bg=T["sidebar_bg"])
        lb.pack(fill="both", expand=True)

        self.side_cv = tk.Canvas(lb, bg=T["sidebar_bg"], highlightthickness=0, bd=0)
        sb_scroll = ttk.Scrollbar(lb, orient="vertical", command=self.side_cv.yview)
        self.side_frame = tk.Frame(self.side_cv, bg=T["sidebar_bg"])

        self.side_frame.bind("<Configure>", lambda e: self.side_cv.configure(scrollregion=self.side_cv.bbox("all")))
        self.side_cv.create_window((0, 0), window=self.side_frame, anchor="nw", width=w - 2)
        self.side_cv.configure(yscrollcommand=sb_scroll.set)
        self.side_cv.pack(side="left", fill="both", expand=True)
        sb_scroll.pack(side="right", fill="y")
        self.side_cv.bind("<MouseWheel>", lambda e: self.side_cv.yview_scroll(int(-e.delta / 120), "units"))

        self._refresh_side()

    def _refresh_side(self):
        items = [w for w in self.side_frame.winfo_children() if hasattr(w, '_sid')]
        sids = sorted(self.sessions, key=lambda s: self.sessions[s].get("updated_at", ""), reverse=True)

        if len(items) != len(sids):
            for w in self.side_frame.winfo_children():
                w.destroy()
            self._build_side_items(sids)
            return

        for row, sid in zip(items, sids):
            row._sid = sid
            active = (sid == self.active)
            bg = T["sidebar_active"] if active else T["sidebar_bg"]
            row.configure(bg=bg)
            for c in row.winfo_children():
                try: c.configure(bg=bg)
                except: pass
                for cc in c.winfo_children():
                    try: cc.configure(bg=bg)
                    except: pass
                    for ccc in cc.winfo_children():
                        try: ccc.configure(bg=bg)
                        except: pass
            if hasattr(row, '_title'):
                row._title.configure(text=self.sessions[sid]["title"][:14])
            if hasattr(row, '_preview') and row._preview:
                row._preview.configure(text=self.sessions[sid].get("last_msg", "")[:20])

    def _build_side_items(self, sids):
        for i, sid in enumerate(sids):
            ses = self.sessions[sid]
            active = (sid == self.active)
            bg = T["sidebar_active"] if active else T["sidebar_bg"]

            row = tk.Frame(self.side_frame, bg=bg, cursor="hand2")
            row.pack(fill="x")
            row._sid = sid 

            inner = tk.Frame(row, bg=bg)
            inner.pack(fill="x", padx=8, pady=4)

            tl = tk.Label(inner, text=ses["title"][:14], anchor="w",
                          font=T["font_bold"], fg=T["sidebar_text"], bg=bg)
            tl.pack(side="left")
            row._title = tl

            xb = tk.Label(inner, text="✕", font=("Microsoft YaHei UI", 7),
                          fg=T["sidebar_time"], bg=bg, cursor="hand2")
            xb.pack(side="right")

            prev = ses.get("last_msg", "")[:20]
            if prev:
                pl = tk.Label(inner, text=prev, anchor="w", font=T["font_small"],
                              fg=T["sidebar_time"], bg=bg)
                pl.pack(fill="x")
                row._preview = pl
            else:
                row._preview = None

            bind_targets = [row, inner, tl]
            if row._preview:
                bind_targets.append(row._preview)
            for w in bind_targets:
                w.bind("<Button-1>", lambda e, s=sid: self._switch(s))

            def on_enter(e, r=row, s=sid):
                if s != self.active:
                    r.configure(bg=T["sidebar_hover"])
                    set_bg(r, T["sidebar_hover"])

            def on_leave(e, r=row, s=sid):
                c = T["sidebar_active"] if s == self.active else T["sidebar_bg"]
                r.configure(bg=c)
                set_bg(r, c)

            row.bind("<Enter>", on_enter)
            row.bind("<Leave>", on_leave)
            inner.bind("<Enter>", on_enter)
            inner.bind("<Leave>", on_leave)
            xb.bind("<Button-1>", lambda e, s=sid: self._delete_session(s))

            if i < len(sids) - 1:
                tk.Frame(self.side_frame, bg=T["separator"], height=1).pack(fill="x", padx=6)

    @staticmethod
    def _flower(cv, cx, cy, size):
        r = size
        for a in (0, 90, 180, 270):
            rad = math.radians(a)
            ex = cx + int(r * 0.55 * math.cos(rad))
            ey = cy + int(r * 0.55 * math.sin(rad))
            cv.create_oval(ex - r * 0.35, ey - r * 0.35, ex + r * 0.35, ey + r * 0.35,
                           fill=T["accent_light"], outline="")
        cv.create_oval(cx - r * 0.2, cy - r * 0.2, cx + r * 0.2, cy + r * 0.2,
                       fill=T["gold"], outline="")

    def _build_main(self):
        main = tk.Frame(self.root, bg=T["bg"])
        main.pack(side="left", fill="both", expand=True)

        hdr = tk.Frame(main, bg=T["header_bg"], height=50)
        hdr.pack(fill="x"); hdr.pack_propagate(False)

        cv = tk.Canvas(hdr, width=36, height=50, bg=T["header_bg"], highlightthickness=0, bd=0)
        cv.pack(side="left", padx=(10, 0))
        self._flower(cv, 18, 25, 13)

        self.title_label = tk.Label(hdr, text=self.sessions[self.active]["title"],
                                     font=T["font_header"], fg="white", bg=T["header_bg"])
        self.title_label.pack(side="left", padx=6, pady=10)

        for txt, cmd in [("⚙", self._settings), ("✎", self._rename_dialog)]:
            tk.Button(hdr, text=txt, font=("Microsoft YaHei UI", 12),
                      fg="white", bg=T["header_bg"], bd=0,
                      activebackground=T["accent"], activeforeground="white",
                      cursor="hand2", command=cmd).pack(side="right", padx=4, pady=8)

        co = tk.Frame(main, bg=T["chat_bg"])
        co.pack(fill="both", expand=True, padx=1)

        self.chat_cv = tk.Canvas(co, bg=T["chat_bg"], highlightthickness=0)
        self.scrollbar = ttk.Scrollbar(co, orient="vertical", command=self.chat_cv.yview)
        self.msg_frame = tk.Frame(self.chat_cv, bg=T["chat_bg"])

        self.msg_frame.bind("<Configure>",
                            lambda e: self.chat_cv.configure(scrollregion=self.chat_cv.bbox("all")))
        self.cw = self.chat_cv.create_window((0, 0), window=self.msg_frame, anchor="nw")
        self.chat_cv.configure(yscrollcommand=self.scrollbar.set)
        self.chat_cv.pack(side="left", fill="both", expand=True)
        self.scrollbar.pack(side="right", fill="y")
        self.chat_cv.bind("<MouseWheel>", lambda e: self.chat_cv.yview_scroll(int(-e.delta / 120), "units"))
        self.chat_cv.bind("<Configure>", lambda e: self.chat_cv.itemconfig(self.cw, width=e.width))

        inf = tk.Frame(main, bg=T["bg"], height=72)
        inf.pack(fill="x", padx=8, pady=(4, 8)); inf.pack_propagate(False)

        self.input = tk.Text(inf, font=T["font_input"], bg=T["input_bg"], fg=T["input_fg"],
                             wrap="word", height=3, bd=0, relief="flat", padx=10, pady=8,
                             highlightthickness=1, highlightcolor=T["accent"],
                             highlightbackground=T["separator"])
        self.input.pack(side="left", fill="both", expand=True, padx=(0, 8))
        self.input.bind("<Return>", self._on_enter)
        self.input.bind("<Control-Return>", self._newline)

        self.send_btn = tk.Button(inf, text="发送 ↑", font=("Microsoft YaHei UI", 10, "bold"),
                                  bg=T["send_btn"], fg=T["send_btn_text"], bd=0, padx=16, pady=6,
                                  activebackground=T["send_btn_hover"],
                                  activeforeground=T["send_btn_text"],
                                  cursor="hand2", command=self._send)
        self.send_btn.pack(side="right", fill="y")

        sf = tk.Frame(main, bg=T["status_bg"], height=26)
        sf.pack(fill="x"); sf.pack_propagate(False)
        self.status_lbl = tk.Label(sf, text="就绪", font=T["font_small"],
                                    fg=T["status_fg"], bg=T["status_bg"], anchor="w")
        self.status_lbl.pack(side="left", padx=10)

        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _chat_w(self):
        w = self.chat_cv.winfo_width()
        return max(w - 20, 500)

    def _scroll(self):
        self.root.after(30, lambda: self.chat_cv.yview_moveto(1.0))

    def _status(self, text, err=False):
        self.status_lbl.configure(text=text, fg=T["error_fg"] if err else T["status_fg"])

    def _clear_chat(self):
        self.bubble = None
        self.accum = ""
        self.chat_cv.delete(self.cw)
        self.msg_frame.destroy()
        self.msg_frame = tk.Frame(self.chat_cv, bg=T["chat_bg"])
        self.cw = self.chat_cv.create_window((0, 0), window=self.msg_frame, anchor="nw")
        self.chat_cv.itemconfig(self.cw, width=self._chat_w())
        self.msg_frame.bind("<Configure>",
                            lambda e: self.chat_cv.configure(scrollregion=self.chat_cv.bbox("all")))

    def _load_history(self, sid):
        msgs = self.store.get(sid)
        if not msgs:
            return
        w = self._chat_w()
        for is_user, text, ts in msgs:
            Bubble(self.msg_frame, text, is_user, ts, w)
        self._scroll()

    def _show_bubble(self, text, is_user, ts):
        Bubble(self.msg_frame, text, is_user, ts, self._chat_w())
        self._scroll()

    def _on_enter(self, event):
        if not (event.state & 0x4):
            self._send()
        return "break"

    def _newline(self, event):
        self.input.insert(tk.INSERT, "\n")
        return "break"

    def _on_close(self):
        self.root.destroy()

    def _settings(self):
        SettingsDialog(self.root, self.cfg, lambda: self._status("设置已保存"))

    def _rename_dialog(self):
        sid = self.active
        if not sid: return
        old = self.sessions[sid]["title"]
        dlg = tk.Toplevel(self.root)
        dlg.title("重命名"); dlg.geometry("300x120")
        dlg.configure(bg=T["bg"]); dlg.transient(self.root); dlg.grab_set()
        self.root.update_idletasks()
        x = self.root.winfo_x() + (self.root.winfo_width() - 300) // 2
        y = self.root.winfo_y() + (self.root.winfo_height() - 120) // 2
        dlg.geometry(f"+{x}+{y}")
        tk.Label(dlg, text="会话名称:", font=T["font"], bg=T["bg"]).pack(padx=15, pady=(15, 5))

        def do():
            t = v.get().strip()
            if t:
                self._rename(sid, t)
            dlg.destroy()

        v = tk.StringVar(value=old)
        e = ttk.Entry(dlg, textvariable=v, width=35)
        e.pack(padx=15, pady=5); e.select_range(0, "end"); e.focus_set()
        e.bind("<Return>", lambda ev: do())
        bf = tk.Frame(dlg, bg=T["bg"]); bf.pack(pady=5)
        for txt, cmd, clr in [("取消", dlg.destroy, "#999"), ("确定", do, T["accent"])]:
            btn = tk.Label(bf, text=txt, font=T["font_bold"], fg="white", bg=clr,
                           padx=14, pady=4, cursor="hand2")
            btn.pack(side="right" if txt == "确定" else "left", padx=5)
            btn.bind("<Button-1>", lambda e, c=cmd: c())
            btn.bind("<Enter>", lambda e, b=btn, c=clr: b.configure(bg=T["accent_dark"] if c == T["accent"] else "#777"))
            btn.bind("<Leave>", lambda e, b=btn, c=clr: b.configure(bg=clr))

    def _send(self):
        text = self.input.get("1.0", "end-1c").strip()
        if not text:
            return

        api_key = self.cfg.get("api_key", "")
        if not api_key:
            messagebox.showwarning("未配置", "请先点击 ⚙ 设置 API Key")
            return

        if not self.active or self.active not in self.sessions:
            sid = self._new_sid()
            self.sessions[sid] = {"title": text[:12], "last_msg": "", "updated_at": datetime.now().isoformat()}
            save_json(SESSIONS_FILE, self.sessions)
            self.active = sid
            self.title_label.configure(text=text[:12])
            self._refresh_side()

        self.input.delete("1.0", "end")

        if self.sessions[self.active]["title"] == "新对话":
            self.sessions[self.active]["title"] = text[:12]
            self.title_label.configure(text=text[:12])
            save_json(SESSIONS_FILE, self.sessions)
            self._refresh_side()

        self.sessions[self.active]["updated_at"] = datetime.now().isoformat()
        save_json(SESSIONS_FILE, self.sessions)

        ts = datetime.now().strftime("%H:%M")
        self.store.add(self.active, True, text, self.sessions)
        self._show_bubble(text, True, ts)

        self.accum = ""
        self.bubble = Bubble(self.msg_frame, " ", False, ts, self._chat_w())
        self._scroll()
        self._status("等待回复...")

        base_url = self.cfg.get("base_url", "http://localhost:6185")
        username = self.cfg.get("username", "user")
        threading.Thread(target=sse_thread,
                         args=(api_key, text, username, self.active, base_url, self.q),
                         daemon=True).start()

    def _poll(self):
        try:
            while True:
                msg = self.q.get_nowait()
                tp = msg["type"]

                if tp == "chunk":
                    self.accum += msg["text"]
                    if self.bubble:
                        self.bubble.set_text(self.accum, self._chat_w())
                        self.bubble.set_timestamp(datetime.now().strftime("%H:%M"))
                    self._scroll()

                elif tp == "done":
                    if self.accum:
                        self.store.add(self.active, False, self.accum, self.sessions)
                        self.sessions[self.active]["last_msg"] = self.accum[:50]
                        self.sessions[self.active]["updated_at"] = datetime.now().isoformat()
                        if self.sessions[self.active]["title"] == "新对话":
                            t = self.accum.strip()[:12]
                            if t:
                                self.sessions[self.active]["title"] = t
                                self.title_label.configure(text=t)
                        save_json(SESSIONS_FILE, self.sessions)
                        self._refresh_side()
                    self.bubble = None
                    self.accum = ""
                    self._status("就绪")

                elif tp == "error":
                    err = tk.Label(self.msg_frame, text=f"⚠ {msg['text']}",
                                   font=T["font_small"], fg=T["error_fg"],
                                   bg=T["chat_bg"], wraplength=self._chat_w() - 40,
                                   justify="left")
                    err.pack(fill="x", padx=20, pady=5)
                    self._scroll()
                    self.bubble = None
                    self.accum = ""
                    self._status(msg["text"], err=True)

        except queue.Empty:
            pass
        except Exception:
            pass  

        self.root.after(50, self._poll)

def main():
    root = tk.Tk()
    App(root)
    root.mainloop()

if __name__ == "__main__":
    main()
