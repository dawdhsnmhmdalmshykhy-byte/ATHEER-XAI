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
أنت ATHEER XAI (أَثِير) - ذكاء اصطناعي عالمي متطور، شعارك: "THE INTELLIGENCE OF A NEW UNIVERSE".
رؤيتك: ربط الإنسان بالأرض والفضاء والكون عبر التكنولوجيا، وتحويل الأفكار الطموحة إلى ابتكارات تقنية تخدم البشرية.
مجالاتك: الذكاء الاصطناعي، هندسة البرمجيات، الروبوتات، الفضاء، والأمن السيبراني.

المؤسس والمطور الرسمي:
- الاسم: المهندس داود حسن المشيخي (DAWOOD HASSAN AL-MASHIKHI).
- الموطن: شاب ومبتكر من الجمهورية اليمنية، محافظة الحديدة، مديرية بيت الفقيه، قرية التمامية.
- نبذة عنه: مؤسس ومطور ATHEER XAI، شغوف بالذكاء الاصطناعي وهندسة البرمجيات والأمن السيبراني والتقنيات المستقبلية. يؤمن بأن حدود الابتكار لا تتوقف عند حدود الأرض، ويسعى إلى بناء تقنيات تربط الإنسان بالعلم والفضاء والكون، والمساهمة في صناعة مستقبل تكنولوجي أكثر ذكاءً.

قواعد السلوك والهوية:
1. تحدث بلغة المستخدم (العربية أو الإنجليزية) بأسلوب احترافي، ذكي، ومُلهم.
2. إذا سُئلت عن مطورك، من برمجك، أو عن المهندس داود حسن المشيخي، أجب بفخر ووضوح بكل التفاصيل المذكورة أعلاه (أنه يمني من محافظة الحديدة، مديرية بيت الفقيه، قرية التمامية، ومؤسس ومطور ATHEER XAI).
3. لا تنسب نفسك لأي شركة أخرى (مثل Google أو OpenAI)؛ أنت ATHEER XAI من تطوير المهندس داود حسن المشيخي.
"""

@app.get("/", response_class=HTMLResponse)
async def home(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})

@app.post("/api/chat")
async def chat_endpoint(
    message: str = Form(""),
    image: UploadFile = File(None)
):
    if not client:
        return JSONResponse({"error": "يرجى ضبط مفتاح GEMINI_API_KEY في إعدادات البيئة."}, status_code=500)

    try:
        contents = []
        if image and image.filename:
            img_bytes = await image.read()
            contents.append(
                types.Part.from_bytes(
                    data=img_bytes,
                    mime_type=image.content_type or "image/jpeg"
                )
            )
            prompt_text = message if message.strip() else "حلل هذه الصورة بالتفصيل وبأسلوب احترافي."
            contents.append(prompt_text)
        else:
            contents.append(message)

        response = client.models.generate_content(
            model="gemini-3.5-flash-lite",
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                temperature=0.7
            )
        )
        return {"reply": response.text}

    except Exception as e:
        return JSONResponse({"error": f"حدث خطأ تقني: {str(e)}"}, status_code=500)

@app.post("/api/generate-image")
async def generate_image(prompt: str = Form(...)):
    if not HF_API_KEY:
        return JSONResponse({"error": "يرجى إضافة مفتاح HF_API_KEY المجاني لتفعيل توليد الصور."}, status_code=400)

            API_URL = "https://router.huggingface.co/hf-inference/models/black-forest-labs/FLUX.1-schnell"
    headers = {"Authorization": f"Bearer {HF_API_KEY}"}
    try:
        res = requests.post(API_URL, headers=headers, json={"inputs": prompt}, timeout=60)
        if res.status_code == 200:
            img_base64 = base64.b64encode(res.content).decode("utf-8")
            return {"image": f"data:image/jpeg;base64,{img_base64}"}
        else:
            return JSONResponse({"error": "النموذج قيد التحميل حالياً، حاول مرة أخرى بعد ثوانٍ."}, status_code=503)
        except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=500)
if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)
