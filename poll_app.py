#!/usr/bin/env python3
"""
📅 會議／飯局時間統計問卷 — Meeting Poll
=========================================
免登入 · 選類型(會議/飯局) · 日期範圍 · 時長(小時)
可掛載於 /meeting-poll/ 子路徑
"""
import json, sqlite3, uuid, datetime, os, math
from pathlib import Path
from urllib.parse import quote
from datetime import date, timedelta

from fastapi import APIRouter, FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse

# ── Config ────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "meeting_poll.db"
DATA_DIR.mkdir(exist_ok=True)

# Routing prefix — set before registering routes when mounting under sub-path
PREFIX = os.environ.get("MEETING_POLL_PREFIX", "")

def p(path: str) -> str:
    """Prefix a path if running under sub-path."""
    if not path.startswith("/"):
        path = "/" + path
    return PREFIX + path

# ── Router & App ──────────────────────────────────────────
router = APIRouter()
app = FastAPI(title="Meeting Poll", version="2.0")

# ── DB Init ────────────────────────────────────────────────

def get_db():
    db = sqlite3.connect(str(DB_PATH))
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    return db

def init_db():
    db = get_db()
    db.executescript("""
        CREATE TABLE IF NOT EXISTS polls (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            description TEXT DEFAULT '',
            poll_type TEXT NOT NULL DEFAULT '會議',
            date_from TEXT NOT NULL,
            date_to TEXT NOT NULL,
            time_start TEXT NOT NULL DEFAULT '09:00',
            time_end TEXT NOT NULL DEFAULT '17:00',
            duration_hours REAL NOT NULL DEFAULT 1.0,
            admin_token TEXT NOT NULL,
            created_at TEXT DEFAULT (datetime('now', '+8 hours'))
        );
        CREATE TABLE IF NOT EXISTS time_slots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            poll_id TEXT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
            slot_date TEXT NOT NULL,
            time_start TEXT NOT NULL,
            time_end TEXT NOT NULL,
            sort_order INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS respondents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            poll_id TEXT NOT NULL REFERENCES polls(id) ON DELETE CASCADE,
            name TEXT NOT NULL,
            note TEXT DEFAULT '',
            created_at TEXT DEFAULT (datetime('now', '+8 hours'))
        );
        CREATE TABLE IF NOT EXISTS responses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            respondent_id INTEGER NOT NULL REFERENCES respondents(id) ON DELETE CASCADE,
            time_slot_id INTEGER NOT NULL REFERENCES time_slots(id) ON DELETE CASCADE,
            status TEXT NOT NULL CHECK(status IN ('yes','no'))
        );
        CREATE INDEX IF NOT EXISTS idx_responses_rs ON responses(respondent_id);
        CREATE INDEX IF NOT EXISTS idx_responses_ts ON responses(time_slot_id);
        CREATE INDEX IF NOT EXISTS idx_time_slots_poll ON time_slots(poll_id);
        CREATE INDEX IF NOT EXISTS idx_respondents_poll ON respondents(poll_id);
    """)
    db.commit()
    db.close()

init_db()

# ── Helpers ───────────────────────────────────────────────

def gen_token():
    return uuid.uuid4().hex[:12]

def generate_slots(date_from: str, date_to: str, t_start: str, t_end: str, duration_h: float):
    """Generate time slots for each date in range with given duration."""
    slots = []
    d_from = date.fromisoformat(date_from)
    d_to = date.fromisoformat(date_to)
    hs, ms = map(int, t_start.split(":"))
    he, me = map(int, t_end.split(":"))
    start_min = hs * 60 + ms
    end_min = he * 60 + me
    dur_min = int(duration_h * 60)
    
    current = d_from
    sort = 0
    while current <= d_to:
        weekday = current.weekday()
        wd = ["一","二","三","四","五","六","日"][weekday]
        t = start_min
        while t + dur_min <= end_min:
            sh, sm = divmod(t, 60)
            eh, em = divmod(t + dur_min, 60)
            slot_start = f"{sh:02d}:{sm:02d}"
            slot_end = f"{eh:02d}:{em:02d}"
            slots.append({
                "slot_date": current.isoformat(),
                "time_start": slot_start,
                "time_end": slot_end,
                "weekday": wd,
                "sort_order": sort
            })
            sort += 1
            t += dur_min  # non-overlapping slots
        current += timedelta(days=1)
    return slots

def fmt_time(t: str) -> str:
    """Remove leading zero from hour for display."""
    h, m = t.split(":")
    return f"{int(h)}:{m}"

DURATION_OPTIONS = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0]

# ── CSS ───────────────────────────────────────────────────

CSS = """<style>
* { margin:0; padding:0; box-sizing:border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       background: #0d1117; color: #e6edf3; min-height: 100vh; }
.container { max-width: 1024px; margin: 0 auto; padding: 20px; }
h1 { font-size: 1.8rem; color: #58a6ff; margin-bottom: 8px; }
h2 { font-size: 1.3rem; color: #c9d1d9; margin: 24px 0 12px; }
p { color: #8b949e; margin-bottom: 16px; line-height: 1.6; }
.card { background: #161b22; border: 1px solid #30363d; border-radius: 8px;
        padding: 20px; margin-bottom: 16px; }
input[type=text], input[type=date], input[type=time], input[type=number],
textarea, select { width:100%; padding:10px 12px; font-size:16px; border:1px solid #30363d;
    border-radius:6px; background:#0d1117; color:#e6edf3; margin-bottom:12px; }
input:focus, select:focus { outline:none; border-color:#58a6ff; }
select { cursor: pointer; }
.btn { display:inline-block; padding:10px 24px; font-size:16px; font-weight:600;
       border:none; border-radius:6px; cursor:pointer; text-decoration:none; }
.btn-primary { background:#238636; color:#fff; }
.btn-primary:hover { background:#2ea043; }
.btn-secondary { background:#21262d; color:#c9d1d9; border:1px solid #30363d; }
.btn-secondary:hover { background:#30363d; }
.btn-danger { background:#da3633; color:#fff; }
.btn-sm { padding:6px 14px; font-size:14px; }
.text-center { text-align:center; }
.mt-12 { margin-top:12px; }
.mt-20 { margin-top:20px; }
.grid-label { font-weight:600; color:#c9d1d9; margin-bottom:8px; }

/* ── Type toggle ── */
.type-toggle { display:flex; gap:12px; margin-bottom:16px; }
.type-btn { flex:1; padding:14px; border:2px solid #30363d; border-radius:8px;
    background:#0d1117; cursor:pointer; text-align:center; transition:all .15s; }
.type-btn.selected { border-color:#58a6ff; background:#1c2128; }
.type-btn .icon { font-size:28px; display:block; margin-bottom:4px; }
.type-btn .label { font-size:15px; font-weight:600; }
.type-btn .desc { font-size:12px; color:#8b949e; margin-top:2px; }
.type-radio { display:none; }

/* ── Slot Grid ── */
.slot-grid { overflow-x:auto; }
.slot-grid table { width:100%; border-collapse:collapse; min-width:600px; }
.slot-grid th, .slot-grid td { padding:6px 4px; border:1px solid #30363d;
    text-align:center; font-size:12px; white-space:nowrap; }
.slot-grid th { background:#1c2128; color:#8b949e; font-weight:600; }
.slot-grid .name-col { text-align:left; padding-left:8px; min-width:70px;
    font-weight:600; color:#c9d1d9; }
.yes-cell { background:#1b4a1b; color:#3fb950; font-size:14px; }
.no-cell { background:#4a1b1b; color:#f85149; font-size:14px; }
.empty-cell { background:#0d1117; }
.count-cell { font-weight:700; font-size:13px; }
.count-yes { color:#3fb950; }

/* ── Radio toggle ── */
.radio-group { display:flex; justify-content:center; gap:3px; }
.radio-group label { cursor:pointer; padding:3px 6px; border-radius:3px;
    font-size:11px; font-weight:600; transition:all .15s; }
.radio-yes { color:#3fb950; background:transparent; border:1px solid #3fb950; }
.radio-no { color:#f85149; background:transparent; border:1px solid #f85149; }
.radio-group input:checked + .radio-yes { background:#1b4a1b; }
.radio-group input:checked + .radio-no { background:#4a1b1b; }
.radio-group input { display:none; }

/* ── Legend ── */
.legend { display:flex; gap:16px; margin:12px 0; flex-wrap:wrap; }
.legend-item { display:flex; align-items:center; gap:6px; font-size:13px; }
.legend-dot { width:16px; height:16px; border-radius:3px; display:inline-block; }
.legend-dot.yes { background:#1b4a1b; }
.legend-dot.no { background:#4a1b1b; }
.legend-dot.empty { background:#0d1117; border:1px solid #30363d; }

/* ── Admin nav ── */
.admin-nav { display:flex; gap:8px; margin-bottom:16px; flex-wrap:wrap; }
.stat-card { background:#161b22; border:1px solid #30363d; border-radius:8px;
    padding:16px; text-align:center; flex:1; min-width:120px; }
.stat-card .num { font-size:1.8rem; font-weight:700; color:#58a6ff; }
.stat-card .lbl { font-size:12px; color:#8b949e; margin-top:4px; }
.tag { display:inline-block; padding:2px 8px; border-radius:12px;
    font-size:12px; font-weight:600; }
.tag-meeting { background:#1b4a1b; color:#3fb950; }
.tag-dinner { background:#4a1b6b; color:#d2a8ff; }

@media (max-width:640px) {
    .container { padding:12px; }
    h1 { font-size:1.4rem; }
    .slot-grid table { min-width:auto; font-size:11px; }
    .slot-grid th, .slot-grid td { padding:3px 2px; }
    .radio-group label { padding:2px 4px; font-size:10px; }
    .stat-card .num { font-size:1.4rem; }
}
</style>"""

# ── Render page ───────────────────────────────────────────

def render_page(title, body, extra=""):
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang=zh-TW><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{title} — Meeting Poll</title>{CSS}{extra}</head>
<body><div class=container>{body}</div></body></html>""")

# ── Routes ────────────────────────────────────────────────

@router.get("/", response_class=HTMLResponse)
async def home(request: Request):
    body = f"""
    <h1>📅 會議／飯局時間統計</h1>
    <p>建立免登入問卷，讓參與者勾選可參加時段，系統自動統計最佳時間。</p>
    <div class=card>
        <form method=post action={p('/create')}>
            <div class=grid-label>📌 活動名稱</div>
            <input type=text name=title placeholder="e.g. Q3 地熱開發進度會議" required>

            <div class=grid-label>📖 說明（選填）</div>
            <textarea name=desc placeholder="地點、議程、注意事項等" rows=2></textarea>

            <div class=grid-label>🎯 類型</div>
            <div class=type-toggle id=typeToggle>
                <label class="type-btn selected" data-type=會議 onclick="selectType('會議')">
                    <input type=radio name=poll_type value=會議 checked class=type-radio>
                    <span class=icon>📋</span>
                    <span class=label>會議</span>
                    <span class=desc>上班時間 09:00-17:00</span>
                </label>
                <label class=type-btn data-type=飯局 onclick="selectType('飯局')">
                    <input type=radio name=poll_type value=飯局 class=type-radio>
                    <span class=icon>🍽️</span>
                    <span class=label>飯局</span>
                    <span class=desc>午宴或晚宴時段</span>
                </label>
            </div>

            <div class=grid-label>📅 日期範圍</div>
            <div style=display:flex;gap:8px;flex-wrap:wrap>
                <input type=date name=date_from id=dateFrom required style=flex:1;min-width:140px>
                <span style="padding:8px 0;color:#8b949e">至</span>
                <input type=date name=date_to id=dateTo required style=flex:1;min-width:140px>
            </div>

            <div class=grid-label>⏰ 每日時間範圍</div>
            <div style=display:flex;gap:8px;flex-wrap:wrap>
                <input type=time name=time_start id=timeStart value=09:00 style=flex:1;min-width:100px>
                <span style="padding:8px 0;color:#8b949e">至</span>
                <input type=time name=time_end id=timeEnd value=17:00 style=flex:1;min-width:100px>
            </div>

            <div class=grid-label>⏱️ 活動時長</div>
            <select name=duration_hours id=durationSelect>
                <option value=0.5>30 分鐘</option>
                <option value=1.0 selected>1 小時</option>
                <option value=1.5>1.5 小時</option>
                <option value=2.0>2 小時</option>
                <option value=2.5>2.5 小時</option>
                <option value=3.0>3 小時</option>
                <option value=4.0>4 小時</option>
            </select>
            <p style=font-size:13px;color:#8b949e>
                系統將自動為範圍內每一天建立以此時長分割的時段
            </p>

            <button type=submit class="btn btn-primary" style=margin-top:8px>📋 建立問卷 →</button>
        </form>
    </div>
    <p class=text-center><a href={p('/polls')} style=color:#58a6ff>查看所有問卷 →</a></p>

    <script>
    const today = new Date();
    const tomorrow = new Date(today); tomorrow.setDate(today.getDate()+1);
    const nextWeek = new Date(today); nextWeek.setDate(today.getDate()+14);
    document.getElementById('dateFrom').value = tomorrow.toISOString().slice(0,10);
    document.getElementById('dateTo').value = nextWeek.toISOString().slice(0,10);

    function selectType(t) {{
        document.querySelectorAll('.type-btn').forEach(b => {{
            b.classList.toggle('selected', b.dataset.type === t);
            b.querySelector('input').checked = b.dataset.type === t;
        }});
        if (t === '飯局') {{
            document.getElementById('timeStart').value = '11:30';
            document.getElementById('timeEnd').value = '13:30';
            document.getElementById('durationSelect').value = '1.5';
        }} else {{
            document.getElementById('timeStart').value = '09:00';
            document.getElementById('timeEnd').value = '17:00';
            document.getElementById('durationSelect').value = '1.0';
        }}
    }}
    </script>"""
    return render_page("會議／飯局時間統計", body)


@router.post("/create")
async def create_poll(request: Request):
    form = await request.form()
    title = form.get("title", "").strip()
    if not title:
        return RedirectResponse(p("/"), status_code=303)

    poll_id = uuid.uuid4().hex[:8]
    admin_token = gen_token()
    poll_type = form.get("poll_type", "會議")
    date_from = form.get("date_from", "")
    date_to = form.get("date_to", "")
    time_start = form.get("time_start", "09:00")
    time_end = form.get("time_end", "17:00")
    duration_h = float(form.get("duration_hours", 1.0))
    description = form.get("desc", "").strip()

    # Generate slots
    slots = generate_slots(date_from, date_to, time_start, time_end, duration_h)

    db = get_db()
    try:
        db.execute("""INSERT INTO polls
            (id, title, description, poll_type, date_from, date_to,
             time_start, time_end, duration_hours, admin_token)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (poll_id, title, description, poll_type, date_from, date_to,
             time_start, time_end, duration_h, admin_token))
        for s in slots:
            db.execute("""INSERT INTO time_slots
                (poll_id, slot_date, time_start, time_end, sort_order)
                VALUES (?, ?, ?, ?, ?)""",
                (poll_id, s["slot_date"], s["time_start"], s["time_end"], s["sort_order"]))
        db.commit()
    finally:
        db.close()

    return RedirectResponse(p(f"/poll/{poll_id}?admin={admin_token}"), status_code=303)


@router.get("/poll/{poll_id}", response_class=HTMLResponse)
async def view_poll(poll_id: str, request: Request, admin: str = "", name: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return render_page("問卷不存在", f"<h1>❌ 問卷不存在</h1><p><a href={p('/')} style=color:#58a6ff>建立新問卷</a></p>")

        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY sort_order", (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at", (poll_id,)).fetchall()
        is_admin = admin == poll["admin_token"]

        # Response matrix
        responses = {}
        for r in db.execute(
            "SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
            "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
            "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            responses[f"{r['rid']}:{r['time_slot_id']}"] = r["status"]

        type_tag = f'<span class="tag tag-{"meeting" if poll["poll_type"]=="會議" else "dinner"}">{poll["poll_type"]}</span>'
        dur_text = f'{poll["duration_hours"]:.1f}小時'.replace('.0小時', '小時')
        html = f"""
        <h1>📅 {poll['title']} {type_tag}</h1>
        <p>{poll['description'] or '請勾選您可以參加的時段'}</p>
        <p style=font-size:14px;color:#8b949e>
            📅 {poll['date_from']} ~ {poll['date_to']} ·
            ⏰ {fmt_time(poll['time_start'])}-{fmt_time(poll['time_end'])} ·
            ⏱️ {dur_text} · 共 {len(slots)} 時段
        </p>
        """

        if is_admin:
            admin_url = p(f"/poll/{poll_id}?admin={admin}")
            results_url = p(f"/results/{poll_id}?admin={admin}")
            public_url = p(f"/poll/{poll_id}")
            html += f"""
            <div class=admin-nav>
                <a href={admin_url} class="btn btn-secondary btn-sm">📋 填寫問卷</a>
                <a href={results_url} class="btn btn-secondary btn-sm">📊 查看統計</a>
                <a href={p('/manage/'+poll_id+'?admin='+admin)} class="btn btn-secondary btn-sm">⚙️ 管理</a>
            </div>
            <div class=stat-card>
                <div class=num>{len(respondents)}</div>
                <div class=lbl>已填寫人數</div>
            </div>
            <p style=font-size:14px;color:#8b949e>
                🔗 分享：<code style="background:#0d1117;padding:2px 6px;border-radius:3px">{public_url}</code><br>
                🔑 管理：<code style="background:#0d1117;padding:2px 6px;border-radius:3px">{admin_url}</code>
            </p>
            """

        # ── Fill Form ──
        already_submitted = name and any(r["name"] == name for r in respondents)

        html += '<div class=card>'
        if name and not already_submitted:
            html += f'<p>填寫者：<strong>{name}</strong></p>'
            html += f'<form method=post action={p("/submit/"+poll_id)}>'
            html += f'<input type=hidden name=name value="{name}">'
        elif not name:
            html += f'<form onsubmit="event.preventDefault();window.location.href=this.action+\'?name=\'+encodeURIComponent(this.name.value)">'
            html += f'<div class=grid-label>您的姓名</div>'
            html += '<div style=display:flex;gap:8px>'
            html += '<input type=text name=name placeholder="請輸入姓名" required style="flex:1;margin:0">'
            html += f'<button type=submit class="btn btn-primary btn-sm">開始填寫 →</button>'
            html += '</div>'
            html += '</form>'
        elif already_submitted:
            html += f'<p>✅ 您已填寫過此問卷。若需修改請聯繫管理員。</p>'

        if name and not already_submitted:
            # Group slots by date
            html += '<div class=slot-grid><table><thead><tr><th class=name-col>時段</th>'
            current_date = None
            for s in slots:
                if s["slot_date"] != current_date:
                    current_date = s["slot_date"]
                    d = date.fromisoformat(current_date)
                    weekday = ["一","二","三","四","五","六","日"][d.weekday()]
                    html += f'<th colspan=3>{current_date} (週{weekday})</th>'
            html += '</tr><tr><th class=name-col></th>'
            for s in slots:
                html += f'<th colspan=2>{s["time_start"]}-{s["time_end"]}</th>'
            html += '</tr></thead><tbody>'

            # Show existing respondents
            for r in respondents:
                html += f'<tr><td class=name-col>{r["name"]}</td>'
                for s in slots:
                    st = responses.get(f"{r['id']}:{s['id']}", "")
                    cls = "yes-cell" if st == "yes" else ("no-cell" if st == "no" else "empty-cell")
                    val = "✓" if st == "yes" else ("✗" if st == "no" else "-")
                    html += f'<td class={cls}>{val}</td>'
                html += '</tr>'

            # Current user row
            html += f'<tr><td class=name-col style="background:#1c2128">{name} <span style=color:#8b949e>(你)</span></td>'
            for s in slots:
                html += '<td class=empty-cell>'
                html += '<div class=radio-group>'
                html += f'<label><input type=radio name=slot_{s["id"]} value=yes><span class=radio-yes>○能</span></label>'
                html += f'<label><input type=radio name=slot_{s["id"]} value=no checked><span class=radio-no>✗不能</span></label>'
                html += '</div></td>'
            html += '</tr>'
            html += '</tbody></table></div>'
            html += f'<div class=mt-20><button type=submit class="btn btn-primary">📤 送出問卷</button></div>'
            html += '</form>'

        html += '</div>'
        html += f'<p class=text-center><a href={p("/")} style=color:#58a6ff>建立新問卷 →</a></p>'
        return render_page(poll["title"], html)
    finally:
        db.close()


@router.post("/submit/{poll_id}")
async def submit_response(poll_id: str, request: Request):
    form = await request.form()
    name = form.get("name", "").strip()
    if not name:
        return RedirectResponse(p(f"/poll/{poll_id}"), status_code=303)

    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return RedirectResponse(p("/"), status_code=303)

        existing = db.execute("SELECT id FROM respondents WHERE poll_id = ? AND name = ?",
                             (poll_id, name)).fetchone()
        if existing:
            respondent_id = existing["id"]
            db.execute("DELETE FROM responses WHERE respondent_id = ?", (respondent_id,))
        else:
            cur = db.execute("INSERT INTO respondents (poll_id, name) VALUES (?, ?)",
                           (poll_id, name))
            respondent_id = cur.lastrowid

        slots = db.execute("SELECT id FROM time_slots WHERE poll_id = ?", (poll_id,)).fetchall()
        for s in slots:
            val = form.get(f"slot_{s['id']}")
            if val in ("yes", "no"):
                db.execute("INSERT INTO responses (respondent_id, time_slot_id, status) VALUES (?, ?, ?)",
                          (respondent_id, s["id"], val))
        db.commit()
    finally:
        db.close()

    return RedirectResponse(p(f"/poll/{poll_id}?name={quote(name)}&submitted=1"), status_code=303)


@router.get("/results/{poll_id}", response_class=HTMLResponse)
async def view_results(poll_id: str, request: Request, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return render_page("問卷不存在", "<h1>❌ 問卷不存在</h1>")
        if admin != poll["admin_token"]:
            return render_page("權限不足", "<h1>🔒 需要管理權限</h1>")

        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY sort_order", (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at", (poll_id,)).fetchall()

        responses = {}
        for r in db.execute(
            "SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
            "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
            "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            responses[f"{r['rid']}:{r['time_slot_id']}"] = r["status"]

        # Per-slot counts
        slot_counts = {}
        for s in slots:
            yes_count = sum(1 for r in respondents if responses.get(f"{r['id']}:{s['id']}") == "yes")
            total = sum(1 for r in respondents if f"{r['id']}:{s['id']}" in responses)
            slot_counts[s["id"]] = {"yes": yes_count, "total": total}

        type_tag = f'<span class="tag tag-{"meeting" if poll["poll_type"]=="會議" else "dinner"}">{poll["poll_type"]}</span>'
        dur_text = f'{poll["duration_hours"]:.1f}小時'.replace('.0小時', '小時')
        html = f"""
        <h1>📊 {poll['title']} {type_tag} — 統計</h1>
        <div class=admin-nav>
            <a href={p('/poll/'+poll_id+'?admin='+admin)} class="btn btn-secondary btn-sm">📋 填寫</a>
            <a href={p('/manage/'+poll_id+'?admin='+admin)} class="btn btn-secondary btn-sm">⚙️ 管理</a>
        </div>
        <p style=font-size:14px;color:#8b949e>
            📅 {poll['date_from']} ~ {poll['date_to']} · ⏱️ {dur_text} · {len(slots)} 時段
        </p>
        <div class=legend>
            <div class=legend-item><span class=legend-dot yes></span> 可參加</div>
            <div class=legend-item><span class=legend-dot no></span> 不可參加</div>
            <div class=legend-item><span class=legend-dot empty></span> 未填寫</div>
        </div>
        """
        # Stats
        html += '<div style=display:flex;gap:12px;flex-wrap:wrap;margin-bottom:16px>'
        html += f'<div class=stat-card><div class=num>{len(respondents)}</div><div class=lbl>填寫人數</div></div>'
        html += f'<div class=stat-card><div class=num>{len(slots)}</div><div class=lbl>時段數</div></div>'

        if slots:
            best = max(slots, key=lambda s: slot_counts[s["id"]]["yes"])
            bc = slot_counts[best["id"]]
            d = date.fromisoformat(best["slot_date"])
            wd = ["一","二","三","四","五","六","日"][d.weekday()]
            html += f'<div class=stat-card><div class=num style=color:#3fb950>{bc["yes"]}/{bc["total"]}</div>'
            html += f'<div class=lbl>🏆 最佳：{d.isoformat()}({wd}) {fmt_time(best["time_start"])}-{fmt_time(best["time_end"])}</div></div>'
        html += '</div>'

        # Grid table
        html += '<div class=slot-grid><table><thead><tr><th class=name-col>時段</th>'
        for r in respondents:
            html += f'<th class=name-col>{r["name"]}</th>'
        html += '<th style=color:#3fb950>可參加</th></tr></thead><tbody>'

        for s in slots:
            d = date.fromisoformat(s["slot_date"])
            wd = ["一","二","三","四","五","六","日"][d.weekday()]
            html += f'<tr><td class=name-col>{d.isoformat()}({wd})<br><span style=font-weight:400>{s["time_start"]}-{s["time_end"]}</span></td>'
            for r in respondents:
                st = responses.get(f"{r['id']}:{s['id']}")
                cls = "yes-cell" if st == "yes" else ("no-cell" if st == "no" else "empty-cell")
                val = "✓" if st == "yes" else ("✗" if st == "no" else "-")
                html += f'<td class={cls}>{val}</td>'
            sc = slot_counts[s["id"]]
            html += f'<td class="count-cell count-yes">{sc["yes"]}/{sc["total"]}</td></tr>'

        html += '</tbody></table></div>'
        html += f'<div class=mt-20><a href={p("/api/results/"+poll_id+"?admin="+admin)} class="btn btn-secondary btn-sm">📥 匯出 JSON</a></div>'
        return render_page(f"統計 — {poll['title']}", html)
    finally:
        db.close()


@router.get("/manage/{poll_id}", response_class=HTMLResponse)
async def manage_poll(poll_id: str, request: Request, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return render_page("權限不足", "<h1>🔒 需要管理權限</h1>")

        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY sort_order", (poll_id,)).fetchall()
        type_tag = f'<span class="tag tag-{"meeting" if poll["poll_type"]=="會議" else "dinner"}">{poll["poll_type"]}</span>'

        dur_text = f'{poll["duration_hours"]:.1f}小時'.replace('.0小時', '小時')
        html = f"""
        <h1>⚙️ 管理 — {poll['title']} {type_tag}</h1>
        <div class=admin-nav>
            <a href={p('/poll/'+poll_id+'?admin='+admin)} class="btn btn-secondary btn-sm">📋 填寫</a>
            <a href={p('/results/'+poll_id+'?admin='+admin)} class="btn btn-secondary btn-sm">📊 統計</a>
        </div>
        <div class=card>
            <p style=font-size:14px;color:#8b949e>
                📅 {poll['date_from']} ~ {poll['date_to']} · ⏱️ {dur_text}
            </p>
            <h2>現有時段 ({len(slots)})</h2>
            <table style=width:100%;border-collapse:collapse>
            <tr style=background:#1c2128>
                <th style=padding:8px;text-align:left;border:1px solid #30363d>日期</th>
                <th style=padding:8px;text-align:left;border:1px solid #30363d>時間</th>
                <th style=padding:8px;text-align:left;border:1px solid #30363d>操作</th>
            </tr>
        """
        for s in slots:
            d = date.fromisoformat(s["slot_date"])
            wd = ["一","二","三","四","五","六","日"][d.weekday()]
            html += f'<tr><td style=padding:8px;border:1px solid #30363d>{d.isoformat()} ({wd})</td>'
            html += f'<td style=padding:8px;border:1px solid #30363d>{s["time_start"]}-{s["time_end"]}</td>'
            html += f'<td style=padding:8px;border:1px solid #30363d>'
            html += f'<form method=post action={p("/delete-slot/"+poll_id)} style=display:inline>'
            html += f'<input type=hidden name=slot_id value={s["id"]}>'
            html += f'<input type=hidden name=admin value={admin}>'
            html += f'<button class="btn btn-danger btn-sm">刪除</button></form></td></tr>'

        html += '</table></div>'
        html += f'<div class=card><h2>🗑️ 危險區域</h2>'
        html += f'<form method=post action={p("/delete-poll/"+poll_id)} onsubmit="return confirm(\'確定刪除整份問卷？資料將永久遺失！\')">'
        html += f'<input type=hidden name=admin value={admin}>'
        html += f'<button class="btn btn-danger">🗑️ 刪除整份問卷</button></form></div>'
        html += f'<p class=text-center><a href={p("/polls")} style=color:#58a6ff>所有問卷 →</a></p>'
        return render_page(f"管理 — {poll['title']}", html)
    finally:
        db.close()


@router.post("/delete-slot/{poll_id}")
async def delete_slot(poll_id: str, request: Request):
    form = await request.form()
    admin = form.get("admin", "")
    slot_id = int(form.get("slot_id", 0))
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return RedirectResponse(p("/"), status_code=303)
        db.execute("DELETE FROM responses WHERE time_slot_id = ?", (slot_id,))
        db.execute("DELETE FROM time_slots WHERE id = ?", (slot_id,))
        db.commit()
    finally:
        db.close()
    return RedirectResponse(p(f"/manage/{poll_id}?admin={admin}"), status_code=303)


@router.post("/delete-poll/{poll_id}")
async def delete_poll(poll_id: str, request: Request):
    form = await request.form()
    admin = form.get("admin", "")
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return RedirectResponse(p("/"), status_code=303)
        db.execute("DELETE FROM responses WHERE time_slot_id IN (SELECT id FROM time_slots WHERE poll_id = ?)", (poll_id,))
        db.execute("DELETE FROM time_slots WHERE poll_id = ?", (poll_id,))
        db.execute("DELETE FROM respondents WHERE poll_id = ?", (poll_id,))
        db.execute("DELETE FROM polls WHERE id = ?", (poll_id,))
        db.commit()
    finally:
        db.close()
    return RedirectResponse(p("/polls"), status_code=303)


@router.get("/polls", response_class=HTMLResponse)
async def list_polls(request: Request):
    db = get_db()
    try:
        polls = db.execute("""
            SELECT p.id, p.title, p.poll_type, p.date_from, p.date_to, p.created_at,
                   (SELECT COUNT(*) FROM respondents WHERE poll_id = p.id) as resp_count,
                   (SELECT COUNT(*) FROM time_slots WHERE poll_id = p.id) as slot_count
            FROM polls p ORDER BY p.created_at DESC
        """).fetchall()

        html = f"""
        <h1>📋 所有問卷</h1>
        <p><a href={p('/')} class="btn btn-primary">＋ 建立新問卷</a></p>
        """
        if not polls:
            html += '<p style=color:#8b949e>尚未建立任何問卷</p>'
        else:
            for pp in polls:
                tag = f'<span class="tag tag-{"meeting" if pp["poll_type"]=="會議" else "dinner"}">{pp["poll_type"]}</span>'
                html += f"""
                <div class=card>
                    <h2 style=margin:0;font-size:1.1rem>{pp['title']} {tag}</h2>
                    <p style=font-size:13px;color:#8b949e>
                        📅 {pp['date_from']}~{pp['date_to']} · {pp['slot_count']} 時段 · {pp['resp_count']} 人填寫 · {pp['created_at']}
                    </p>
                    <a href={p('/poll/'+pp['id'])} class="btn btn-secondary btn-sm">📋 填寫</a>
                </div>"""
        return render_page("所有問卷", html)
    finally:
        db.close()


# ── JSON API ──────────────────────────────────────────────

@router.get("/api/results/{poll_id}")
async def api_results(poll_id: str, request: Request, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            raise HTTPException(403, "Unauthorized")

        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY sort_order", (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at", (poll_id,)).fetchall()

        responses = []
        for r in db.execute(
            "SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
            "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
            "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            responses.append({"respondent": r["name"], "time_slot_id": r["time_slot_id"], "status": r["status"]})

        return {
            "poll": dict(poll),
            "time_slots": [dict(s) for s in slots],
            "respondents": [{"id": r["id"], "name": r["name"]} for r in respondents],
            "responses": responses
        }
    finally:
        db.close()


# ── Health ────────────────────────────────────────────────

@router.get("/health")
async def health():
    return {"status": "ok"}

# ── Standalone Mode ──────────────────────────────────────

app.include_router(router)

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8001))
    print(f"📅 Meeting Poll v2 running at http://localhost:{port}")
    print(f"   Open http://localhost:{port} to create a poll")
    uvicorn.run("poll_app:app", host="0.0.0.0", port=port, reload=True)
