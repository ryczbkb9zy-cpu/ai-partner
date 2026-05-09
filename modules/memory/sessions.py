"""
Session 管理模块：SQLite + FTS5 存储对话历史，支持按需检索和上下文压缩。
"""
import os
import sqlite3
import json
import time
from datetime import datetime
from modules.config import PROJECT_ROOT

DB_PATH = os.path.join(PROJECT_ROOT, "data", "sessions.db")

_session_conn = None


def _get_conn():
    """获取数据库连接（自动创建表和 FTS5 索引）"""
    global _session_conn
    if _session_conn is None:
        _session_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
        _session_conn.row_factory = sqlite3.Row
        _session_conn.execute("PRAGMA journal_mode=WAL")
        _init_db(_session_conn)
    return _session_conn


def _init_db(conn):
    """初始化表结构"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_key TEXT NOT NULL,
            parent_id INTEGER,
            created_at TEXT NOT NULL,
            title TEXT,
            compressed BOOLEAN DEFAULT 0,
            summary TEXT
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (session_id) REFERENCES sessions(id)
        )
    """)
    # FTS5 全文搜索（内容实时同步）
    conn.execute("""
        CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5(
            content,
            content=turns,
            content_rowid=id
        )
    """)
    # 触发器：自动同步 turns → turns_fts
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN
            INSERT INTO turns_fts(rowid, content) VALUES (new.id, new.content);
        END;
    """)
    conn.execute("""
        CREATE TRIGGER IF NOT EXISTS turns_ad AFTER DELETE ON turns BEGIN
            INSERT INTO turns_fts(turns_fts, rowid, content) VALUES ('delete', old.id, old.content);
        END;
    """)
    conn.commit()


# ==================== Session 操作 ====================

def create_session(session_key=None) -> int:
    """创建新会话，返回 session_id"""
    conn = _get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    key = session_key or f"main_{int(time.time())}"
    cursor = conn.execute(
        "INSERT INTO sessions (session_key, created_at) VALUES (?, ?)",
        (key, now)
    )
    conn.commit()
    return cursor.lastrowid


def save_turn(session_id: int, role: str, content: str):
    """保存一轮对话"""
    conn = _get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    conn.execute(
        "INSERT INTO turns (session_id, role, content, created_at) VALUES (?, ?, ?, ?)",
        (session_id, role, content, now)
    )
    conn.commit()


def search_history(query: str, limit: int = 3) -> list:
    """FTS5 全文搜索历史对话，返回相关片段"""
    conn = _get_conn()
    try:
        rows = conn.execute(
            "SELECT content FROM turns_fts WHERE turns_fts MATCH ? ORDER BY rank LIMIT ?",
            (query, limit)
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    return [r["content"] for r in rows]


def get_recent_context(session_id: int, limit: int = 10) -> str:
    """获取最近几轮对话摘要（用于注入上下文）"""
    conn = _get_conn()
    rows = conn.execute(
        "SELECT role, content FROM turns WHERE session_id = ? ORDER BY id DESC LIMIT ?",
        (session_id, limit)
    ).fetchall()
    lines = []
    for r in reversed(rows):
        role = "用户" if r["role"] == "user" else "AI"
        text = r["content"][:300]  # 截断长内容
        lines.append(f"{role}: {text}")
    return "\n".join(lines) if lines else ""


def compress_session(session_id: int, summary: str) -> int:
    """压缩会话：标记旧会话为已压缩，创建子会话"""
    conn = _get_conn()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    # 标记旧会话
    conn.execute(
        "UPDATE sessions SET compressed = 1, summary = ? WHERE id = ?",
        (summary, session_id)
    )
    # 创建子会话
    cursor = conn.execute(
        "INSERT INTO sessions (session_key, parent_id, created_at, title) VALUES (?, ?, ?, ?)",
        (f"compressed_{session_id}", session_id, now, f"(压缩续接)")
    )
    conn.commit()
    return cursor.lastrowid


def get_session_summary(session_id: int) -> str:
    """获取会话摘要（压缩后生成的）"""
    conn = _get_conn()
    row = conn.execute(
        "SELECT summary FROM sessions WHERE id = ?", (session_id,)
    ).fetchone()
    return row["summary"] if row and row["summary"] else ""


# ==================== 每日汇总 ====================

def get_today_turns() -> str:
    """获取今天的对话记录"""
    conn = _get_conn()
    today = datetime.now().strftime("%Y-%m-%d")
    rows = conn.execute(
        "SELECT role, content FROM turns WHERE created_at LIKE ? ORDER BY id",
        (f"{today}%",)
    ).fetchall()
    if not rows:
        return ""
    lines = []
    for r in rows:
        role = "用户" if r["role"] == "user" else "AI"
        lines.append(f"{role}: {r['content'][:300]}")
    return "\n".join(lines)


# ==================== 全局 session ====================

_current_session_id = None


def get_current_session() -> int:
    """获取或创建当前会话"""
    global _current_session_id
    if _current_session_id is None:
        _current_session_id = create_session()
    return _current_session_id


def reset_session():
    """重置会话（下次对话用新会话）"""
    global _current_session_id
    _current_session_id = None
