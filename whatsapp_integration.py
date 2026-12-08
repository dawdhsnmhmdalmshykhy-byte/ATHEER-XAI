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
GRAPH_VERSION = os.getenv("WHATSAPP_GRAPH_VERSION", "v21.0")
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, check_same_thread=False)
    c.row_factory = sqlite3.Row
    return c


def init_tables() -> None:
    c = _conn()
    try:
        cur = c.cursor()
        cur.execute(
            "CREATE TABLE IF NOT EXISTS whatsapp_processed_messages "
            "(message_id TEXT PRIMARY KEY, wa_id TEXT NOT NULL, msg_type TEXT, created_at REAL NOT NULL)"
        )
        cur.execute(
            "CREATE TABLE IF NOT EXISTS whatsapp_account_links "
            "(wa_id TEXT PRIMARY KEY, atheer_user_id TEXT NOT NULL, verified INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL)"
        )
        cur.execute(
            "CREATE TABLE IF NOT EXISTS whatsapp_conversations "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, linked_user_id TEXT, role TEXT NOT NULL, content TEXT NOT NULL, created_at REAL NOT NULL)"
        )
        cur.execute(
            "CREATE TABLE IF NOT EXISTS whatsapp_message_logs "
            "(id INTEGER PRIMARY KEY AUTOINCREMENT, wa_id TEXT NOT NULL, direction TEXT NOT NULL, status TEXT NOT NULL, detail TEXT, created_at REAL NOT NULL)"
        )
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
        c.execute(
            "INSERT OR IGNORE INTO whatsapp_processed_messages (message_id, wa_id, msg_type, created_at) VALUES (?, ?, ?, ?)",
            (mid, wa_id, mtype, time.time()),
        )
        c.commit()
    finally:
        c.close()


def log_evt(wa_id: str, direction: str, status: str, detail: str = "") -> None:
    c = _conn()
    try:
        c.execute(
            "INSERT INTO whatsapp_message_logs (wa_id, direction, status, detail, created_at) VALUES (?, ?, ?, ?, ?)",
            (wa_id, direction, status, detail[:500], time.time()),
        )
        c.commit()
    finally:
        c.close()


def linked_user(wa_id: str) -> Optional[str]:
    c = _conn()
    try:
        r = c.execute(
            "SELECT atheer_user_id FROM whatsapp_account_links WHERE wa_id = ? AND verified = 1",
            (wa_id,),
        ).fetchone()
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
                c.execute(
                    "INSERT INTO whatsapp_account_links (wa_id, atheer_user_id, verified, updated_at) VALUES (?, ?, 1, ?) "
                    "ON CONFLICT(wa_id) DO UPDATE SET atheer_user_id=excluded.atheer_user_id, verified=1, updated_at=excluded.updated_at",
                    (wa_id, uid, time.time()),
                )
                c.commit()
            finally:
                c.close()
            return "تم ربط رقم واتساب بحساب ATHEER XAI بنجاح: " + uid
    if t.lower() in ("/unlink", "فك الربط"):
        c = _conn()
        try:
            c.execute("DELETE FROM whatsapp_account_links WHERE wa_id = ?", (wa_id,))
            c.commit()
        finally:
            c.close()
        return "تم فك ربط الحساب بنجاح."
    return None


def save_turn(wa_id: str, role: str, content: str) -> None:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        c.execute(
            "INSERT INTO whatsapp_conversations (wa_id, linked_user_id, role, content, created_at) VALUES (?, ?, ?, ?, ?)",
            (wa_id, uid, role, content, time.time()),
        )
        c.commit()
    finally:
        c.close()


def get_hist(wa_id: str, limit: int = 6) -> List[Dict[str, str]]:
    uid = linked_user(wa_id)
    c = _conn()
    try:
        if uid:
            rows = c.execute(
                "SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? OR linked_user_id = ? ORDER BY id DESC LIMIT ?",
                (wa_id, uid, limit),
            ).fetchall()
        else:
            rows = c.execute(
                "SELECT role, content FROM whatsapp_conversations WHERE wa_id = ? ORDER BY id DESC LIMIT ?",
                (wa_id, limit),
            ).fetchall()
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
    h = {"Authorization": "Bearer " + token}
    m = requests.get(f"https://graph.facebook.com/{GRAPH_VERSION}/{media_id}", headers=h, timeout=30)
    if m.status_code != 200 or not m.json().get("url"):
        return None
    b = requests.get(m.json()["url"], headers=h, timeout=45)
    if b.status_code != 200:
        return None
    return {"bytes": b.content, "mime_type": m.json().get("mime_type") or b.headers.get("content-type") or "application/octet-stream"}


def ask_gemini(wa_id: str, text: str, media_bytes: Optional[bytes] = None, media_mime: Optional[str] = None) -> str:
    import app as main_app
    client = getattr(main_app, "client", None)
    hist_lines = [f"{x['role']}: {x['content']}" for x in get_hist(wa_id, 6)]
    prompt_parts = [
        "أنت ATHEER XAI المطوّر بواسطة المهندس داود حسن المشيخي.",
        "أجب بنفس لغة المستخدم (العربية أو الإنجليزية) مع عزل بيانات كل مستخدم.",
        "السياق:",
        "\n".join(hist_lines),
        "الرسالة:",
        text or "حلل المرفق وأجب.",
    ]
    prompt = "\n".join(prompt_parts)
    if client is not None:
        for mdl in ("gemini-2.5-flash", "gemini-2.5-flash-lite"):
            try:
                contents: List[Any] = [prompt]
                if media_bytes and media_mime:
                    from google.genai import types as gtypes
                    contents.append(gtypes.Part.from_bytes(data=media_bytes, mime_type=media_mime))
                res = client.models.generate_content(model=mdl, contents=contents)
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
            f"https://graph.facebook.com/{GRAPH_VERSION}/{phone_id}/messages",
            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
            json={
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to_wa_id,
                "type": "text",
                "text": {"preview_url": False, "body": body[:4000]},
            },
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
    expected = os.getenv("WHATSAPP_VERIFY_TOKEN", "").strip()
    if hub_mode == "subscribe" and expected and hub_verify_token == expected:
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
                mid = msg.get("id", "")
                wa_id = msg.get("from", "")
                mtype = msg.get("type", "unknown")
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
