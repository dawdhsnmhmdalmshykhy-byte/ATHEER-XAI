import os
import re
import uuid
import sqlite3
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any

DB_PATH = os.environ.get("DB_PATH", "atheer_xai.db")

SECRET_PATTERNS = [
    r"(?i)(api[_-]?key|secret|password|passwd|pwd|token|bearer|private[_-]?key)\s*[:=]\s*['\"]?[A-Za-z0-9_\-\.]{8,}",
    r"\bAIza[0-9A-Za-z\-_]{35}\b",
    r"\bhf_[A-Za-z0-9]{20,}\b",
    r"\bsk-[A-Za-z0-9]{20,}\b",
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _contains_secret(text: str) -> bool:
    if not text:
        return False
    return any(re.search(pat, text) for pat in SECRET_PATTERNS)


def get_connection() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_v2_tables() -> None:
    with get_connection() as conn:
        cur = conn.cursor()
        cur.executescript("""
        CREATE TABLE IF NOT EXISTS Users (
            id TEXT PRIMARY KEY,
            email TEXT UNIQUE,
            display_name TEXT,
            preferred_lang TEXT DEFAULT 'ar',
            theme_mode TEXT DEFAULT 'dark',
            created_at TEXT NOT NULL,
            last_login_at TEXT
        );

        CREATE TABLE IF NOT EXISTS Projects (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            name TEXT NOT NULL,
            description TEXT DEFAULT '',
            main_goal TEXT DEFAULT '',
            status TEXT DEFAULT 'active',
            auto_summary TEXT DEFAULT '',
            progress_pct INTEGER DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES Users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Project_Memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            memory_type TEXT DEFAULT 'decision',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES Projects(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS User_Memory (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id TEXT NOT NULL,
            category TEXT DEFAULT 'preference',
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES Users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Conversations (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            project_id TEXT,
            title TEXT DEFAULT 'محادثة جديدة',
            summary TEXT DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES Users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            project_id TEXT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (conversation_id) REFERENCES Conversations(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Project_Files (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            file_name TEXT NOT NULL,
            file_path TEXT NOT NULL,
            mime_type TEXT DEFAULT 'application/octet-stream',
            created_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES Projects(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Tasks (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL,
            user_id TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (project_id) REFERENCES Projects(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS Agent_Executions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            project_id TEXT,
            agent_name TEXT NOT NULL,
            input_summary TEXT NOT NULL,
            output_summary TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_projects_user ON Projects(user_id);
        CREATE INDEX IF NOT EXISTS idx_user_memory_user ON User_Memory(user_id);
        CREATE INDEX IF NOT EXISTS idx_proj_memory_proj ON Project_Memory(project_id, user_id);
        CREATE INDEX IF NOT EXISTS idx_tasks_proj ON Tasks(project_id, user_id);
        """)
        conn.commit()


def ensure_user(user_id: str, email: Optional[str] = None, display_name: Optional[str] = None) -> Dict[str, Any]:
    now = _now_iso()
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Users WHERE id = ?", (user_id,)).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO Users (id, email, display_name, created_at, last_login_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, email, display_name, now, now),
            )
            if display_name and not _contains_secret(display_name):
                conn.execute(
                    """
                    INSERT INTO User_Memory (user_id, category, content, created_at, updated_at)
                    VALUES (?, 'name', ?, ?, ?)
                    """,
                    (user_id, f"اسم المستخدم: {display_name}", now, now),
                )
        else:
            conn.execute(
                """
                UPDATE Users
                SET email = COALESCE(?, email),
                    display_name = COALESCE(?, display_name),
                    last_login_at = ?
                WHERE id = ?
                """,
                (email, display_name, now, user_id),
            )
        conn.commit()
        updated = conn.execute("SELECT * FROM Users WHERE id = ?", (user_id,)).fetchone()
        return dict(updated)


def add_user_memory(user_id: str, content: str, category: str = "preference") -> Dict[str, Any]:
    clean = (content or "").strip()
    if not clean or _contains_secret(clean):
        return {"saved": False, "reason": "empty_or_sensitive_blocked"}
    now = _now_iso()
    with get_connection() as conn:
        existing = conn.execute(
            "SELECT id FROM User_Memory WHERE user_id = ? AND content = ?",
            (user_id, clean),
        ).fetchone()
        if existing:
            conn.execute(
                "UPDATE User_Memory SET updated_at = ?, category = ? WHERE id = ? AND user_id = ?",
                (now, category, existing["id"], user_id),
            )
            mem_id = existing["id"]
        else:
            cur = conn.execute(
                """
                INSERT INTO User_Memory (user_id, category, content, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (user_id, category, clean, now, now),
            )
            mem_id = cur.lastrowid
        conn.commit()
        return {"saved": True, "id": mem_id, "category": category, "content": clean}


def list_user_memories(user_id: str) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        rows = conn.execute(
            "SELECT id, category, content, created_at, updated_at FROM User_Memory WHERE user_id = ? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        return [dict(r) for r in rows]


def update_user_memory(user_id: str, memory_id: int, new_content: str) -> bool:
    clean = (new_content or "").strip()
    if not clean or _contains_secret(clean):
        return False
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE User_Memory SET content = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (clean, _now_iso(), memory_id, user_id),
        )
        conn.commit()
        return cur.rowcount > 0


def delete_user_memory(user_id: str, memory_id: int) -> bool:
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM User_Memory WHERE id = ? AND user_id = ?", (memory_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def create_project(user_id: str, name: str, description: str = "", main_goal: str = "") -> Dict[str, Any]:
    proj_id = f"proj_{uuid.uuid4().hex[:10]}"
    now = _now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO Projects (id, user_id, name, description, main_goal, status, auto_summary, progress_pct, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'active', ?, 0, ?, ?)
            """,
            (proj_id, user_id, name.strip(), description.strip(), main_goal.strip(), main_goal.strip(), now, now),
        )
        conn.commit()
        row = conn.execute("SELECT * FROM Projects WHERE id = ? AND user_id = ?", (proj_id, user_id)).fetchone()
        return dict(row)


def list_projects(user_id: str, include_archived: bool = False) -> List[Dict[str, Any]]:
    with get_connection() as conn:
        if include_archived:
            rows = conn.execute(
                "SELECT * FROM Projects WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM Projects WHERE user_id = ? AND status != 'archived' ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()
        return [dict(r) for r in rows]


def get_project(user_id: str, project_id: str) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM Projects WHERE id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()
        return dict(row) if row else None


def update_project(
    user_id: str,
    project_id: str,
    name: Optional[str] = None,
    description: Optional[str] = None,
    main_goal: Optional[str] = None,
    status: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        if not row:
            return None
        conn.execute(
            """
            UPDATE Projects
            SET name = COALESCE(?, name),
                description = COALESCE(?, description),
                main_goal = COALESCE(?, main_goal),
                status = COALESCE(?, status),
                updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (name, description, main_goal, status, _now_iso(), project_id, user_id),
        )
        conn.commit()
        updated = conn.execute("SELECT * FROM Projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        return dict(updated)


def delete_project(user_id: str, project_id: str, confirmed: bool = False) -> bool:
    if not confirmed:
        return False
    with get_connection() as conn:
        cur = conn.execute("DELETE FROM Projects WHERE id = ? AND user_id = ?", (project_id, user_id))
        conn.commit()
        return cur.rowcount > 0


def add_project_memory(user_id: str, project_id: str, content: str, memory_type: str = "decision") -> bool:
    clean = (content or "").strip()
    if not clean or _contains_secret(clean):
        return False
    now = _now_iso()
    with get_connection() as conn:
        proj = conn.execute("SELECT id FROM Projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        if not proj:
            return False
        conn.execute(
            """
            INSERT INTO Project_Memory (project_id, user_id, memory_type, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (project_id, user_id, memory_type, clean, now),
        )
        conn.execute("UPDATE Projects SET updated_at = ? WHERE id = ? AND user_id = ?", (now, project_id, user_id))
        conn.commit()
        return True


def add_task(user_id: str, project_id: str, title: str) -> Optional[Dict[str, Any]]:
    task_id = f"task_{uuid.uuid4().hex[:8]}"
    now = _now_iso()
    with get_connection() as conn:
        proj = conn.execute("SELECT id FROM Projects WHERE id = ? AND user_id = ?", (project_id, user_id)).fetchone()
        if not proj:
            return None
        conn.execute(
            """
            INSERT INTO Tasks (id, project_id, user_id, title, status, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'pending', ?, ?)
            """,
            (task_id, project_id, user_id, title.strip(), now, now),
        )
        conn.commit()
    recompute_project_progress(user_id, project_id)
    with get_connection() as conn:
        row = conn.execute("SELECT * FROM Tasks WHERE id = ? AND user_id = ?", (task_id, user_id)).fetchone()
        return dict(row) if row else None


def update_task_status(user_id: str, project_id: str, task_id: str, status: str) -> Optional[int]:
    if status not in ("pending", "in_progress", "done"):
        return None
    with get_connection() as conn:
        cur = conn.execute(
            "UPDATE Tasks SET status = ?, updated_at = ? WHERE id = ? AND project_id = ? AND user_id = ?",
            (status, _now_iso(), task_id, project_id, user_id),
        )
        conn.commit()
        if cur.rowcount == 0:
            return None
    return recompute_project_progress(user_id, project_id)


def recompute_project_progress(user_id: str, project_id: str) -> int:
    with get_connection() as conn:
        total = conn.execute(
            "SELECT COUNT(*) AS cnt FROM Tasks WHERE project_id = ? AND user_id = ?",
            (project_id, user_id),
        ).fetchone()["cnt"]
        done = conn.execute(
            "SELECT COUNT(*) AS cnt FROM Tasks WHERE project_id = ? AND user_id = ? AND status = 'done'",
            (project_id, user_id),
        ).fetchone()["cnt"]
        pct = int(round((done / total) * 100)) if total > 0 else 0
        conn.execute(
            "UPDATE Projects SET progress_pct = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (pct, _now_iso(), project_id, user_id),
        )
        conn.commit()
        return pct


def build_scoped_context(user_id: str, project_id: Optional[str] = None) -> str:
    parts: List[str] = [
        "الهوية الرسمية: ATHEER XAI | INTELLIGENCE BEYOND LIMITS | FOUNDED BY DAWOOD HASSAN AL-MASHIKHI | تاريخ الإطلاق: 5 ديسمبر 2026."
    ]
    user_mems = list_user_memories(user_id)[:10]
    if user_mems:
        parts.append("ذاكرة المستخدم:\n- " + "\n- ".join(m["content"] for m in user_mems))

    if project_id:
        proj = get_project(user_id, project_id)
        if proj:
            with get_connection() as conn:
                pmems = conn.execute(
                    "SELECT memory_type, content FROM Project_Memory WHERE project_id = ? AND user_id = ? ORDER BY id DESC LIMIT 10",
                    (project_id, user_id),
                ).fetchall()
                tasks = conn.execute(
                    "SELECT title, status FROM Tasks WHERE project_id = ? AND user_id = ? ORDER BY created_at ASC",
                    (project_id, user_id),
                ).fetchall()
            proj_block = [
                f"المشروع النشط حاليًا (معزول عن باقي المشاريع): {proj['name']}",
                f"الوصف: {proj['description']}",
                f"الهدف الرئيسي: {proj['main_goal']}",
                f"نسبة الإنجاز الفعلية: {proj['progress_pct']}%",
            ]
            if proj.get("auto_summary"):
                proj_block.append(f"ملخص المشروع: {proj['auto_summary']}")
            if pmems:
                proj_block.append("قرارات وذاكرة هذا المشروع:\n- " + "\n- ".join(r["content"] for r in pmems))
            if tasks:
                proj_block.append("مهام هذا المشروع:\n- " + "\n- ".join(f"[{t['status']}] {t['title']}" for t in tasks))
            parts.append("\n".join(proj_block))
    return "\n\n".join(parts)
