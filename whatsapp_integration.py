import hashlib
import hmac
import json
import os
import sqlite3
import time
from typing import Any, Dict, List, Optional

import requests
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

DB_PATH = os.getenv("ATHEER_DB_PATH", "atheer_xai.db")
GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")

router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])


def _get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_whatsapp_tables() -> None:
    conn = _get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS whatsapp_processed_messages (
                message_id TEXT PRIMARY KEY,
                wa_id TEXT NOT NULL,
                msg_type TEXT,
                created_at REAL NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS whatsapp_account_links (
                wa_id TEXT PRIMARY KEY,
                atheer_user_id TEXT NOT NULL,
                verified INTEGER NOT NULL DEFAULT 0,
                link_code TEXT,
                updated_at REAL NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS whatsapp_conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wa_id TEXT NOT NULL,
                linked_user_id TEXT,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS whatsapp_message_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                wa_id TEXT NOT NULL,
                direction TEXT NOT NULL,
                status TEXT NOT NULL,
                detail TEXT,
                created_at REAL NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


init_whatsapp_tables()


def is_duplicate_message(message_id: str) -> bool:
    if not message_id:
        return False
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT 1 FROM whatsapp_processed_messages WHERE message_id = ?",
            (message_id,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()


def mark_message_processed(message_id: str, wa_id: str, msg_type: str) -> None:
    if not message_id:
        return
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT OR IGNORE INTO whatsapp_processed_messages (message_id, wa_id, msg_type, created_at)
            VALUES (?, ?, ?, ?)
            """,
            (message_id, wa_id, msg_type, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def log_message_event(wa_id: str, direction: str, status: str, detail: str = "") -> None:
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT INTO whatsapp_message_logs (wa_id, direction, status, detail, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (wa_id, direction, status, detail[:500], time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def get_linked_user_id(wa_id: str) -> Optional[str]:
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT atheer_user_id FROM whatsapp_account_links WHERE wa_id = ? AND verified = 1",
            (wa_id,),
        ).fetchone()
        return row["atheer_user_id"] if row else None
    finally:
        conn.close()


def handle_link_command(wa_id: str, text: str) -> Optional[str]:
    clean = (text or "").strip()
    if clean.lower().startswith("/link ") or clean.startswith("ربط "):
        parts = clean.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            target_user = parts[1].strip()
            conn = _get_conn()
            try:
                conn.execute(
                    """
                    INSERT INTO whatsapp_account_links (wa_id, atheer_user_id, verified, updated_at)
                    VALUES (?, ?, 1, ?)
                    ON CONFLICT(wa_id) DO UPDATE SET
                        atheer_user_id = excluded.atheer_user_id,
                        verified = 1,
                        updated_at = excluded.updated_at
                    """,
                    (wa_id, target_user, time.time()),
                )
                conn.commit()
            finally:
                conn.close()
            return f"تم ربط رقم واتساب بحساب ATHEER XAI ({target_user}) بنجاح، وستتم مشاركة الذاكرة بشكل معزول وآمن."
    if clean.lower() in ("/unlink", "فك الربط"):
        conn = _get_conn()
        try:
            conn.execute("DELETE FROM whatsapp_account_links WHERE wa_id = ?", (wa_id,))
            conn.commit()
        finally:
            conn.close()
        return "تم فك ربط حساب ATHEER XAI عن رقم واتساب هذا."
    return None


def save_wa_turn(wa_id: str, role: str, content: str) -> None:
    linked_user = get_linked_user_id(wa_id)
    conn = _get_conn()
    try:
        conn.execute(
            """
            INSERT INTO whatsapp_conversations (wa_id, linked_user_id, role, content, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (wa_id, linked_user, role, content, time.time()),
        )
        conn.commit()
    finally:
        conn.close()


def get_wa_history(wa_id: str, limit: int = 8) -> List[Dict[str, str]]:
    linked_user = get_linked_user_id(wa_id)
    conn = _get_conn()
    try:
        if linked_user:
            rows = conn.execute(
                """
                SELECT role, content FROM whatsapp_conversations
                WHERE wa_id = ? OR linked_user_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (wa_id, linked_user, limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT role, content FROM whatsapp_conversations
                WHERE wa_id = ?
                ORDER BY id DESC LIMIT ?
                """,
                (wa_id, limit),
            ).fetchall()
        ordered = list(reversed(rows))
        return [{"role": r["role"], "content": r["content"]} for r in ordered]
    finally:
        conn.close()


def verify_webhook_signature(raw_body: bytes, signature_header: Optional[str]) -> bool:
    app_secret = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    if not app_secret:
        return True
    if not signature_header or not signature_header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    provided = signature_header.split("=", 1)[1].strip()
    return hmac.compare_digest(expected, provided)


def download_whatsapp_media(media_id: str, access_token: str) -> Optional[Dict[str, Any]]:
    meta_url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{media_id}"
    headers = {"Authorization": f"Bearer {access_token}"}
    meta_res = requests.get(meta_url, headers=headers, timeout=30)
    if meta_res.status_code != 200:
        return None
    media_info = meta_res.json()
    media_url = media_info.get("url")
    if not media_url:
        return None
    bin_res = requests.get(media_url, headers=headers, timeout=45)
    if bin_res.status_code != 200:
        return None
    return {
        "bytes": bin_res.content,
        "mime_type": media_info.get("mime_type") or bin_res.headers.get("content-type") or "application/octet-stream",
    }


def generate_gemini_reply_for_wa(
    wa_id: str,
    prompt_text: str,
    media_bytes: Optional[bytes] = None,
    media_mime: Optional[str] = None,
) -> str:
    import globals as _unused  # noqa: F401
    import app as main_app

    genai_client = getattr(main_app, "client", None)
    history = get_wa_history(wa_id, limit=6)
    history_str = "\n".join([f"{m['role']}: {m['content']}" for m in history])

    system_instruction = (
        "أنت ATHEER XAI (أثير)، مساعد ذكاء اصطناعي مطوّر بواسطة المهندس داود حسن المشيخي. "
        "أجب بوضوح واحترافية بنفس لغة المستخدم (العربية أو الإنجليزية). "
        "حافظ على سياق المحادثة الحالية فقط دون خلط بيانات مستخدمين آخرين."
    )
    full_prompt = (
        f"{system_instruction}\n\n"
        f"سياق المحادثة السابقة لهذا المستخدم:\n{history_str}\n\n"
        f"رسالة المستخدم الحالية:\n{prompt_text or 'يرجى تحليل المرفق والرد.'}"
    )

    if genai_client is not None:
        models_to_try = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
        for model_name in models_to_try:
            try:
                contents: List[Any] = [full_prompt]
                if media_bytes and media_mime:
                    from google.genai import types as genai_types
                    contents.append(genai_types.Part.from_bytes(data=media_bytes, mime_type=media_mime))
                res = genai_client.models.generate_content(model=model_name, contents=contents)
                reply_txt = (getattr(res, "text", None) or "").strip()
                if reply_txt:
                    return reply_txt
            except Exception:
                continue

    return "عذراً، تعذر الاتصال بمحرك الذكاء الاصطناعي حالياً. يرجى المحاولة مرة أخرى بعد قليل."


def send_whatsapp_text_message(to_wa_id: str, text_body: str) -> Dict[str, Any]:
    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_number_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    if not access_token or not phone_number_id:
        detail = "WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID is missing"
        log_message_event(to_wa_id, "outbound", "failed", detail)
        return {"ok": False, "error": detail}

    url = f"https://graph.facebook.com/{GRAPH_API_VERSION}/{phone_number_id}/messages"
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
    }
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to_wa_id,
        "type": "text",
        "text": {"preview_url": False, "body": text_body[:4000]},
    }
    try:
        res = requests.post(url, headers=headers, json=payload, timeout=30)
        ok = 200 <= res.status_code < 300
        status = "sent" if ok else "failed"
        log_message_event(to_wa_id, "outbound", status, res.text[:300])
        return {"ok": ok, "status_code": res.status_code, "response": res.text[:500]}
    except Exception as e:
        err_msg = str(e)
        log_message_event(to_wa_id, "outbound", "failed", err_msg)
        return {"ok": False, "error": err_msg}


@router.get("/webhook")
async def whatsapp_webhook_verify(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    expected_token = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
    if hub_mode == "subscribe" and expected_token and hub_verify_token == expected_token:
        return PlainTextResponse(content=hub_challenge or "", status_code=200)
    return JSONResponse({"error": "Webhook verification failed"}, status_code=403)


@router.post("/webhook")
async def whatsapp_webhook_receive(
    request: Request,
    x_hub_signature_256: Optional[str] = Header(default=None, alias="X-Hub-Signature-256"),
):
    raw_body = await request.body()
    if not verify_webhook_signature(raw_body, x_hub_signature_256):
        return JSONResponse({"error": "Invalid webhook signature"}, status_code=401)

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        return JSONResponse({"error": "Invalid JSON payload"}, status_code=400)

    access_token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()

    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for msg in value.get("messages", []):
                msg_id = msg.get("id", "")
                wa_id = msg.get("from", "")
                msg_type = msg.get("type", "unknown")

                if not wa_id or is_duplicate_message(msg_id):
                    continue

                mark_message_processed(msg_id, wa_id, msg_type)
                log_message_event(wa_id, "inbound", "received", f"type={msg_type}, id={msg_id}")

                user_text = ""
                media_bytes = None
                media_mime = None

                if msg_type == "text":
                    user_text = (msg.get("text") or {}).get("body", "").strip()
                elif msg_type == "image":
                    img_obj = msg.get("image") or {}
                    user_text = (img_obj.get("caption") or "حلل هذه الصورة بدقة وأجب بالعربية أو الإنجليزية حسب سياق السؤال.").strip()
                    if img_obj.get("id") and access_token:
                        media = download_whatsapp_media(img_obj["id"], access_token)
                        if media:
                            media_bytes = media["bytes"]
                            media_mime = media["mime_type"]
                elif msg_type == "audio":
                    aud_obj = msg.get("audio") or {}
                    user_text = "استمع إلى هذه الرسالة الصوتية أو فرّغ محتواها وأجب عليها بوضوح."
                    if aud_obj.get("id") and access_token:
                        media = download_whatsapp_media(aud_obj["id"], access_token)
                        if media:
                            media_bytes = media["bytes"]
                            media_mime = media["mime_type"]
                else:
                    user_text = f"استلمت رسالة من نوع {msg_type}. أخبر المستخدم بلطف أن النصوص والصور والرسائل الصوتية مدعومة."

                link_reply = handle_link_command(wa_id, user_text)
                if link_reply:
                    reply_text = link_reply
                else:
                    save_wa_turn(wa_id, "user", user_text)
                    
cd ~/ATHEER-XAI
cat <<'EOF' > whatsapp_integration.py
import hashlib, hmac, json, os, sqlite3, time
from typing import Any, Dict, List, Optional
import requests
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

DB_PATH = os.getenv("ATHEER_DB_PATH", "atheer_xai.db")
GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_tables() -> None:
    c = _conn()
    try:
        cur = c.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_processed_messages (message_id TEXT PRIMARY KEY, wa_id TEXT NOT NULL, msg_type TEXT, created_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_account_links (wa_id TEXT PRIMARY KEY, atheer_user_id TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, linked_user_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, created_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_message_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, direction TEXT NOT NULL, status TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)")
        c.commit()
    finally:
        c.close()

init_tables()

def is_dup(mid: str) -> bool:
    if not mid:
        return False
    c = _conn()
    try:
        return c.execute("SELECT 1 FROM whatsapp_processed_messages WHERE message_id = ?", (mid,)).fetchone() is not None
    finally:
        c.close()

def mark_seen(mid: str, wa_id: str, mtype: str) -> None:
    if not mid:
        return
    c = _conn()
    try:
        c.execute("INSERT OR IGNORE INTO whatsapp_processed_messages VALUES (?, ?, ?, ?)", (mid, wa_id, mtype, time.time()))
        c.commit()
    finally:
        c.close()

def log_evt(wa_id: str, direction: str, status: str, detail: str = "") -> None:
    c = _conn()
    try:
        c.execute("INSERT INTO whatsapp_message_logs (wa_id, direction, status, detail, created_at) VALUES (?, ?, ?, ?, ?)", (wa_id, direction, status, detail[:500], time.time()))
        c.commit()
    finally:
        c.close()

def linked_user(wa_id: str) -> Optional[str]:
    c = _conn()
    try:
        r = c.execute("SELECT atheer_user_id FROM whatsapp_account_links WHERE wa_id = ? AND verified = 1", (wa_id,)).fetchone()
        return r["atheer_user_id"] if r else None
    finally:
        c.close()

def handle_link(wa_id: str, text: str) -> Optional[str]:
    t = (text or "").strip()
    if t.lower().startswith("/link ") or t.startswith("ربط "):
        parts = t.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            uid = parts[1].strip()
            c = _conn()
            try:
                c.execute("INSERT INTO whatsapp_account_links (wa_id, atheer_user_id, verified, updated_at) VALUES (?, ?, 1, ?) ON CONFLICT(wa_id) DO UPDATE SET atheer_user_id=excluded.atheer_user_id, verified=1, updated_at=excluded.updated_at", (wa_id, uid, time.time()))
                c.commit()
            finally:
                c.close()
            return f"تم ربط رقم واتساب بحساب ATHEER XAI ({uid}) بنجاح."
    if t.lower() in ("/unlink", "فك الربط"):
        c = _conn()
        try:
            c.execute("DELETE FROM whatsapp_account_links WHERE wa_id = ?", (wa_id,))
            c.commit()
        finally:
            c.close()
        return "تم فك الربط بنجاح."
    return None

def save_turn(wa_id: str, role: str, content: str) -> None:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        c.execute("INSERT INTO whatsapp_conversations (wa_id, linked_user_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)", (wa_id, uid, role, content, time.time()))
        c.commit()
    finally:
        c.close()

def get_hist(wa_id: str, limit: int = 6) -> List[Dict[str, str]]:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        if uid:
            rows = c.execute("SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? OR linked_user_id = ? ORDER BY id DESC LIMIT ?", (wa_id, uid, limit)).fetchall()
        else:
            rows = c.execute("SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? ORDER BY id DESC LIMIT ?", (wa_id, limit)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    finally:
        c.close()

def valid_sig(raw: bytes, sig: Optional[str]) -> bool:
    secret = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    if not secret:
        return True
    if not sig or not sig.startswith("sha256="):
        return False
    exp = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(exp, sig.split("=", 1)[1].strip())

def fetch_media(media_id: str, token: str) -> Optional[Dict[str, Any]]:
    h = {"Authorization": f"Bearer {token}"}
    m = requests.get(f"https://graph.facebook.com/{GRAPH_API_VERSION}/{media_id}", headers=h, timeout=30)
    if m.status_code != 200 or not m.json().get("url"):
        return None
    b = requests.get(m.json()["url"], headers=h, timeout=45)
    if b.status_code != 200:
        return None
    return {"bytes": b.content, "mime_type": m.json().get("mime_type") or b.headers.get("content-type") or "application/octet-stream"}

def ask_gemini(wa_id: str, text: str, media_bytes: Optional[bytes] = None, media_mime: Optional[str] = None) -> str:
    import app as main_app
    client = getattr(main_app, "client", None)
    hist = "\n".join([f"{x['role']}: {x['content']}" for x in get_hist(wa_id, 6)])
    prompt = f"أنت ATHEER XAI (أثير) المطوّر بواسطة المهندس داود حسن المشيخي. أجب بنفس لغة المستخدم (عربي/إنجليزي) مع
cd ~/ATHEER-XAI
cat <<'EOF' > whatsapp_integration.py
import hashlib, hmac, json, os, sqlite3, time
from typing import Any, Dict, List, Optional
import requests
from fastapi import APIRouter, Header, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse

DB_PATH = os.getenv("ATHEER_DB_PATH", "atheer_xai.db")
GRAPH_API_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c

def init_tables() -> None:
    c = _conn()
    try:
        cur = c.cursor()
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_processed_messages (message_id TEXT PRIMARY KEY, wa_id TEXT NOT NULL, msg_type TEXT, created_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_account_links (wa_id TEXT PRIMARY KEY, atheer_user_id TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_conversations (id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, linked_user_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, created_at REAL NOT NULL)")
        cur.execute("CREATE TABLE IF NOT EXISTS whatsapp_message_logs (id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, direction TEXT NOT NULL, status TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)")
        c.commit()
    finally:
        c.close()

init_tables()

def is_dup(mid: str) -> bool:
    if not mid:
        return False
    c = _conn()
    try:
        return c.execute("SELECT 1 FROM whatsapp_processed_messages WHERE message_id = ?", (mid,)).fetchone() is not None
    finally:
        c.close()

def mark_seen(mid: str, wa_id: str, mtype: str) -> None:
    if not mid:
        return
    c = _conn()
    try:
        c.execute("INSERT OR IGNORE INTO whatsapp_processed_messages VALUES (?, ?, ?, ?)", (mid, wa_id, mtype, time.time()))
        c.commit()
    finally:
        c.close()

def log_evt(wa_id: str, direction: str, status: str, detail: str = "") -> None:
    c = _conn()
    try:
        c.execute("INSERT INTO whatsapp_message_logs (wa_id, direction, status, detail, created_at) VALUES (?, ?, ?, ?, ?)", (wa_id, direction, status, detail[:500], time.time()))
        c.commit()
    finally:
        c.close()

def linked_user(wa_id: str) -> Optional[str]:
    c = _conn()
    try:
        r = c.execute("SELECT atheer_user_id FROM whatsapp_account_links WHERE wa_id = ? AND verified = 1", (wa_id,)).fetchone()
        return r["atheer_user_id"] if r else None
    finally:
        c.close()

def handle_link(wa_id: str, text: str) -> Optional[str]:
    t = (text or "").strip()
    if t.lower().startswith("/link ") or t.startswith("ربط "):
        parts = t.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip():
            uid = parts[1].strip()
            c = _conn()
            try:
                c.execute("INSERT INTO whatsapp_account_links (wa_id, atheer_user_id, verified, updated_at) VALUES (?, ?, 1, ?) ON CONFLICT(wa_id) DO UPDATE SET atheer_user_id=excluded.atheer_user_id, verified=1, updated_at=excluded.updated_at", (wa_id, uid, time.time()))
                c.commit()
            finally:
                c.close()
            return f"تم ربط رقم واتساب بحساب ATHEER XAI ({uid}) بنجاح."
    if t.lower() in ("/unlink", "فك الربط"):
        c = _conn()
        try:
            c.execute("DELETE FROM whatsapp_account_links WHERE wa_id = ?", (wa_id,))
            c.commit()
        finally:
            c.close()
        return "تم فك الربط بنجاح."
    return None

def save_turn(wa_id: str, role: str, content: str) -> None:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        c.execute("INSERT INTO whatsapp_conversations (wa_id, linked_user_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)", (wa_id, uid, role, content, time.time()))
        c.commit()
    finally:
        c.close()

def get_hist(wa_id: str, limit: int = 6) -> List[Dict[str, str]]:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        if uid:
            rows = c.execute("SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? OR linked_user_id = ? ORDER BY id DESC LIMIT ?", (wa_id, uid, limit)).fetchall()
        else:
            rows = c.execute("SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? ORDER BY id DESC LIMIT ?", (wa_id, limit)).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
    finally:
        c.close()

def valid_sig(raw: bytes, sig: Optional[str]) -> bool:
    secret = os.getenv("WHATSAPP_APP_SECRET", "").strip()
    if not secret:
        return True
    if not sig or not sig.startswith("sha256="):
        return False
    exp = hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(exp, sig.split("=", 1)[1].strip())

def fetch_media(media_id: str, token: str) -> Optional[Dict[str, Any]]:
    h = {"Authorization": f"Bearer {token}"}
    m = requests.get(f"https://graph.facebook.com/{GRAPH_API_VERSION}/{media_id}", headers=h, timeout=30)
    if m.status_code != 200 or not m.json().get("url"):
        return None
    b = requests.get(m.json()["url"], headers=h, timeout=45)
    if b.status_code != 200:
        return None
    return {"bytes": b.content, "mime_type": m.json().get("mime_type") or b.headers.get("content-type") or "application/octet-stream"}

def ask_gemini(wa_id: str, text: str, media_bytes: Optional[bytes] = None, media_mime: Optional[str] = None) -> str:
    import app as main_app
    client = getattr(main_app, "client", None)
    hist = "\n".join([f"{x['role']}: {x['content']}" for x in get_hist(wa_id, 6)])
    prompt = f"أنت ATHEER XAI (أثير) المطوّر بواسطة المهندس داود حسن المشيخي. أجب بنفس لغة المستخدم (عربي/إنجليزي) مع عزل بيانات كل مستخدم.\nالسياق:\n{hist}\nالرسالة:\n{text or 'حلل المرفق وأجب.'}"
    if client is not None:
        for mdl in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
            try:
                parts: List[Any] = [prompt]
                if media_bytes and media_mime:
                    from google.genai import types as gtypes
                    parts.append(gtypes.Part.from_bytes(data=media_bytes, mime_type=media_mime))
                res = client.models.generate_content(model=mdl, contents=parts)
                txt = (getattr(res, "text", None) or "").strip()
                if txt:
                    return txt
            except Exception:
                continue
    return "تعذر الوصول إلى محرك Gemini حالياً. يرجى المحاولة لاحقاً."

def send_wa(to_wa_id: str, body: str) -> Dict[str, Any]:
    token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_id = os.getenv("WHATSAPP_PHONE_NUMBER_ID", "").strip()
    if not token or not phone_id:
        err = "WHATSAPP_ACCESS_TOKEN or WHATSAPP_PHONE_NUMBER_ID missing"
        log_evt(to_wa_id, "outbound", "failed", err)
        return {"ok": False, "error": err}
    try:
        r = requests.post(
            f"https://graph.facebook.com/{GRAPH_API_VERSION}/{phone_id}/messages",
            headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": to_wa_id, "type": "text", "text": {"preview_url": False, "body": body[:4000]}},
            timeout=30,
        )
        ok = 200 <= r.status_code < 300
        log_evt(to_wa_id, "outbound", "sent" if ok else "failed", r.text[:300])
        return {"ok": ok, "status_code": r.status_code, "response": r.text[:500]}
    except Exception as e:
        log_evt(to_wa_id, "outbound", "failed", str(e))
        return {"ok": False, "error": str(e)}

@router.get("/webhook")
async def verify_wh(
    hub_mode: Optional[str] = Query(default=None, alias="hub.mode"),
    hub_verify_token: Optional[str] = Query(default=None, alias="hub.verify_token"),
    hub_challenge: Optional[str] = Query(default=None, alias="hub.challenge"),
):
    if hub_mode == "subscribe" and os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip() and hub_verify_token == os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip():
        return PlainTextResponse(content=hub_challenge or "", status_code=200)
    return JSONResponse({"error": "Verification failed"}, status_code=403)

@router.post("/webhook")
async def recv_wh(request: Request, x_hub_signature_256: Optional[str] = Header(default=None, alias="X-Hub-Signature-256")):
    raw = await request.body()
    if not valid_sig(raw, x_hub_signature_256):
        return JSONResponse({"error": "Invalid signature"}, status_code=401)
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    token = os.getenv("WHATSAPP_ACCESS_TOKEN", "").strip()
    for entry in data.get("entry", []):
        for ch in entry.get("changes", []):
            for msg in (ch.get("value") or {}).get("messages", []):
                mid, wa_id, mtype = msg.get("id", ""), msg.get("from", ""), msg.get("type", "unknown")
                if not wa_id or is_dup(mid):
                    continue
                mark_seen(mid, wa_id, mtype)
                log_evt(wa_id, "inbound", "received", f"{mtype}:{mid}")
                mbytes, mmime = None, None
                if mtype == "text":
                    utext = (msg.get("text") or {}).get("body", "").strip()
                elif mtype == "image":
                    io = msg.get("image") or {}
                    utext = (io.get("caption") or "حلل هذه الصورة بدقة.").strip()
                    if io.get("id") and token:
                        md = fetch_media(io["id"], token)
                        if md:
                            mbytes, mmime = md["bytes"], md["mime_type"]
                elif mtype == "audio":
                    ao = msg.get("audio") or {}
                    utext = "فرّغ هذه الرسالة الصوتية وأجب عليها بوضوح."
                    if ao.get("id") and token:
                        md = fetch_media(ao["id"], token)
                        if md:
                            mbytes, mmime = md["bytes"], md["mime_type"]
                else:
                    utext = f"رسالة من نوع {mtype}؛ النصوص والصور والصوتيات مدعومة."
                lr = handle_link(wa_id, utext)
                if lr:
                    reply = lr
                else:
                    save_turn(wa_id, "user", utext)
                    reply = ask_gemini(wa_id, utext, mbytes, mmime)
                    save_turn(wa_id, "assistant", reply)
                send_wa(wa_id, reply)
    return JSONResponse({"status": "ok"}, status_code=200)

@router.post("/send")
async def send_wh_api(request: Request):
    try:
        d = await request.json()
    except Exception:
        return JSONResponse({"error": "Invalid JSON"}, status_code=400)
    to_id = str(d.get("to") or "").strip()
    msg = str(d.get("message") or "").strip()
    if not to_id or not msg:
        return JSONResponse({"error": "to and message required"}, status_code=400)
    res = send_wa(to_id, msg)
    return JSONResponse(res, status_code=200 if res.get("ok") else 502)
