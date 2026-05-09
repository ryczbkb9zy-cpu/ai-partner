"""
AI 伙伴 Web 控制台 — 独立运行，端口 8643
查看：记忆库、对话会话、自动学习日志、服务状态
"""
import os
import json
import sqlite3
import httpx
from fastapi import FastAPI
from fastapi.responses import HTMLResponse
import uvicorn

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = FastAPI(title="AI伙伴控制台")

MEMORY_FILE = os.path.join(BASE_DIR, "data", "memory.json")
SESSIONS_DB = os.path.join(BASE_DIR, "data", "sessions.db")

# ==================== API ====================

@app.get("/api/status")
def api_status():
    return {
        "service": "running",
        "port": 8642,
        "memory_count": _get_memory_count(),
        "session_count": _get_session_count(),
        "turn_count": _get_turn_count(),
    }

@app.get("/api/memories")
def api_memories(newest_first: bool = True):
    memories = _load_json(MEMORY_FILE).get("memories", [])
    active = [m for m in memories if m.get("status") == "active" and not m["content"].startswith("初始化知识")]
    active.sort(key=lambda x: x.get("created_at", ""), reverse=newest_first)
    return active[:50]

@app.get("/api/sessions")
def api_sessions():
    conn = _get_sessions_db()
    rows = conn.execute(
        "SELECT id, session_key, created_at, title, compressed, summary FROM sessions ORDER BY id DESC LIMIT 20"
    ).fetchall()
    return [dict(r) for r in rows]

@app.get("/api/sessions/{session_id}/turns")
def api_session_turns(session_id: int):
    conn = _get_sessions_db()
    rows = conn.execute(
        "SELECT role, content, created_at FROM turns WHERE session_id=? ORDER BY id", (session_id,)
    ).fetchall()
    return [dict(r) for r in rows]


@app.delete("/api/memories/{mem_id}")
def api_delete_memory(mem_id: str):
    """删除记忆（转发到主服务 admin API）"""
    try:
        resp = httpx.delete(f"http://127.0.0.1:8642/admin/memories/{mem_id}", timeout=5)
        resp.raise_for_status()
        return resp.json()
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/skills")
def api_skills():
    skills = _load_json(os.path.join(BASE_DIR, "data", "skills_index.json"))
    for s in skills:
        try:
            path = os.path.join(BASE_DIR, "data", "skills", s.get("filename", ""))
            if os.path.exists(path):
                with open(path, "r") as f:
                    s["preview"] = f.read()[:300]
        except Exception:
            s["preview"] = ""
    return sorted(skills, key=lambda x: x.get("created_at", ""), reverse=True)

# ==================== HTML 页面 ====================

HTML_PAGE = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>伙伴 · 控制台</title>
<style>
*{margin:0;padding:0;box-sizing:border-box}
body{font-family:-apple-system,system-ui,sans-serif;background:#0f1117;color:#c9d1d9;line-height:1.6}
header{background:#161b22;padding:16px 24px;border-bottom:1px solid #30363d;display:flex;justify-content:space-between;align-items:center}
header h1{font-size:18px;color:#58a6ff}
.stats{display:flex;gap:24px;font-size:13px;color:#8b949e}
.stats span b{color:#c9d1d9}
main{max-width:1400px;margin:0 auto;padding:24px;display:grid;grid-template-columns:1fr 1fr 1fr;gap:24px}
@media(max-width:1100px){main{grid-template-columns:1fr 1fr}}
@media(max-width:768px){main{grid-template-columns:1fr}}
.card{background:#161b22;border:1px solid #30363d;border-radius:8px;overflow:hidden}
.card h3{background:#21262d;padding:10px 16px;font-size:14px;border-bottom:1px solid #30363d}
.card-body{padding:12px 16px;max-height:500px;overflow-y:auto}
.mem-item{padding:8px 0;border-bottom:1px solid #21262d;font-size:13px;position:relative}
.mem-item:last-child{border:none}
.mem-item .content{cursor:default}
.mem-meta{font-size:11px;color:#484f58;margin-top:2px}
.btn-del{position:absolute;right:0;top:8px;background:none;border:1px solid #30363d;color:#8b949e;cursor:pointer;padding:2px 8px;border-radius:4px;font-size:11px}
.btn-del:hover{background:#da3633;color:#fff;border-color:#da3633}
.badge{display:inline-block;padding:1px 6px;border-radius:3px;font-size:11px;margin-right:4px}
.badge-high{background:#da3633;color:#fff}
.badge-medium{background:#d29922;color:#000}
.badge-preference{background:#238636;color:#fff}
.badge-fact{background:#1f6feb;color:#fff}
.sess-item{padding:8px 0;border-bottom:1px solid #21262d;font-size:13px;cursor:pointer}
.sess-item:hover{color:#58a6ff}
.sess-meta{font-size:11px;color:#484f58}
.turn-detail{margin-top:8px;padding:8px;background:#0d1117;border-radius:4px;font-size:12px;max-height:200px;overflow-y:auto;display:none}
.turn-detail.show{display:block}
.turn-role{font-weight:bold;margin-top:4px;color:#58a6ff}
.turn-content{color:#c9d1d9;white-space:pre-wrap}
.loading{text-align:center;padding:20px;color:#8b949e}
</style>
</head>
<body>
<header>
  <h1>🤖 伙伴 · 控制台</h1>
  <div class="stats" id="stats">加载中…</div>
</header>
<main>
  <div class="card">
    <h3>🧠 活跃记忆 <small style="color:#8b949e;font-weight:normal">(最近 50 条)</small></h3>
    <div class="card-body" id="memories">加载中…</div>
  </div>
  <div class="card">
    <h3>💬 对话会话</h3>
    <div class="card-body" id="sessions">加载中…</div>
  </div>
  <div class="card">
    <h3>🛠️ 技能库</h3>
    <div class="card-body" id="skills-panel">加载中…</div>
  </div>
</main>
<script>
async function loadStatus(){
  const r=await fetch('/api/status');
  const d=await r.json();
  document.getElementById('stats').innerHTML=
    `<span>记忆 <b>${d.memory_count}</b></span><span>会话 <b>${d.session_count}</b></span><span>对话轮次 <b>${d.turn_count}</b></span>`;
}
async function loadMemories(){
  const r=await fetch('/api/memories');
  const mems=await r.json();
  const el=document.getElementById('memories');
  if(!mems.length){el.innerHTML='<div class="loading">暂无记忆</div>';return}
  el.innerHTML=mems.map(m=>`
    <div class="mem-item" id="mem-${m.id}">
      <button class="btn-del" onclick="delMemory('${m.id}')">✕ 删除</button>
      <span class="badge badge-${m.priority||'medium'}">${m.priority}</span>
      <span class="badge badge-${m.type||'other'}">${m.type}</span>
      ${m.tags.length ? m.tags.map(t=>`<span class="badge" style="background:#30363d">${t}</span>`).join(''):''}
      <div class="content">${m.content}</div>
      <div class="mem-meta">${m.created_at}</div>
    </div>
  `).join('');
}
async function loadSessions(){
  const el=document.getElementById('sessions');
  const r=await fetch('/api/sessions');
  const sessions=await r.json();
  if(!sessions.length){el.innerHTML='<div class="loading">暂无会话</div>';return}
  el.innerHTML=sessions.map(s=>`
    <div class="sess-item" onclick="toggleTurns(${s.id},this)">
      <div><b>#${s.id}</b> ${s.title||s.session_key} ${s.compressed?'📦':''}</div>
      <div class="sess-meta">${s.created_at} ${s.summary?'| '+s.summary:''}</div>
      <div class="turn-detail" id="turns-${s.id}"></div>
    </div>
  `).join('');
}
async function toggleTurns(sid,el){
  const td=document.getElementById('turns-'+sid);
  if(td.classList.contains('show')){td.classList.remove('show');return}
  const r=await fetch('/api/sessions/'+sid+'/turns');
  const turns=await r.json();
  td.innerHTML=turns.map(t=>`
    <div class="turn-role">${t.role==='user'?'👤 用户':'🤖 AI 伙伴'}</div>
    <div class="turn-content">${t.content}</div>
  `).join('');
  td.classList.add('show');
}
async function delMemory(id){
  if(!confirm('确定删除这条记忆？'))return;
  const r=await fetch('/api/memories/'+id,{method:'DELETE'});
  const d=await r.json();
  if(d.status==='success'){
    document.getElementById('mem-'+id).style.opacity='0.3';
    setTimeout(()=>document.getElementById('mem-'+id).remove(),300);
  }else{alert('删除失败: '+(d.message||d.detail))}
}
async function loadSkills(){
  const r=await fetch('/api/skills');
  const skills=await r.json();
  const el=document.getElementById('skills-panel');
  if(!skills.length){el.innerHTML='<div class="loading">暂无技能（对话后自动生成）</div>';return}
  el.innerHTML=skills.map(s=>`
    <div class="sess-item" onclick="this.querySelector('.turn-detail').classList.toggle('show')">
      <div><b>🛠️ ${s.title}</b></div>
      <div class="sess-meta">${s.trigger||''} · ${s.created_at}</div>
      <div class="turn-detail"><pre style="white-space:pre-wrap;font-size:12px;color:#c9d1d9">${s.preview||'加载中...'}</pre></div>
    </div>
  `).join('');
}
loadStatus();loadMemories();loadSessions();loadSkills();
setInterval(loadStatus,10000);
</script>
</body>
</html>"""

@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(HTML_PAGE)


# ==================== 辅助函数 ====================

def _load_json(path):
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def _get_sessions_db():
    conn = sqlite3.connect(SESSIONS_DB)
    conn.row_factory = sqlite3.Row
    return conn

def _get_memory_count():
    data = _load_json(MEMORY_FILE)
    return sum(1 for m in data.get("memories", []) if m.get("status") == "active" and not m["content"].startswith("初始化知识"))

def _get_session_count():
    try:
        conn = _get_sessions_db()
        return conn.execute("SELECT COUNT(*) as c FROM sessions").fetchone()["c"]
    except:
        return 0

def _get_turn_count():
    try:
        conn = _get_sessions_db()
        return conn.execute("SELECT COUNT(*) as c FROM turns").fetchone()["c"]
    except:
        return 0


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8643, log_level="warning")
