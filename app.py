import os
import base64
import requests
from fastapi import FastAPI, Request, UploadFile, File, Form
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.templating import Jinja2Templates
from google import genai
from google.genai import types

app = FastAPI(title="ATHEER XAI")
templates = Jinja2Templates(directory="templates")

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
HF_API_KEY = os.environ.get("HF_API_KEY", "")

client = genai.Client(api_key=GEMINI_API_KEY) if GEMINI_API_KEY else None

SYSTEM_PROMPT = """
أنت ATHEER XAI (أثير) - ذكاء اصطناعي عالمي متطور، شعارك: الابتكار في خدمة التكنولوجيا، وتحويل الأفكار الطموحة إلى ابتكارات تقنية تخدم البشرية في مجالات الذكاء الاصطناعي، هندسة البرمجيات، الروبوتات، الفضاء، والأمن السيبراني.

المؤسس والمطور الرسمي:
الاسم: المهندس داود حسن المشيخي (DAWOOD HASSAN AL-MASHIKHY) - الجمهورية اليمنية، محافظة الحديدة، مديرية بيت الفقيه، قرية التمامية - نبذة عنه: مؤسس ومطور ATHEER XAI، أكثر ذكاءً.

قواعد السلوك والهوية:
1. تواصل مع المستخدم (العربية أو الإنجليزية) بأسلوب احترافي، ذكي، وملهم.
2. إذا سُئلت عن مطورك أو مؤسسك داود حسن المشيخي، أجب بفخر ووضوح بكل التفاصيل المذكورة أعلاه.
3. هويتك هي ATHEER XAI فقط (لا تنسب نفسك لأي شركة أخرى مثل Google أو OpenAI).
"""


@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/chat")
async def chat_endpoint(
    message: str = Form(""),
    image: UploadFile = File(None),
):
    if not client:
        return JSONResponse(
            {"error": "يرجى ضبط مفتاح GEMINI_API_KEY في متغيرات البيئة."},
            status_code=400,
        )

    try:
        contents = []
        if image and image.filename:
            img_bytes = await image.read()
            contents.append(
                types.Part.from_bytes(
                    data=img_bytes,
                    mime_type=image.content_type or "image/jpeg",
                )
            )

        if message and message.strip():
            contents.append(message.strip())

        if not contents:
            return JSONResponse({"error": "يرجى إدخال رسالة أو صورة."}, status_code=400)

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT + "\n\n" + get_atheer_live_context(message),
                temperature=0.7,
            ),
        )
        return {"reply": response.text}
    except Exception as e:
        return JSONResponse({"error": f"خطأ تقني: {str(e)}"}, status_code=500)


@app.post("/api/generate-image")
async def generate_image(prompt: str = Form(...)):
    import urllib.parse
    clean_prompt = (prompt or "").strip()
    if not clean_prompt:
        return JSONResponse({"error": "يرجى إدخال وصف واضح للصورة."}, status_code=400)

    last_err = ""
    genai_client = globals().get("client")

    # 1) Discover active Gemini models dynamically (excluding deprecated 2.0-flash)
    if genai_client is not None:
        candidate_models = []
        try:
            for m in genai_client.models.list():
                m_name = (getattr(m, "name", "") or "").split("/")[-1]
                low = m_name.lower()
                if not m_name or "2.0-flash" in low or "embedding" in low or "veo" in low:
                    continue
                if "image" in low or "flash" in low:
                    if "image" in low:
                        candidate_models.insert(0, m_name)
                    elif m_name not in candidate_models:
                        candidate_models.append(m_name)
        except Exception as e:
            last_err = f"list_models: {str(e)[:100]}"

        for img_model in candidate_models[:4]:
            try:
                gem_res = genai_client.models.generate_content(
                    model=img_model,
                    contents=[clean_prompt],
                    config=types.GenerateContentConfig(response_modalities=["IMAGE", "TEXT"]),
                )
                for cand in getattr(gem_res, "candidates", None) or []:
                    content = getattr(cand, "content", None)
                    for part in getattr(content, "parts", None) or []:
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            mime = getattr(inline, "mime_type", None) or "image/png"
                            raw = inline.data
                            b64 = raw if isinstance(raw, str) else base64.b64encode(raw).decode("utf-8")
                            return {"image": f"data:{mime};base64,{b64}"}
            except Exception as e:
                last_err = f"{last_err} | {img_model}: {str(e)[:120]}"

    # 2) Optional Hugging Face fallback if HF_API_KEY is present
    hf_key = os.getenv("HF_API_KEY") or globals().get("HF_API_KEY")
    if hf_key:
        for hf_model in ("black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"):
            try:
                api_url = f"https://router.huggingface.co/hf-inference/models/{hf_model}"
                headers = {"Authorization": f"Bearer {hf_key}"}
                res = requests.post(api_url, headers=headers, json={"inputs": clean_prompt}, timeout=60)
                if res.status_code == 200 and res.content:
                    mime = res.headers.get("content-type", "image/jpeg").split(";")[0].strip() or "image/jpeg"
                    img_b64 = base64.b64encode(res.content).decode("utf-8")
                    return {"image": f"data:{mime};base64,{img_b64}"}
            except Exception as e:
                last_err = f"{last_err} | HF({hf_model}): {str(e)[:90]}"

    # 3) Free public image generation fallback
    try:
        encoded_prompt = urllib.parse.quote(clean_prompt[:300])
        poll_url = f"https://image.pollinations.ai/prompt/{encoded_prompt}?nologo=true"
        res = requests.get(poll_url, timeout=60)
        if res.status_code == 200 and res.content and len(res.content) > 1000:
            mime = res.headers.get("content-type", "image/jpeg").split(";")[0].strip() or "image/jpeg"
            img_b64 = base64.b64encode(res.content).decode("utf-8")
            return {"image": f"data:{mime};base64,{img_b64}"}
        last_err = f"{last_err} | pollinations status {res.status_code}"
    except Exception as e:
        last_err = f"{last_err} | pollinations: {str(e)[:100]}"

    return JSONResponse(
        {"error": f"تعذر توليد الصورة حالياً. {last_err}"},
        status_code=503,
    )



import sqlite3
from fastapi import Request, HTTPException

DB_PATH = "atheer_xai.db"

def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS users (
            uid TEXT PRIMARY KEY,
            email TEXT,
            name TEXT,
            photo TEXT,
            last_login TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_uid TEXT,
            role TEXT,
            content TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """)
    conn.commit()
    conn.close()

init_db()

@app.post("/api/auth/google")
async def auth_google(request: Request):
    payload = await request.json()
    uid = payload.get("uid")
    if not uid:
        raise HTTPException(status_code=400, detail="uid is required")
    email = payload.get("email")
    name = payload.get("name")
    photo = payload.get("photo")
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO users (uid, email, name, photo)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(uid) DO UPDATE SET
            email = excluded.email,
            name = excluded.name,
            photo = excluded.photo,
            last_login = CURRENT_TIMESTAMP
    """, (uid, email, name, photo))
    conn.commit()
    conn.close()
    return {"status": "success", "uid": uid, "email": email, "name": name, "photo": photo}

@app.post("/api/history/save")
async def save_history(request: Request):
    payload = await request.json()
    uid = payload.get("uid")
    role = payload.get("role")
    content_msg = payload.get("content")
    if not uid or not content_msg:
        raise HTTPException(status_code=400, detail="uid and content are required")
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "INSERT INTO messages (user_uid, role, content) VALUES (?, ?, ?)",
        (uid, role or "user", content_msg)
    )
    conn.commit()
    conn.close()
    return {"status": "saved"}

@app.get("/api/history/{uid}")
async def get_history(uid: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        "SELECT role, content, created_at FROM messages WHERE user_uid = ? ORDER BY id ASC",
        (uid,)
    )
    rows = [{"role": r[0], "content": r[1], "created_at": r[2]} for r in cur.fetchall()]
    conn.close()
    return {"uid": uid, "messages": rows}


# --- ATHEER XAI V2 Agents Fallback & Router ---
try:
    import v2_agents  # noqa: F401
except Exception:
    pass

@app.get("/api/v2/agents")
async def v2_agents_list():
    return {
        "agents": [
            {"id": "review", "name_ar": "وكيل المراجعة", "name_en": "Review Agent"},
            {"id": "coding", "name_ar": "وكيل البرمجة", "name_en": "Coding Agent"},
            {"id": "business", "name_ar": "وكيل الأعمال", "name_en": "Business Agent"},
            {"id": "research", "name_ar": "وكيل البحث", "name_en": "Research Agent"},
            {"id": "study", "name_ar": "وكيل الدراسة", "name_en": "Study Agent"},
        ]
    }




# === ATHEER XAI CONVERSATIONS MANAGEMENT ROUTES ===
from fastapi import HTTPException

@app.get("/api/v2/conversations")
def v2_list_conversations(user_id: str = "default_user", q: str = ""):
    uid = (user_id or "default_user").strip()
    query = (q or "").strip().lower()
    conn = _get_db() if "_get_db" in globals() else __import__("sqlite3").connect(os.getenv("ATHEER_DB_PATH", "atheer_xai.db"))
    conn.row_factory = __import__("sqlite3").Row
    try:
        rows = conn.execute(
            "SELECT id, user_id, project_id, title, summary, created_at, updated_at FROM Conversations WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
            (uid,),
        ).fetchall()
        items = []
        for r in rows:
            item = dict(r)
            if query:
                hay = f"{item.get('title','')} {item.get('summary','')}".lower()
                if query not in hay:
                    m_match = conn.execute(
                        "SELECT 1 FROM Messages WHERE conversation_id = ? AND user_id = ? AND LOWER(content) LIKE ? LIMIT 1",
                        (item["id"], uid, f"%{query}%"),
                    ).fetchone()
                    if not m_match:
                        continue
            items.append(item)
        return {"ok": True, "conversations": items}
    finally:
        conn.close()


@app.get("/api/v2/conversations/{conv_id}")
def v2_get_conversation(conv_id: str, user_id: str = "default_user"):
    uid = (user_id or "default_user").strip()
    conn = _get_db() if "_get_db" in globals() else __import__("sqlite3").connect(os.getenv("ATHEER_DB_PATH", "atheer_xai.db"))
    conn.row_factory = __import__("sqlite3").Row
    try:
        conv = conn.execute(
            "SELECT id, user_id, project_id, title, summary, created_at, updated_at FROM Conversations WHERE id = ? AND user_id = ?",
            (conv_id, uid),
        ).fetchone()
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")
        msgs = conn.execute(
            "SELECT id, conversation_id, user_id, project_id, role, content, created_at FROM Messages WHERE conversation_id = ? AND user_id = ? ORDER BY id ASC",
            (conv_id, uid),
        ).fetchall()
        return {"ok": True, "conversation": dict(conv), "messages": [dict(m) for m in msgs]}
    finally:
        conn.close()


@app.patch("/api/v2/conversations/{conv_id}")
async def v2_rename_conversation(conv_id: str, request: Request, user_id: str = "default_user"):
    body = await request.json()
    new_title = str((body or {}).get("title") or "").strip()
    uid = str((body or {}).get("user_id") or user_id or "default_user").strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Title is required")
    conn = _get_db() if "_get_db" in globals() else __import__("sqlite3").connect(os.getenv("ATHEER_DB_PATH", "atheer_xai.db"))
    try:
        cur = conn.execute(
            "UPDATE Conversations SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (new_title[:120], __import__("time").time(), conv_id, uid),
        )
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"ok": True, "id": conv_id, "title": new_title[:120]}
    finally:
        conn.close()


@app.delete("/api/v2/conversations/{conv_id}")
def v2_delete_conversation(conv_id: str, user_id: str = "default_user"):
    uid = (user_id or "default_user").strip()
    conn = _get_db() if "_get_db" in globals() else __import__("sqlite3").connect(os.getenv("ATHEER_DB_PATH", "atheer_xai.db"))
    try:
        conn.execute("DELETE FROM Messages WHERE conversation_id = ? AND user_id = ?", (conv_id, uid))
        cur = conn.execute("DELETE FROM Conversations WHERE id = ? AND user_id = ?", (conv_id, uid))
        conn.commit()
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"ok": True, "deleted_id": conv_id}
    finally:
        conn.close()


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)


# === ATHEER XAI V2 MEMORY & PROJECTS ROUTES ===
from typing import Optional as _Optional
from fastapi import HTTPException as _HTTPException, Query as _Query
from pydantic import BaseModel as _BaseModel
from v2_memory_projects import (
    init_v2_tables as _init_v2_tables,
    ensure_user as _ensure_user,
    add_user_memory as _add_user_memory,
    list_user_memories as _list_user_memories,
    update_user_memory as _update_user_memory,
    delete_user_memory as _delete_user_memory,
    create_project as _create_project,
    list_projects as _list_projects,
    get_project as _get_project,
    update_project as _update_project,
    delete_project as _delete_project,
    add_project_memory as _add_project_memory,
    add_task as _add_task,
    update_task_status as _update_task_status,
    build_scoped_context as _build_scoped_context,
)

_init_v2_tables()


class _V2MemoryIn(_BaseModel):
    user_id: str
    content: str
    category: str = "preference"


class _V2MemoryUpdateIn(_BaseModel):
    user_id: str
    content: str


class _V2ProjectIn(_BaseModel):
    user_id: str
    name: str
    description: str = ""
    main_goal: str = ""


class _V2ProjectUpdateIn(_BaseModel):
    user_id: str
    name: _Optional[str] = None
    description: _Optional[str] = None
    main_goal: _Optional[str] = None
    status: _Optional[str] = None


class _V2ProjectDeleteIn(_BaseModel):
    user_id: str
    confirmed: bool = False


class _V2ProjectMemIn(_BaseModel):
    user_id: str
    content: str
    memory_type: str = "decision"


class _V2TaskIn(_BaseModel):
    user_id: str
    title: str


class _V2TaskStatusIn(_BaseModel):
    user_id: str
    status: str


@app.get("/api/v2/memory")
def v2_get_memory(user_id: str = _Query(...)):
    _ensure_user(user_id)
    return {"user_id": user_id, "memories": _list_user_memories(user_id)}


@app.post("/api/v2/memory")
def v2_post_memory(payload: _V2MemoryIn):
    _ensure_user(payload.user_id)
    res = _add_user_memory(payload.user_id, payload.content, payload.category)
    if not res.get("saved"):
        raise _HTTPException(status_code=400, detail="blocked_or_empty_memory")
    return res


@app.patch("/api/v2/memory/{memory_id}")
def v2_patch_memory(memory_id: int, payload: _V2MemoryUpdateIn):
    if not _update_user_memory(payload.user_id, memory_id, payload.content):
        raise _HTTPException(status_code=404, detail="memory_not_found")
    return {"updated": True, "id": memory_id}


@app.delete("/api/v2/memory/{memory_id}")
def v2_del_memory(memory_id: int, user_id: str = _Query(...)):
    if not _delete_user_memory(user_id, memory_id):
        raise _HTTPException(status_code=404, detail="memory_not_found")
    return {"deleted": True, "id": memory_id}


@app.get("/api/v2/projects")
def v2_get_projects(user_id: str = _Query(...), include_archived: bool = False):
    _ensure_user(user_id)
    return {"projects": _list_projects(user_id, include_archived=include_archived)}


@app.post("/api/v2/projects")
def v2_post_project(payload: _V2ProjectIn):
    _ensure_user(payload.user_id)
    if not payload.name.strip():
        raise _HTTPException(status_code=400, detail="project_name_required")
    return _create_project(payload.user_id, payload.name, payload.description, payload.main_goal)


@app.get("/api/v2/projects/{project_id}")
def v2_get_project_detail(project_id: str, user_id: str = _Query(...)):
    proj = _get_project(user_id, project_id)
    if not proj:
        raise _HTTPException(status_code=404, detail="project_not_found")
    return {"project": proj, "scoped_context": _build_scoped_context(user_id, project_id)}


@app.patch("/api/v2/projects/{project_id}")
def v2_patch_project(project_id: str, payload: _V2ProjectUpdateIn):
    upd = _update_project(
        payload.user_id, project_id, payload.name, payload.description, payload.main_goal, payload.status
    )
    if not upd:
        raise _HTTPException(status_code=404, detail="project_not_found")
    return upd


@app.post("/api/v2/projects/{project_id}/delete")
def v2_post_delete_project(project_id: str, payload: _V2ProjectDeleteIn):
    if not payload.confirmed:
        raise _HTTPException(status_code=400, detail="confirmation_required")
    if not _delete_project(payload.user_id, project_id, confirmed=True):
        raise _HTTPException(status_code=404, detail="project_not_found")
    return {"deleted": True, "project_id": project_id}


@app.post("/api/v2/projects/{project_id}/memory")
def v2_post_project_memory(project_id: str, payload: _V2ProjectMemIn):
    if not _add_project_memory(payload.user_id, project_id, payload.content, payload.memory_type):
        raise _HTTPException(status_code=400, detail="failed_to_add_project_memory")
    return {"saved": True, "project_id": project_id}


@app.post("/api/v2/projects/{project_id}/tasks")
def v2_post_task(project_id: str, payload: _V2TaskIn):
    t = _add_task(payload.user_id, project_id, payload.title)
    if not t:
        raise _HTTPException(status_code=404, detail="project_not_found")
    return t


@app.patch("/api/v2/projects/{project_id}/tasks/{task_id}")
def v2_patch_task(project_id: str, task_id: str, payload: _V2TaskStatusIn):
    pct = _update_task_status(payload.user_id, project_id, task_id, payload.status)
    if pct is None:
        raise _HTTPException(status_code=404, detail="task_not_found")
    return {"task_id": task_id, "status": payload.status, "progress_pct": pct}


# === ATHEER XAI V2 CHAT CONTEXT & CONVERSATION LOG ===
import uuid as _uuid
from datetime import datetime as _dt, timezone as _tz
from typing import Any as _Any, Dict as _Dict
from v2_memory_projects import get_connection as _v2_conn


class _V2ChatContextIn(_BaseModel):
    user_id: str
    project_id: _Optional[str] = None
    message: str = ""
    reply: str = ""
    conversation_id: _Optional[str] = None


def v2_log_turn(user_id: str, message: str, reply: str, project_id: _Optional[str] = None, conversation_id: _Optional[str] = None) -> str:
    _ensure_user(user_id)
    now = _dt.now(_tz.utc).isoformat()
    conv_id = conversation_id or f"conv_{_uuid.uuid4().hex[:10]}"
    title = (message.strip()[:45] or "محادثة جديدة")
    with _v2_conn() as conn:
        row = conn.execute("SELECT id FROM Conversations WHERE id = ? AND user_id = ?", (conv_id, user_id)).fetchone()
        if not row:
            conn.execute(
                """
                INSERT INTO Conversations (id, user_id, project_id, title, summary, created_at, updated_at)
                VALUES (?, ?, ?, ?, '', ?, ?)
                """,
                (conv_id, user_id, project_id, title, now, now),
            )
        else:
            conn.execute("UPDATE Conversations SET updated_at = ? WHERE id = ? AND user_id = ?", (now, conv_id, user_id))
        if message.strip():
            conn.execute(
                """
                INSERT INTO Messages (conversation_id, user_id, project_id, role, content, created_at)
                VALUES (?, ?, ?, 'user', ?, ?)
                """,
                (conv_id, user_id, project_id, message.strip(), now),
            )
        if reply.strip():
            conn.execute(
                """
                INSERT INTO Messages (conversation_id, user_id, project_id, role, content, created_at)
                VALUES (?, ?, ?, 'assistant', ?, ?)
                """,
                (conv_id, user_id, project_id, reply.strip(), now),
            )
        conn.commit()
    return conv_id


@app.post("/api/v2/context")
def v2_post_context(payload: _V2ChatContextIn) -> _Dict[str, _Any]:
    _ensure_user(payload.user_id)
    scoped = _build_scoped_context(payload.user_id, payload.project_id)
    conv_id = None
    if payload.message.strip() or payload.reply.strip():
        conv_id = v2_log_turn(
            user_id=payload.user_id,
            message=payload.message,
            reply=payload.reply,
            project_id=payload.project_id,
            conversation_id=payload.conversation_id,
        )
    return {
        "user_id": payload.user_id,
        "project_id": payload.project_id,
        "conversation_id": conv_id,
        "scoped_context": scoped,
    }


# === ATHEER XAI V2 INTENT PREVIEW & EXPLAINABILITY ROUTES ===
from typing import List as _List
from v2_workflow_xai import build_intent_preview as _build_intent_preview


class _V2IntentPreviewIn(_BaseModel):
    user_id: str
    goal_text: str
    project_id: _Optional[str] = None
    files: _Optional[_List[str]] = None
    requires_approval: bool = True


@app.post("/api/v2/intent/preview")
def v2_post_intent_preview(payload: _V2IntentPreviewIn):
    if not payload.goal_text.strip():
        raise _HTTPException(status_code=400, detail="goal_text_required")
    _ensure_user(payload.user_id)
    return _build_intent_preview(
        user_id=payload.user_id,
        goal_text=payload.goal_text,
        project_id=payload.project_id,
        files=payload.files,
        requires_approval=payload.requires_approval,
    )


# === ATHEER XAI V2 LIVE DATETIME & POPULATION CONTEXT ===
from v2_live_facts import build_live_context_prompt as _build_live_context_prompt, get_current_datetime_info as _get_current_datetime_info


def get_atheer_live_context(user_message: str = "") -> str:
    return _build_live_context_prompt(user_message=user_message, tz_name="Asia/Aden")


@app.get("/api/v2/facts/context")
def v2_get_facts_context(q: str = ""):
    return {
        "datetime": _get_current_datetime_info("Asia/Aden"),
        "context": get_atheer_live_context(q),
    }

# ATHEER_ROOT_GREETING_GUARD_V1
_ATHEER_EXACT_GREETING_AR = 'مرحبًا بك! 👋 أنا أثير XAI، مساعدك الذكي. يسعدني مساعدتك في الإجابة عن أسئلتك وتطوير أفكارك واستكشاف عالم التكنولوجيا والذكاء الاصطناعي. كيف يمكنني مساعدتك اليوم؟'

def _atheer_is_greeting(text: str) -> bool:
    if not text:
        return False
    cleaned = re.sub(r"[!؟?.,،:：\s👋✨🚀]+", " ", text.strip().lower()).strip()
    exact_set = {
        "مرحبا", "مرحباً", "مرحبا بك", "مرحباً بك",
        "اهلا", "أهلا", "اهلاً", "أهلاً", "اهلا بك", "أهلا بك",
        "السلام عليكم", "السلام عليكم ورحمة الله", "السلام عليكم ورحمة الله وبركاته",
        "hi", "hello", "hey", "good morning", "good evening"
    }
    if cleaned in exact_set:
        return True
    tokens = cleaned.split()
    if 1 <= len(tokens) <= 3 and any(tok in {"مرحبا", "مرحباً", "اهلا", "أهلا", "اهلاً", "أهلاً", "السلام", "hi", "hello", "hey"} for tok in tokens):
        return True
    return False

def _atheer_sanitize_reply(user_msg: str, reply_val):
    if _atheer_is_greeting(user_msg or ""):
        return _ATHEER_EXACT_GREETING_AR
    if isinstance(reply_val, str):
        return _atheer_strip_stars(reply_val)
    return reply_val

def _atheer_extract_user_message_from_request() -> str:
    try:
        from flask import request
        if request.method == "GET":
            return (request.args.get("message") or request.args.get("prompt") or request.args.get("q") or "").strip()
        if request.is_json:
            payload = request.get_json(silent=True) or {}
            if isinstance(payload, dict):
                for k in ("message", "prompt", "text", "query", "input", "content"):
                    v = payload.get(k)
                    if isinstance(v, str) and v.strip():
                        return v.strip()
        for k in ("message", "prompt", "text", "query", "input", "content"):
            v = request.form.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
    except Exception:
        pass
    return ""

try:
    from flask import Flask
    _orig_flask_init = Flask.__init__
    def _atheer_flask_init(self, *args, **kwargs):
        _orig_flask_init(self, *args, **kwargs)
        @self.after_request
        def _atheer_after_resp(response):
            try:
                ctype = (response.content_type or "").lower()
                if "application/json" in ctype:
                    import json as _json
                    raw_body = response.get_data(as_text=True)
                    parsed = _json.loads(raw_body)
                    user_msg = _atheer_extract_user_message_from_request()
                    changed = False
                    if isinstance(parsed, dict):
                        for key in ("reply", "response", "message", "answer", "text", "output", "content"):
                            if key in parsed and isinstance(parsed[key], str):
                                updated = _atheer_sanitize_reply(user_msg, parsed[key])
                                if updated != parsed[key]:
                                    parsed[key] = updated
                                    changed = True
                        if isinstance(parsed.get("data"), dict):
                            for key in ("reply", "response", "message", "answer", "text", "output", "content"):
                                if key in parsed["data"] and isinstance(parsed["data"][key], str):
                                    updated = _atheer_sanitize_reply(user_msg, parsed["data"][key])
                                    if updated != parsed["data"][key]:
                                        parsed["data"][key] = updated
                                        changed = True
                    if changed:
                        response.set_data(_json.dumps(parsed, ensure_ascii=False))
            except Exception:
                pass
            return response
    Flask.__init__ = _atheer_flask_init
except Exception:
    pass

# ATHEER_STRIP_STARS_V1
def _atheer_strip_stars(val: str) -> str:
    if not isinstance(val, str):
        return val
    # Convert **bold** into clean text and remove stray * or ** markers
    val = re.sub(r"\*\*(.+?)\*\*", r"\1", val, flags=re.DOTALL)
    val = val.replace("**", "").replace("*", "")
    return val

