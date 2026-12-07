import json
from datetime import datetime
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

_POP_FILE = Path(__file__).resolve().parent / "population_data.json"
_AR_DAYS = ["الإثنين", "الثلاثاء", "الأربعاء", "الخميس", "الجمعة", "السبت", "الأحد"]


def get_current_datetime_info(tz_name: str = "Asia/Aden") -> str:
    try:
        tz = ZoneInfo(tz_name)
    except Exception:
        tz = ZoneInfo("UTC")
        tz_name = "UTC"
    now = datetime.now(tz)
    day_ar = _AR_DAYS[now.weekday()]
    return f"{day_ar}، {now.strftime('%Y-%m-%d')} — الساعة {now.strftime('%H:%M:%S')} ({tz_name})"


def lookup_country_population(query_text: str) -> Optional[str]:
    if not query_text or not _POP_FILE.exists():
        return None
    try:
        data = json.loads(_POP_FILE.read_text(encoding="utf-8"))
    except Exception:
        return None
    countries = data.get("countries") or {}
    for country_name, info in countries.items():
        if country_name in query_text:
            pop = info.get("population", "غير متوفر")
            yr = info.get("year", "غير محدد")
            src = info.get("source", "مصدر إحصائي")
            return (
                f"بيانات مرجعية لـ ({country_name}): العدد التقديري {pop} نسمة "
                f"(سنة التقدير: {yr} — المصدر: {src}). ملاحظة: الأرقام السكانية تقديرية وتتغير باستمرار."
            )
    return None


def build_live_context_prompt(user_message: str, tz_name: str = "Asia/Aden") -> str:
    dt_str = get_current_datetime_info(tz_name)
    lines = [
        f"[الوقت والتاريخ الفعلي الآن]: {dt_str}",
        "تعليمات الدقة الإلزامية:",
        "- عند السؤال عن الوقت أو التاريخ أو اليوم، اذكر اليوم والتاريخ والوقت كما وردت أعلاه بدقة وبأسلوب طبيعي دون قول عبارة 'بحسب توقيت الخادم'.",
        "- عند السؤال عن تعداد سكان دولة، اذكر أحدث رقم تقديري أو إحصائي معروف مع توضيح سنة التقدير والمصدر (مثل تقديرات الأمم المتحدة أو البيانات الرسمية)، ووضّح أن الأرقام تقديرية وتتغير باستمرار ولا تدّعِ عدّاً لحظياً مطلقاً.",
    ]
    pop_hit = lookup_country_population(user_message or "")
    if pop_hit:
        lines.append(f"[مرجع سكاني مطابق للسؤال]: {pop_hit}")
    return "\n".join(lines)
