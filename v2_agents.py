import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any
from v2_memory_projects import get_connection, ensure_user, build_scoped_context

SUPPORTED_AGENTS = ("review", "coding", "business", "research", "study")

AGENT_INSTRUCTIONS: Dict[str, str] = {
    "review": (
        "أنت REVIEW AGENT (راجع قبل ما ترسل) في منصة ATHEER XAI.\n"
        "راجع النص أو الكود أو الرسالة أو المنشور أو المستند بدقة عبر أربعة أقسام واضحة:\n"
        "1. Error Auditor (اكتشاف الأخطاء اللغوية أو المنطقية أو البرمجية).\n"
        "2. Risk Analyst (تحليل المخاطر والمشكلات المحتملة أو الثغرات).\n"
        "3. Style Optimizer (تحسين الأسلوب والوضوح والاحترافية).\n"
        "4. النسخة النهائية القابلة للنسخ (قدم نسخة نهائية واحدة منقحة وجاهزة للنسخ المباشر)."
    ),
    "coding": (
        "أنت CODING AGENT المتخصص في منصة ATHEER XAI.\n"
        "قدّم أكواداً نظيفة وعملية، واكتشف الأخطاء بدقة، واشرح البرمجة بوضوح، وحسّن الأداء، واقترح أفضل الحلول التقنية منخفضة التكلفة."
    ),
    "business": (
        "أنت BUSINESS AGENT المتخصص في منصة ATHEER XAI.\n"
        "حلّل المشاريع والأفكار التجارية بواقعية، وضع خطط عمل وأفكار تسويق عملية، وحلل التكاليف والمخاطر بدقة دون مبالغة."
    ),
    "research": (
        "أنت RESEARCH AGENT المتخصص في منصة ATHEER XAI.\n"
        "نظّم المعلومات وحلّلها وقارن بين الخيارات أو المصادر بوضوح، واكتب تقارير موجزة ودقيقة، ووضّح صراحةً أي نقطة غير مؤكدة أو تحتاج تحققاً."
    ),
    "study": (
        "أنت STUDY AGENT المتخصص في منصة ATHEER XAI.\n"
        "اشرح من الصفر بأسلوب متدرج، وابنِ خططاً دراسية ودروساً واضحة واختبارات تفاعلية وتابع تقدم المتعلم خطوة بخطوة."
    ),
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_agent(
    user_id: str,
    agent_name: str,
    prompt: str,
    project_id: Optional[str] = None,
    genai_client: Any = None,
    model_name: str = "gemini-2.5-flash",
) -> Dict[str, Any]:
    key = (agent_name or "").strip().lower()
    if key not in SUPPORTED_AGENTS:
        raise ValueError(f"Unsupported agent: {agent_name}")

    ensure_user(user_id)
    scoped_ctx = build_scoped_context(user_id, project_id)
    system_prompt = f"{AGENT_INSTRUCTIONS[key]}\n\n{scoped_ctx}"
    clean_prompt = (prompt or "").strip()

    output_text = ""
    used_live_model = False

    if genai_client is not None and clean_prompt:
        try:
            resp = genai_client.models.generate_content(
                model=model_name,
                contents=f"{system_prompt}\n\nالمطلوب:\n{clean_prompt}",
            )
            text_val = getattr(resp, "text", None)
            if text_val and text_val.strip():
                output_text = text_val.strip()
                used_live_model = True
        except Exception as exc:
            output_text = (
                f"[{key.upper()} AGENT - وضع المعاينة المحلية]\n"
                f"تعذر الاتصال بالنموذج الحي حاليًا ({type(exc).__name__}).\n"
                f"ملخص المدخل: {clean_prompt[:240]}"
            )
    else:
        output_text = (
            f"[{key.upper()} AGENT - وضع المعاينة المحلية]\n"
            f"تم استلام الطلب بنجاح ضمن السياق المعزول.\n"
            f"ملخص المدخل: {clean_prompt[:240]}"
        )

    exec_id = f"exec_{uuid.uuid4().hex[:10]}"
    now = _now_iso()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO Agent_Executions (id, user_id, project_id, agent_name, input_summary, output_summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (exec_id, user_id, project_id, key, clean_prompt[:300], output_text[:600], now),
        )
        conn.commit()

    return {
        "execution_id": exec_id,
        "agent": key,
        "project_id": project_id,
        "live_model": used_live_model,
        "output": output_text,
    }
