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
                system_instruction=SYSTEM_PROMPT,
                temperature=0.7,
            ),
        )
        return {"reply": response.text}
    except Exception as e:
        return JSONResponse({"error": f"خطأ تقني: {str(e)}"}, status_code=500)


@app.post("/api/generate-image")
async def generate_image(prompt: str = Form(...)):
    if not HF_API_KEY:
        return JSONResponse(
            {"error": "يرجى إضافة مفتاح HF_API_KEY لتفعيل توليد الصور."},
            status_code=400,
        )

    API_URL = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"
    headers = {"Authorization": f"Bearer {HF_API_KEY}"}

    try:
        res = requests.post(
            API_URL,
            headers=headers,
            json={"inputs": prompt},
            timeout=60,
        )
        if res.status_code == 200:
            img_base64 = base64.b64encode(res.content).decode("utf-8")
            return {"image": f"data:image/jpeg;base64,{img_base64}"}
        else:
            return JSONResponse(
                {"error": "النموذج قيد التحميل حالياً أو تعذر التوليد، حاول مرة أخرى بعد ثوانٍ."},
                status_code=res.status_code,
            )
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)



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

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
