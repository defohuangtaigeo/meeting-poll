#!/usr/bin/env python3
"""
📅 會議時間統計問卷 — Meeting Poll
====================================
免登入 · 選日期時段 · 統計誰能參加
"""
import json, sqlite3, uuid, datetime, os
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, JSONResponse
import uvicorn

BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = DATA_DIR / "meeting_poll.db"
DATA_DIR.mkdir(exist_ok=True)

app = FastAPI(title="Meeting Poll", version="1.0")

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

# ── HTML Templates (embedded) ────────────────────────────

CSS = """<style>
* { margin:0; padding:0; box-sizing:border-box; }
body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
       background: #0d1117; color: #e6edf3; min-height: 100vh; }
.container { max-width: 960px; margin: 0 auto; padding: 20px; }
h1 { font-size: 1.8rem; color: #58a6ff; margin-bottom: 8px; }
h2 { font-size: 1.3rem; color: #c9d1d9; margin: 24px 0 12px; }
p { color: #8b949e; margin-bottom: 16px; line-height: 1.6; }
.card { background: #161b22; border: 1px solid #30363d; border-radius: 8px;
        padding: 20px; margin-bottom: 16px; }
input[type=text], input[type=date], input[type=time], textarea, select {
    width: 100%; padding: 10px 12px; font-size: 16px; border: 1px solid #30363d;
    border-radius: 6px; background: #0d1117; color: #e6edf3; margin-bottom: 12px; }
input:focus { outline: none; border-color: #58a6ff; }
.btn { display: inline-block; padding: 10px 24px; font-size: 16px; font-weight: 600;
       border: none; border-radius: 6px; cursor: pointer; text-decoration: none; }
.btn-primary { background: #238636; color: #fff; }
.btn-primary:hover { background: #2ea043; }
.btn-secondary { background: #21262d; color: #c9d1d9; border: 1px solid #30363d; }
.btn-secondary:hover { background: #30363d; }
.btn-danger { background: #da3633; color: #fff; }
.btn-danger:hover { background: #f85149; }
.btn-sm { padding: 6px 14px; font-size: 14px; }
.text-center { text-align: center; }
.mt-12 { margin-top: 12px; }
.mt-20 { margin-top: 20px; }
.grid-label { font-weight: 600; color: #c9d1d9; margin-bottom: 8px; }

/* ── Time Slot Grid ── */
.slot-grid { overflow-x: auto; }
.slot-grid table { width: 100%; border-collapse: collapse; min-width: 600px; }
.slot-grid th, .slot-grid td { padding: 8px 6px; border: 1px solid #30363d;
    text-align: center; font-size: 13px; white-space: nowrap; }
.slot-grid th { background: #1c2128; color: #8b949e; font-weight: 600; }
.slot-grid .date-header { min-width: 90px; }
.slot-grid .time-header { min-width: 70px; }
.slot-grid .name-col { text-align: left; padding-left: 10px; min-width: 80px;
    font-weight: 600; color: #c9d1d9; }
.yes-cell { background: #1b4a1b; color: #3fb950; font-size: 16px; }
.no-cell { background: #4a1b1b; color: #f85149; font-size: 16px; }
.empty-cell { background: #0d1117; }
.count-cell { font-weight: 700; font-size: 14px; }
.count-yes { color: #3fb950; }
.count-no { color: #f85149; }

/* ── Radio toggle ── */
.radio-group { display: flex; justify-content: center; gap: 4px; }
.radio-group label { cursor: pointer; padding: 4px 8px; border-radius: 4px;
    font-size: 13px; font-weight: 600; transition: all .15s; }
.radio-yes { color: #3fb950; background: transparent; border: 1px solid #3fb950; }
.radio-no { color: #f85149; background: transparent; border: 1px solid #f85149; }
.radio-group input:checked + .radio-yes { background: #1b4a1b; }
.radio-group input:checked + .radio-no { background: #4a1b1b; }
.radio-group input { display: none; }

/* ── Results legend ── */
.legend { display: flex; gap: 16px; margin: 12px 0; flex-wrap: wrap; }
.legend-item { display: flex; align-items: center; gap: 6px; font-size: 13px; }
.legend-dot { width: 16px; height: 16px; border-radius: 3px; display: inline-block; }
.legend-dot.yes { background: #1b4a1b; }
.legend-dot.no { background: #4a1b1b; }
.legend-dot.empty { background: #0d1117; border: 1px solid #30363d; }

/* ── Admin nav ── */
.admin-nav { display: flex; gap: 8px; margin-bottom: 16px; flex-wrap: wrap; }
.stat-card { background: #161b22; border: 1px solid #30363d; border-radius: 8px;
    padding: 16px; text-align: center; flex: 1; min-width: 120px; }
.stat-card .num { font-size: 2rem; font-weight: 700; color: #58a6ff; }
.stat-card .lbl { font-size: 12px; color: #8b949e; margin-top: 4px; }

/* ── Responsive ── */
@media (max-width: 640px) {
    .container { padding: 12px; }
    h1 { font-size: 1.4rem; }
    .slot-grid table { min-width: auto; font-size: 12px; }
    .slot-grid th, .slot-grid td { padding: 4px 3px; }
    .radio-group label { padding: 3px 5px; font-size: 11px; }
    .stat-card .num { font-size: 1.4rem; }
}
</style>"""

# ── Admin token ──────────────────────────────────────────

def gen_token():
    return uuid.uuid4().hex[:12]

# ── Routes ────────────────────────────────────────────────

def render_page(title, body, extra=""):
    return HTMLResponse(f"""<!DOCTYPE html>
<html lang=zh-TW><head><meta charset=utf-8>
<meta name=viewport content="width=device-width,initial-scale=1">
<title>{title} — Meeting Poll</title>{CSS}{extra}</head>
<body><div class=container>{body}</div></body></html>""")

# ── Home / Create Poll ──

@app.get("/", response_class=HTMLResponse)
def home():
    body = """
    <h1>📅 會議時間統計</h1>
    <p>建立一份免登入問卷，讓參與者勾選能參加的時段，系統自動統計最佳時間。</p>
    <div class=card>
        <form method=post action=/create>
            <div class=grid-label>會議主題</div>
            <input type=text name=title placeholder="e.g. 地熱開發進度會議" required>
            <div class=grid-label>說明（選填）</div>
            <textarea name=desc placeholder="會議議程、注意事項等" rows=2></textarea>
            <div class=grid-label>日期時段設定</div>
            <p style=font-size:14px>每個時段由「日期 + 開始時間 + 結束時間」組成。<br>
            下方先新增第一個時段，送出後可在管理頁面繼續新增。</p>
            <div id=slots>
                <div class=slot-row style="display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap">
                    <input type=date name=slot_date style="flex:1;min-width:120px" required>
                    <input type=time name=slot_start style="flex:0 0 100px" value="09:00" required>
                    <input type=time name=slot_end style="flex:0 0 100px" value="10:00" required>
                </div>
            </div>
            <button type=button class="btn btn-secondary btn-sm" onclick="addSlot()" style=margin-bottom:12px>
                ＋ 新增時段
            </button><br>
            <button type=submit class="btn btn-primary">📋 建立問卷 →</button>
        </form>
    </div>
    <p class=text-center style=margin-top:20px>
        <a href=/polls style="color:#58a6ff">查看所有問卷 →</a>
    </p>
    <script>
    function addSlot() {
        const c = document.getElementById('slots');
        const row = document.createElement('div');
        row.className = 'slot-row';
        row.style.cssText = 'display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap';
        row.innerHTML = `
            <input type=date name=slot_date style="flex:1;min-width:120px" required>
            <input type=time name=slot_start style="flex:0 0 100px" value="09:00" required>
            <input type=time name=slot_end style="flex:0 0 100px" value="10:00" required>
            <button type=button class="btn btn-danger btn-sm" onclick="this.parentElement.remove()">✕</button>`;
        c.appendChild(row);
    }
    </script>"""
    return render_page("會議時間統計", body)

# ── Create Poll Handler ──

@app.post("/create")
def create_poll(request: Request):
    import asyncio
    loop = asyncio.new_event_loop()
    form = loop.run_until_complete(request.form())
    
    title = form.get("title", "").strip()
    if not title:
        return RedirectResponse("/?error=missing_title", status_code=303)
    
    poll_id = uuid.uuid4().hex[:8]
    admin_token = gen_token()
    description = form.get("desc", "").strip()
    
    dates = form.getlist("slot_date")
    starts = form.getlist("slot_start")
    ends = form.getlist("slot_end")
    
    db = get_db()
    try:
        db.execute("INSERT INTO polls (id, title, description, admin_token) VALUES (?, ?, ?, ?)",
                    (poll_id, title, description, admin_token))
        for i in range(len(dates)):
            if dates[i] and starts[i] and ends[i]:
                db.execute("INSERT INTO time_slots (poll_id, slot_date, time_start, time_end, sort_order) VALUES (?, ?, ?, ?, ?)",
                          (poll_id, dates[i], starts[i], ends[i], i))
        db.commit()
    finally:
        db.close()
    
    return RedirectResponse(f"/poll/{poll_id}?admin={admin_token}", status_code=303)

# ── Poll Form (Public Fill-in) ──

@app.get("/poll/{poll_id}", response_class=HTMLResponse)
def view_poll(poll_id: str, admin: str = "", name: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return render_page("問卷不存在", "<h1>❌ 問卷不存在</h1><p><a href=/ style=color:#58a6ff>建立新問卷</a></p>")
        
        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY slot_date, time_start, sort_order",
                          (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at",
                                (poll_id,)).fetchall()
        
        is_admin = admin == poll["admin_token"]
        
        # Build response matrix
        responses = {}
        for r in db.execute("SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
                           "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
                           "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            key = f"{r['rid']}:{r['time_slot_id']}"
            responses[key] = r["status"]
        
        # ── Build HTML ──
        html = f"""
        <h1>📅 {poll['title']}</h1>
        <p>{poll['description'] or '請勾選您可以參加的時段'}</p>
        """
        
        if is_admin:
            html += f"""
            <div class=admin-nav>
                <a href=/poll/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📋 填寫問卷</a>
                <a href=/results/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📊 查看統計</a>
                <a href=/manage/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">⚙️ 管理時段</a>
            </div>
            <div class=stat-card>
                <div class=num>{len(respondents)}</div>
                <div class=lbl>已填寫人數</div>
            </div>
            <p style=font-size:14px;color:#8b949e>
                🔗 分享連結：<code style="background:#0d1117;padding:2px 6px;border-radius:3px">
                https://geo.taigeo.com/poll/{poll_id}</code>
                <br>管理連結：<code style="background:#0d1117;padding:2px 6px;border-radius:3px">
                /poll/{poll_id}?admin={admin}</code>
            </p>
            """
        
        # ── Fill Form ──
        html += '<div class=card>'
        if name:
            html += f'<p>填寫者：<strong>{name}</strong></p>'
            html += f'<form method=post action=/submit/{poll_id}>'
            html += f'<input type=hidden name=name value="{name}">'
        else:
            html += '<form method=get action=/poll/' + poll_id + ' onsubmit="event.preventDefault();window.location.href=this.action+\'?name=\'+encodeURIComponent(this.name.value)">'
            html += '<div class=grid-label>您的姓名</div>'
            html += '<div style=display:flex;gap:8px>'
            html += '<input type=text name=name placeholder="請輸入姓名" required style="flex:1;margin:0">'
            html += '<button type=submit class="btn btn-primary btn-sm">開始填寫 →</button>'
            html += '</div></form>'
        
        if name:
            # Show slot grid
            html += '<div class=slot-grid><table><thead><tr><th class=name-col>時段</th>'
            
            # Group slots by date
            current_date = None
            for s in slots:
                if s["slot_date"] != current_date:
                    current_date = s["slot_date"]
                    d = datetime.date.fromisoformat(current_date)
                    weekday = ["一","二","三","四","五","六","日"][d.weekday()]
                    html += f'<th class=date-header colspan=3>{current_date} (週{weekday})</th>'
            html += '</tr><tr><th class=name-col></th>'
            
            for s in slots:
                html += f'<th class=time-header colspan=2>{s["time_start"]}-{s["time_end"]}</th>'
            html += '</tr></thead><tbody>'
            
            # Existing respondents
            showed = set()
            for r in respondents:
                showed.add(r["id"])
                html += f'<tr><td class=name-col>{r["name"]}</td>'
                for s in slots:
                    key = f"{r['id']}:{s['id']}"
                    st = responses.get(key, "")
                    html += '<td class="' + ('yes-cell' if st=='yes' else 'no-cell') + '">'
                    html += '✓' if st == 'yes' else ('✗' if st == 'no' else '-')
                    html += '</td>'
                html += '</tr>'
            
            # Current user row
            if name and name not in [r["name"] for r in respondents]:
                rid = f"new_{poll_id}"
                html += f'<tr><td class=name-col style="background:#1c2128">{name} <span style=color:#8b949e;font-weight:400>(你)</span></td>'
                for s in slots:
                    html += f'<td class=empty-cell>'
                    html += f'<div class=radio-group>'
                    html += f'<label><input type=radio name=slot_{s["id"]} value=yes><span class=radio-yes>○能</span></label>'
                    html += f'<label><input type=radio name=slot_{s["id"]} value=no checked><span class=radio-no>✗不能</span></label>'
                    html += f'</div></td>'
                html += '</tr>'
            
            html += '</tbody></table></div>'
            html += '<div class=mt-20><button type=submit class="btn btn-primary">📤 送出問卷</button></div>'
            html += '</form>'
        
        html += '</div>'
        
        if name and name in [r["name"] for r in respondents]:
            html += '<p style=color:#8b949e>✅ 您已填寫過此問卷。若需修改請聯絡管理員。</p>'
        
        html += f'<p class=text-center style=margin-top:16px><a href=/ style=color:#58a6ff>建立新問卷 →</a></p>'
        
        return render_page(poll["title"], html)
    finally:
        db.close()

# ── Submit Response ──

@app.post("/submit/{poll_id}")
def submit_response(poll_id: str, request: Request):
    import asyncio
    loop = asyncio.new_event_loop()
    form = loop.run_until_complete(request.form())
    
    name = form.get("name", "").strip()
    if not name:
        return RedirectResponse(f"/poll/{poll_id}", status_code=303)
    
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return RedirectResponse("/", status_code=303)
        
        # Check if respondent already exists
        existing = db.execute("SELECT id FROM respondents WHERE poll_id = ? AND name = ?",
                             (poll_id, name)).fetchone()
        if existing:
            # Update existing responses
            respondent_id = existing["id"]
            db.execute("DELETE FROM responses WHERE respondent_id = ?", (respondent_id,))
        else:
            cur = db.execute("INSERT INTO respondents (poll_id, name) VALUES (?, ?)",
                           (poll_id, name))
            respondent_id = cur.lastrowid
        
        # Insert responses
        slots = db.execute("SELECT id FROM time_slots WHERE poll_id = ?", (poll_id,)).fetchall()
        for s in slots:
            val = form.get(f"slot_{s['id']}")
            if val in ("yes", "no"):
                db.execute("INSERT INTO responses (respondent_id, time_slot_id, status) VALUES (?, ?, ?)",
                          (respondent_id, s["id"], val))
        
        db.commit()
    finally:
        db.close()
    
    return RedirectResponse(f"/poll/{poll_id}?name={quote(name)}&submitted=1", status_code=303)

# ── Results Page ──

@app.get("/results/{poll_id}", response_class=HTMLResponse)
def view_results(poll_id: str, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll:
            return render_page("問卷不存在", "<h1>❌ 問卷不存在</h1>")
        
        is_admin = admin == poll["admin_token"]
        if not is_admin:
            return render_page("權限不足", "<h1>🔒 需要管理權限</h1><p><a href=/ style=color:#58a6ff>返回首頁</a></p>")
        
        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY slot_date, time_start, sort_order",
                          (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at",
                                (poll_id,)).fetchall()
        
        # Response matrix
        responses = {}
        for r in db.execute("SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
                           "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
                           "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            key = f"{r['rid']}:{r['time_slot_id']}"
            responses[key] = r["status"]
        
        # Count per slot
        slot_counts = {}
        for s in slots:
            yes_count = 0
            total = 0
            for r in respondents:
                key = f"{r['id']}:{s['id']}"
                st = responses.get(key)
                if st:
                    total += 1
                    if st == "yes":
                        yes_count += 1
            slot_counts[s["id"]] = {"yes": yes_count, "total": total}
        
        html = f"""
        <h1>📊 {poll['title']} — 統計</h1>
        <div class=admin-nav>
            <a href=/poll/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📋 填寫問卷</a>
            <a href=/manage/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">⚙️ 管理時段</a>
        </div>
        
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
        
        # Best slot
        best_slot = max(slots, key=lambda s: slot_counts[s["id"]]["yes"]) if slots else None
        if best_slot:
            bc = slot_counts[best_slot["id"]]
            html += f'<div class=stat-card><div class=num style=color:#3fb950>{bc["yes"]}/{bc["total"]}</div>'
            html += f'<div class=lbl>最佳：{best_slot["slot_date"]} {best_slot["time_start"]}-{best_slot["time_end"]}</div></div>'
        html += '</div>'
        
        # Summary table
        html += '<div class=slot-grid><table><thead><tr><th class=name-col>時段</th>'
        for r in respondents:
            html += f'<th class=name-col>{r["name"]}</th>'
        html += '<th style=color:#3fb950>可參加</th></tr></thead><tbody>'
        
        for s in slots:
            d = datetime.date.fromisoformat(s["slot_date"])
            weekday = ["一","二","三","四","五","六","日"][d.weekday()]
            html += f'<tr><td class=name-col>{s["slot_date"]}({weekday})<br><span style=font-weight:400>{s["time_start"]}-{s["time_end"]}</span></td>'
            
            for r in respondents:
                key = f"{r['id']}:{s['id']}"
                st = responses.get(key)
                cls = "yes-cell" if st == "yes" else ("no-cell" if st == "no" else "empty-cell")
                val = "✓" if st == "yes" else ("✗" if st == "no" else "-")
                html += f'<td class={cls}>{val}</td>'
            
            sc = slot_counts[s["id"]]
            html += f'<td class="count-cell count-yes">{sc["yes"]}/{sc["total"]}</td>'
            html += '</tr>'
        
        html += '</tbody></table></div>'
        
        # Export JSON
        html += f'<div class=mt-20><a href=/api/results/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📥 匯出 JSON</a></div>'
        
        return render_page(f"統計 — {poll['title']}", html)
    finally:
        db.close()

# ── Manage Slots ──

@app.get("/manage/{poll_id}", response_class=HTMLResponse)
def manage_poll(poll_id: str, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return render_page("權限不足", "<h1>🔒 需要管理權限</h1>")
        
        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY slot_date, time_start",
                          (poll_id,)).fetchall()
        
        html = f"""
        <h1>⚙️ 管理時段 — {poll['title']}</h1>
        <div class=admin-nav>
            <a href=/poll/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📋 填寫問卷</a>
            <a href=/results/{poll_id}?admin={admin} class="btn btn-secondary btn-sm">📊 查看統計</a>
        </div>
        
        <div class=card>
            <h2>現有時段 ({len(slots)})</h2>
            <table style=width:100%;border-collapse:collapse>
            <tr style=background:#1c2128><th style=padding:8px;text-align:left;border:1px solid #30363d>日期</th>
            <th style=padding:8px;text-align:left;border:1px solid #30363d>時間</th>
            <th style=padding:8px;text-align:left;border:1px solid #30363d>操作</th></tr>
        """
        for s in slots:
            html += f'<tr><td style=padding:8px;border:1px solid #30363d>{s["slot_date"]}</td>'
            html += f'<td style=padding:8px;border:1px solid #30363d>{s["time_start"]}-{s["time_end"]}</td>'
            html += f'<td style=padding:8px;border:1px solid #30363d>'
            html += f'<form method=post action=/delete-slot/{poll_id} style=display:inline>'
            html += f'<input type=hidden name=slot_id value={s["id"]}>'
            html += f'<input type=hidden name=admin value={admin}>'
            html += f'<button class="btn btn-danger btn-sm">刪除</button></form></td></tr>'
        
        html += """
        </table>
        </div>
        
        <div class=card>
            <h2>新增時段</h2>
            <form method=post action=/add-slots/""" + poll_id + """">
            <input type=hidden name=admin value=""" + admin + """>
            <div id=new_slots>
                <div style=display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap>
                    <input type=date name=slot_date style=flex:1;min-width:120px required>
                    <input type=time name=slot_start style=flex:0 0 100px value=09:00 required>
                    <input type=time name=slot_end style=flex:0 0 100px value=10:00 required>
                </div>
            </div>
            <button type=button class="btn btn-secondary btn-sm" onclick="addNewSlot()">＋ 再新增一列</button>
            <button type=submit class="btn btn-primary btn-sm" style=margin-left:8px>📥 新增</button>
            </form>
        </div>
        
        <div class=card>
            <h2>危險區域</h2>
            <form method=post action=/delete-poll/""" + poll_id + """"
                onsubmit="return confirm('確定刪除整份問卷？所有資料將永久遺失！')">
                <input type=hidden name=admin value=""" + admin + """>
                <button class="btn btn-danger">🗑️ 刪除整份問卷</button>
            </form>
        </div>
        
        <p class=text-center style=margin-top:16px><a href=/polls style=color:#58a6ff>所有問卷 →</a></p>
        
        <script>
        function addNewSlot() {
            const c = document.getElementById('new_slots');
            const d = document.createElement('div');
            d.style.cssText = 'display:flex;gap:8px;margin-bottom:8px;flex-wrap:wrap';
            d.innerHTML = `
                <input type=date name=slot_date style="flex:1;min-width:120px" required>
                <input type=time name=slot_start style="flex:0 0 100px" value=09:00 required>
                <input type=time name=slot_end style="flex:0 0 100px" value=10:00 required>
                <button type=button class="btn btn-danger btn-sm" onclick="this.parentElement.remove()">✕</button>`;
            c.appendChild(d);
        }
        </script>"""
        return render_page(f"管理 — {poll['title']}", html)
    finally:
        db.close()

# ── Add Slots ──

@app.post("/add-slots/{poll_id}")
def add_slots(poll_id: str, request: Request):
    import asyncio
    loop = asyncio.new_event_loop()
    form = loop.run_until_complete(request.form())
    
    admin = form.get("admin", "")
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return RedirectResponse("/", status_code=303)
        
        dates = form.getlist("slot_date")
        starts = form.getlist("slot_start")
        ends = form.getlist("slot_end")
        
        # Get max sort_order
        max_order = db.execute("SELECT COALESCE(MAX(sort_order),0) FROM time_slots WHERE poll_id = ?",
                              (poll_id,)).fetchone()[0]
        
        for i in range(len(dates)):
            if dates[i] and starts[i] and ends[i]:
                db.execute("INSERT INTO time_slots (poll_id, slot_date, time_start, time_end, sort_order) VALUES (?, ?, ?, ?, ?)",
                          (poll_id, dates[i], starts[i], ends[i], max_order + 1 + i))
        db.commit()
    finally:
        db.close()
    return RedirectResponse(f"/manage/{poll_id}?admin={admin}", status_code=303)

# ── Delete Slot ──

@app.post("/delete-slot/{poll_id}")
def delete_slot(poll_id: str, request: Request):
    import asyncio
    loop = asyncio.new_event_loop()
    form = loop.run_until_complete(request.form())
    
    admin = form.get("admin", "")
    slot_id = int(form.get("slot_id", 0))
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return RedirectResponse("/", status_code=303)
        db.execute("DELETE FROM responses WHERE time_slot_id = ?", (slot_id,))
        db.execute("DELETE FROM time_slots WHERE id = ?", (slot_id,))
        db.commit()
    finally:
        db.close()
    return RedirectResponse(f"/manage/{poll_id}?admin={admin}", status_code=303)

# ── Delete Poll ──

@app.post("/delete-poll/{poll_id}")
def delete_poll(poll_id: str, request: Request):
    import asyncio
    loop = asyncio.new_event_loop()
    form = loop.run_until_complete(request.form())
    
    admin = form.get("admin", "")
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            return RedirectResponse("/", status_code=303)
        db.execute("DELETE FROM responses WHERE time_slot_id IN (SELECT id FROM time_slots WHERE poll_id = ?)", (poll_id,))
        db.execute("DELETE FROM time_slots WHERE poll_id = ?", (poll_id,))
        db.execute("DELETE FROM respondents WHERE poll_id = ?", (poll_id,))
        db.execute("DELETE FROM polls WHERE id = ?", (poll_id,))
        db.commit()
    finally:
        db.close()
    return RedirectResponse("/polls", status_code=303)

# ── List All Polls ──

@app.get("/polls", response_class=HTMLResponse)
def list_polls():
    db = get_db()
    try:
        polls = db.execute("""
            SELECT p.id, p.title, p.created_at,
                   (SELECT COUNT(*) FROM respondents WHERE poll_id = p.id) as resp_count,
                   (SELECT COUNT(*) FROM time_slots WHERE poll_id = p.id) as slot_count
            FROM polls p ORDER BY p.created_at DESC
        """).fetchall()
        
        html = """
        <h1>📋 所有問卷</h1>
        <p><a href=/ class="btn btn-primary">＋ 建立新問卷</a></p>
        """
        if not polls:
            html += '<p style=color:#8b949e>尚未建立任何問卷</p>'
        else:
            for p in polls:
                html += f"""
                <div class=card>
                    <h2 style=margin:0;font-size:1.1rem>{p['title']}</h2>
                    <p style=font-size:13px;color:#8b949e>
                        {p['slot_count']} 時段 · {p['resp_count']} 人填寫 · {p['created_at']}
                    </p>
                    <div style=display:flex;gap:8px>
                        <a href=/poll/{p['id']} class="btn btn-secondary btn-sm">📋 填寫</a>
                    </div>
                </div>"""
        
        return render_page("所有問卷", html)
    finally:
        db.close()

# ── JSON API ──

@app.get("/api/results/{poll_id}")
def api_results(poll_id: str, admin: str = ""):
    db = get_db()
    try:
        poll = db.execute("SELECT * FROM polls WHERE id = ?", (poll_id,)).fetchone()
        if not poll or admin != poll["admin_token"]:
            raise HTTPException(403, "Unauthorized")
        
        slots = db.execute("SELECT * FROM time_slots WHERE poll_id = ? ORDER BY slot_date, time_start, sort_order",
                          (poll_id,)).fetchall()
        respondents = db.execute("SELECT * FROM respondents WHERE poll_id = ? ORDER BY created_at",
                                (poll_id,)).fetchall()
        
        responses = []
        for r in db.execute("SELECT r.id as rid, r.name, rs.time_slot_id, rs.status "
                           "FROM respondents r JOIN responses rs ON r.id=rs.respondent_id "
                           "WHERE r.poll_id = ?", (poll_id,)).fetchall():
            responses.append({"respondent": r["name"], "time_slot_id": r["time_slot_id"], "status": r["status"]})
        
        return {
            "poll": {"id": poll["id"], "title": poll["title"], "description": poll["description"]},
            "time_slots": [dict(s) for s in slots],
            "respondents": [{"id": r["id"], "name": r["name"]} for r in respondents],
            "responses": responses
        }
    finally:
        db.close()

# ── Health Check ──

@app.get("/health")
def health():
    return {"status": "ok", "polls": 0}

# ── Start ──

if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8001))
    print(f"📅 Meeting Poll running at http://localhost:{port}")
    print(f"   Open http://localhost:{port} to create a poll")
    uvicorn.run(app, host="0.0.0.0", port=port)
