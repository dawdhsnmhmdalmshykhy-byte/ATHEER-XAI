import uuid
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from v2_memory_projects import get_project, list_user_memories


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def build_intent_preview(
    user_id: str,
    goal_text: str,
    project_id: Optional[str] = None,
    files: Optional[List[str]] = None,
    requires_approval: bool = True,
) -> Dict[str, Any]:
    clean_goal = (goal_text or "").strip()
    proj = get_project(user_id, project_id) if project_id else None
    mems = list_user_memories(user_id)[:3]

    used_sources = ["User_Memory (ذاكرة المستخدم)"]
    if proj:
        used_sources.append(f"Project: {proj['name']}")
    if files:
        used_sources.extend([f"File: {fn}" for fn in files])

    steps = [
        {"index": 1, "title": "تحليل الطلب واسترجاع السياق المعزول", "status": "pending", "reversible": True},
        {"index": 2, "title": "تنفيذ المعالجة أو الوكيل المتخصص", "status": "pending", "reversible": True},
        {"index": 3, "title": "التحقق من النتيجة وتحديث سجل المشروع والذاكرة", "status": "pending", "reversible": True},
    ]

    return {
        "plan_id": f"plan_{uuid.uuid4().hex[:10]}",
        "understood_intent": clean_goal,
        "steps": steps,
        "data_and_files": used_sources,
        "requires_approval": requires_approval,
        "explainability": {
            "sources_used": used_sources,
            "selection_reason": "تم اختيار ذاكرة المستخدم وسياق المشروع النشط فقط لضمان العزل ومنع خلط البيانات.",
            "verified_facts": [
                f"عدد عناصر الذاكرة المسترجعة: {len(mems)}",
                f"المشروع النشط: {proj['name']}" if proj else "الوضع العام بدون مشروع نشط",
            ],
            "uncertainties": [
                "النتائج تعتمد على صحة المدخلات والملفات المرفقة وتخضع للمراجعة النهائية قبل الاعتماد الخارجي."
            ],
        },
        "created_at": _now_iso(),
    }
