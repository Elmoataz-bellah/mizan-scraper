# -*- coding: utf-8 -*-
"""
news_scraper.py — أخبار نبض الأسعار
===================================
الهدف: أخبار تخص المستثمر أو المدخر المصري، مش أخبار اقتصاد عام.

كل خبر لازم يعدّي اختبارين:
  1) مربوط بحاجة محددة: شركة مقيدة في البورصة، أو أداة محددة (الدهب، الدولار،
     مؤشر البورصة)، أو قرار سياسة محدد (البنك المركزي، الفائدة، التضخم، الوقود).
  2) فيه حدث فعلي حصل: أرباح، زيادة رأس مال، كوبون، اكتتاب، استحواذ، شطب،
     قرار فائدة، حركة سعر معلنة... مش توقعات ولا آراء ولا جداول أسعار.

المصادر:
  - إفصاحات الشركات من صفحة أخبار الشركات على egksco-online.com (نفس الموقع
    اللي scraper.py بياخد منه أسعار الأسهم).
  - كوبونات الأرباح والأسهم المجانية من أجندة نفس الموقع.
  - بيانات البنك المركزي المصري (قرارات الفائدة، التضخم، الاحتياطي، التحويلات).
  - جوجل نيوز (RSS) لاستعلامات الدهب والدولار والبورصة والطاقة، بعد الفلترة.

التصنيف (عمود category في شيت News) — تابين بس:
  "البورصة"  — الأسهم: إفصاحات الشركات، الكوبونات، الأسهم المجانية، حركة المؤشر
  "الأسواق"  — الذهب، الدولار، والطاقة (بنزين، سولار، بوتاجاز، كهرباء، غاز طبيعي)
الموضوع بيتكتب كمان في أول العنوان (أسهم/دولار/ذهب/طاقة) عشان يبان جوه التاب.

الأمان: إعادة المحاولة 3 مرات. لو أي مصدر أساسي (إفصاحات، كوبونات، أسهم
مجانية) فشل، السكريبت بيوقف بـ exit 1 من غير ما يبعت حاجة — فالشيت بيفضل
زي ما هو. تاب خرج فاضي بعد الفلترة مبيوقفش الباقي (يوم هادي في الدهب مش سبب
لما الشيت يفضل قديم)، بس بيتطبع تحذير بيه. البنك المركزي مصدر إضافي: لو موقعه
رفض الطلب بنكمل من غيره.
"""

import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# إعدادات
# ---------------------------------------------------------------------------

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

EGX = "https://egksco-online.com/etrade/"
NEWS_SCRIPT_URL = os.getenv("NEWS_SCRIPT_URL")

CAIRO = timezone(timedelta(hours=2))

TAG_STOCKS = "الأسهم"
TAG_DOLLAR = "الدولار"
TAG_GOLD = "الذهب"
TAG_ENERGY = "الطاقة"

# التطبيق بقى تابين: البورصة (أسهم) والأسواق (ذهب/دولار/طاقة).
# عمود category في الشيت بياخد اسم التاب على طول، والموضوع بيتكتب كمان في أول
# العنوان عشان يبان جوه التاب.
TAB_STOCKS = "البورصة"
TAB_MARKETS = "الأسواق"
TAB_FOR_TAG = {
    TAG_STOCKS: TAB_STOCKS,
    TAG_DOLLAR: TAB_MARKETS,
    TAG_GOLD: TAB_MARKETS,
    TAG_ENERGY: TAB_MARKETS,
}
TAG_PREFIX = {TAG_STOCKS: "أسهم", TAG_DOLLAR: "دولار",
              TAG_GOLD: "ذهب", TAG_ENERGY: "طاقة"}

MAX_PER_TAG = 15
MAX_TOTAL = 40
COMPANY_NEWS_DAYS = 3        # نافذة أخبار الشركات
AGENDA_DAYS_BACK = 10        # أجندة الكوبونات/الأسهم المجانية: لفوق كام يوم
AGENDA_DAYS_AHEAD = 21       # وقدام كام يوم
RSS_MAX_AGE_HOURS = 72       # جوجل نيوز: آخر 3 أيام

# استعلامات جوجل نيوز لكل تاب (الفلترة بعد كده هي اللي بتحكم)
RSS_QUERIES = {
    TAG_GOLD: [
        "الذهب عيار 21",
        "الطلب على الذهب في مصر",
        "أونصة الذهب سعر الفيدرالي",
        "الذهب المشغولات والسبائك مصر",
        "الذهب الأونصة العالمية",
        "استيراد الذهب مصر",
    ],
    TAG_DOLLAR: [
        "الدولار مقابل الجنيه المصري",
        "البنك المركزي المصري أسعار الفائدة",
        "التضخم في مصر",
        "الجنيه المصري سعر الصرف",
    ],
    TAG_STOCKS: [
        "البورصة المصرية مؤشر",
        "EGX30",
        "نتائج أعمال شركات البورصة المصرية",
    ],
    TAG_ENERGY: [
        "أسعار البنزين في مصر قرار",
        "تحريك أسعار الوقود مصر",
        "لجنة تسعير المنتجات البترولية",
        "سعر السولار والمازوت مصر",
        "أسطوانة البوتاجاز سعر جديد",
        "أسعار الكهرباء شرائح قرار",
        "أسعار الغاز الطبيعي في مصر",
    ],
}

# ---------------------------------------------------------------------------
# أدوات عامة
# ---------------------------------------------------------------------------


def fetch(session, url, *, method="get", data=None, attempts=3, timeout=45):
    """طلب مع إعادة محاولة. بيرجع response أو None."""
    last = ""
    for attempt in range(1, attempts + 1):
        try:
            if method == "post":
                res = session.post(url, data=data, timeout=timeout)
            else:
                res = session.get(url, timeout=timeout)
            if res.status_code == 200 and len(res.content) > 2000:
                return res
            last = "HTTP %s / %s bytes" % (res.status_code, len(res.content))
        except Exception as exc:  # noqa: BLE001
            last = "%s: %s" % (type(exc).__name__, exc)
        print("   ⚠️ محاولة %d/%d فشلت (%s)" % (attempt, attempts, last))
        if attempt < attempts:
            time.sleep(2 * attempt)
    print("   ❌ فشل نهائي: %s" % last)
    return None


def hidden_fields(soup):
    out = {}
    for inp in soup.find_all("input", {"type": "hidden"}):
        name = inp.get("name")
        if name:
            out[name] = inp.get("value", "")
    return out


def clean_title(text):
    """سطر واحد نضيف: من غير تاجات ولا مسافات زيادة ولا صفر عرض."""
    if not text:
        return ""
    if "<" in text:
        text = BeautifulSoup(text, "html.parser").get_text(" ", strip=True)
    text = text.replace("\u200b", "").replace("\u200e", "").replace("\u200f", "")
    text = re.sub(r"\s+", " ", text).strip()
    # "الأقباط متحدون |استقرار ..." -> "استقرار ..."
    m = re.match(r"^(.{2,25})\s*\|\s*(.+)$", text)
    if m and " " in m.group(1) and len(m.group(2)) > 25:
        text = m.group(2).strip()
    text = text.strip("\"”’' ")
    return text


AR_DIACRITICS = re.compile(r"[\u064B-\u0652\u0640]")


def norm(text):
    """تطبيع للمقارنة: من غير تشكيل، الألف والياء والهاء متوحدين."""
    text = AR_DIACRITICS.sub("", text or "")
    text = text.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
    text = text.replace("ى", "ي").replace("ة", "ه")
    text = re.sub(r"[^\w\u0600-\u06FF]+", " ", text)
    return re.sub(r"\s+", " ", text).strip().lower()


def shorten(title, limit=115):
    """
    عنوان في سطر: لو العنوان طويل بناخد أول جملة كاملة، وبعدين بنقص بالكلمة.
    """
    title = title.strip()
    if len(title) <= limit:
        return title
    head = title[:limit]
    # نقص عند آخر فاصل منطقي جوه الحد، مش عند أول واحد
    best = -1
    for sep in ("..", "،", " — ", " | "):
        idx = head.rfind(sep)
        if idx > best:
            best = idx
    if best >= 40:
        return head[:best].strip(" .،-")
    return head.rsplit(" ", 1)[0].strip(" .،-") + "…"


def iso(dt):
    return dt.astimezone(CAIRO).replace(microsecond=0).isoformat()


# ---------------------------------------------------------------------------
# اختبار الصلة: هل الخبر ده بيفرق مع مستثمر أو مدخر؟
# ---------------------------------------------------------------------------

# خبر بسعر/جدول أسعار، مش حدث
PRICE_TABLE_PATTERNS = [
    r"^اسعار", r"^سعر .* اليوم", r"ختام التعاملات", r"بالمصنعيه",
    r"تعاملات اليوم", r"ملخص تعاملات", r"اسعار اليوم", r"^(?:اسعار|سعر)\b.*\b(?:اليوم|غدا|الان)\b",
]
WEEKDAYS = ["السبت", "الاحد", "الاثنين", "الثلاثاء", "الاربعاء", "الخميس", "الجمعه"]
MONTHS = ["يناير", "فبراير", "مارس", "ابريل", "مايو", "يونيو", "يوليو",
          "اغسطس", "سبتمبر", "اكتوبر", "نوفمبر", "ديسمبر"]

# رأي أو توقع أو تحليل، مش حدث
OPINION_PATTERNS = [
    "يتوقع", "توقع", "توقعات", "متوقع", "خبراء", "محلل", "محللون", "تحليل",
    "راي", "اراء", "دراسه", "مستقبل", "لماذا", "نصائح", "توصيات", "ربما",
    "قد يشهد", "من المتوقع", "هل ", "افضل استثمار", "مقارنه بين",
    "تباين حول", "ايهما افضل", "يمهد", "ماذا حدث", "في راي", "يري ان",
    "مرشح", "مؤشرات ايجابيه", "يتوقع ان",
]

# حدث فعلي
ACTION_TOKENS = [
    "ارباح", "نتائج", "ايرادات", "صافي", "زياده راس المال", "زياده راسمال",
    "تخفيض راس المال", "كوبون", "توزيعات", "توزيع", "اكتتاب", "حق اكتتاب",
    "اسهم مجانيه", "عموميه", "جمعيه", "استحواذ", "عرض شراء", "شطب", "ايقاف",
    "تعليق", "قرار", "تثبيت", "رفع", "خفض", "تعويم", "ارتفاع", "هبوط",
    "تراجع", "صعود", "قفزه", "انخفاض", "يسجل", "سجل", "بلغ", "حصيله",
    "احتياطي", "طرح", "تخارج", "افصاح", "موافقه", "غرامه", "الغاء", "بدء",
    "يفتح", "تفتح", "سداد", "مديونيه", "تمويل", "اتفاقيه", "ترخيص", "منحه",
    "تجزئه", "بيع", "شراء", "يعود", "تعود", "يستقر", "استقر", "يتخطي",
    "بيان", "يصل", "وصل", "ينشر", "يعلن", "تعلن",
    "يهبط", "تهبط", "يفقد", "تفقد", "يخسر", "تخسر", "يرتفع", "ترتفع",
    "ينخفض", "تنخفض", "يتراجع", "تتراجع", "يصعد", "تصعد", "يقفز", "تقفز",
    "يتجاوز", "تتجاوز", "يستعيد", "تستعيد", "يتعافي", "تتعافي", "تصل",
    "بلغت", "وصلت", "تشدد", "تشديد", "يقترب", "تقترب", "يعاود", "تسجل",
]

# حركة سعر لوحدها مش خبر (التطبيق بيعرض السعر أصلاً) — لازم سبب أو قرار
MOVE_WORDS = ["ارتفاع", "هبوط", "تراجع", "صعود", "قفزه", "انخفاض", "خسائر",
              "مكاسب", "يسجل", "سجل", "يخسر", "يفقد", "يتخطي", "يستقر",
              "استقر", "تعافي", "ينخفض", "يرتفع", "يهبط", "يقفز", "يتجاوز"]

DECISION_WORDS = ["قرار", "قرارات", "اعلن", "اعلنت", "تثبيت", "تعويم", "طرح",
                  "اكتتاب", "الفائده", "التضخم", "الجمارك", "الرسوم", "دعم",
                  "تسعير", "لجنه", "المركزي", "الفيدرالي", "حصيله", "احتياطي",
                  "بيانات", "نتائج", "موازنه", "ضريبه", "سياسه", "سندات",
                  "شهاده", "بسبب", "وسط", "عقب", "اثر", "بدعم",
                  "بضغط", "مخاوف", "ترقب", "الطلب", "العرض", "الواردات",
                  "الصادرات", "الحيازه", "التسعير", "الدعم", "الشراء"]

GOLD_WORDS = ["الذهب", "للذهب", "بالذهب", "والذهب", "عيار 21", "عيار 24",
              "عيار 18", "عيار 14", "الجنيه الذهب", "اونصه", "الفضه",
              "الجرام الذهب", "سبائك", "المشغولات", "الصاغه"]
DOLLAR_WORDS = ["الدولار", "الجنيه مقابل", "سعر الصرف", "اليورو", "الجنيه المصري",
                "البنك المركزي", "السياسه النقديه", "الفائده", "التضخم",
                "الدولار الجمركي", "الجمارك", "تحويلات المصريين"]
STOCKS_WORDS = ["البورصه", "egx", "المؤشر", "راس المال", "الاسهم", "السهم",
                "الطرح العام", "المقيده"]

# الطاقة: قرارات تسعير الوقود والكهرباء والغاز في مصر بس — مش مشروعات ولا آراء.
ENERGY_WORDS = ["البنزين", "للبنزين", "بالبنزين", "السولار", "المازوت", "الديزل",
                "الوقود", "للوقود", "المحروقات", "البوتاجاز", "اسطوانه", "اسطوانات",
                "الكهرباء", "للكهرباء", "الغاز الطبيعي", "المنتجات البتروليه",
                "تعريفه الكهرباء", "شرائح الكهرباء"]

# كلمات بتخلي حركة السعر في الطاقة قرار مش مجرد رقم بيتحرك
ENERGY_DECISION_WORDS = ["المنتجات البتروليه", "تحريك", "تعريفه", "التموين",
                         "وزاره البترول", "وزاره الكهرباء", "جهاز تنظيم",
                         "الشرائح", "شريحه", "البرلمان", "مجلس الوزراء",
                         "رسميا", "بدء التطبيق", "تطبيق الاسعار", "الاسطوانات",
                         "شرائح", "رفع اسعار", "خفض اسعار", "زياده اسعار",
                         "تخفيض اسعار", "اسعار جديده", "سعر جديد"]

# علامات إن العنوان بيعلن تغيير أو قرار سعر — يعني خبر مش جدول أسعار يومي
ENERGY_CHANGE_MARKERS = ["الجديده", "بدءا من", "اعتبارا من", "اول ",
                         "قرار بتحريك", "قرار بزياده", "قرار برفع", "قرار بتخفيض",
                         "تعلن", "اعلنت", "قررت", "تقرر", "تحريك اسعار",
                         "زياده اسعار", "رفع اسعار", "خفض اسعار", "تثبيت اسعار"]

# كلمات مش مميزة لوحدها في أسماء الشركات (مش بنستخدمها للتعرف على شركة)
PLACE_WORDS = {
    "السعوديه", "الامارات", "الكويت", "قطر", "البحرين", "عمان", "الاردن",
    "العراق", "السودان", "ليبيا", "المغرب", "تونس", "الجزائر", "تركيا",
    "الصين", "الهند", "اليابان", "امريكا", "الولايات", "بريطانيا", "اوروبا",
    "اسيا", "افريقيا", "الاسلاميه", "العربيه", "الخليج", "الشرق", "الغرب",
    "الشماليه", "الجنوبيه", "الشرقيه", "الغربيه", "المصريه", "القوميه",
}

COMPANY_STOPWORDS = {
    "المصريه", "العربيه", "الشركه", "القابضه", "للتنميه", "للاستثمارات",
    "للصناعات", "الدوليه", "العالميه", "المتحده", "المصري", "العربي", "بنك",
    "البنك", "مجموعه", "المجموعه", "للخدمات", "للاسكان", "للتعمير", "للتنميه",
    "للتداول", "الاوراق", "الماليه", "للصناعه", "الصناعيه", "للاستثمار",
    "للاغذيه", "الزراعيه", "الكيماويه", "للادويه", "الاسمنت", "للمقاولات",
    "العامه", "الوطنيه", "الاهليه", "الخليجيه", "المصرية", "العربية",
    "التجاريه", "الاقتصاديه", "الاستثماريه", "العقاريه", "الطبيعي", "الغاز",
}


def build_company_index(options):
    """
    من لستة الشركات في صفحة الأخبار: كل شركة ليها مفتاح كامل ومفاتيح مختصرة.
    بيرجع set من النصوص المطبعة اللي لو ظهرت في العنوان يبقى الخبر عن شركة مقيدة.
    """
    keys = set()
    for raw in options:
        name = clean_title(raw)
        if not name:
            continue
        full = norm(name)
        if len(full) >= 6:
            keys.add(full)
        # كلمات مميزة (6 حروف أو أكتر، ومش كلمة عامة ولا بلد/جنسية)
        for tok in full.split():
            if len(tok) >= 6 and tok not in COMPANY_STOPWORDS and tok not in PLACE_WORDS:
                keys.add(tok)
    return keys


STOCK_MARKERS = ["البورصه", "سهم", "السهم", "الاسهم", "راس المال", "نتائج",
                 "ارباح", "كوبون", "توزيعات", "اكتتاب", "عموميه", "افصاح",
                 "شطب", "استحواذ", "مؤشر"]


def company_in_title(title_norm, company_keys):
    """
    الاسم الكامل للشركة لو ظهر يبقى الخبر عنها. الكلمة المميزة لوحدها مش كفاية
    (بتعمل false positives زي "التجاري" أو "السعودية")، فلازم معاها علامة أسهم.
    """
    has_marker = any(m in title_norm for m in STOCK_MARKERS)
    instrument_only = any(w in title_norm for w in GOLD_WORDS + DOLLAR_WORDS)
    for key in company_keys:
        if " " in key and len(key) >= 10:
            if key in title_norm:
                return True
        elif has_marker and not instrument_only and len(key) >= 6:
            if re.search(r"(?:^|\s)" + re.escape(key) + r"(?:\s|$)", title_norm):
                return True
    return False


def is_price_table(title_norm):
    """
    تقرير أسعار يومي، مش حدث: "سعر الذهب اليوم ... استقرار" / "قائمة الأسعار
    الكاملة" / "بداية تعاملات اليوم". التطبيق بيعرض السعر بنفسه.
    """
    if any(w in title_norm for w in ("ختام التعاملات", "بالمصنعيه", "ملخص تعاملات",
                                     "قائمه الاسعار", "في الصاغه", "البيع والشراء",
                                     "بدايه تعاملات", "نهايه تعاملات", "تعاملات اليوم")):
        return True
    mentions = any(w in title_norm for w in ("الذهب", "الدولار", "الفضه", "اليورو",
                                             "الجنيه الذهب", "عيار 21", "عيار 24"))
    dated = bool(re.search(r"\d{1,2}[-/]\d{1,2}", title_norm)) or any(
        w in title_norm for w in WEEKDAYS + MONTHS) or "اليوم" in title_norm or "الان" in title_norm
    energy_mentions = any(w in title_norm for w in ENERGY_WORDS)
    energy_change = energy_mentions and any(w in title_norm for w in ENERGY_CHANGE_MARKERS)
    if mentions and ("يسجل" in title_norm or "سجل" in title_norm) and (
            "استقرار" in title_norm or "اسعار" in title_norm or "سعر" in title_norm):
        return True
    if mentions and dated and (title_norm.startswith("سعر ") or title_norm.startswith("اسعار ")
                               or "سعر الذهب" in title_norm or "سعر الدولار" in title_norm
                               or "سعر صرف" in title_norm or "استقرار" in title_norm
                               or "اسعار الذهب" in title_norm or "اسعار الدولار" in title_norm):
        return True
    if title_norm.startswith("اسعار") and dated:
        # الطاقة ليها تفصيل: عنوان بيعلن قرار تغيير سعر خبر، مش جدول أسعار
        if energy_mentions and energy_change:
            return False
        return True
    # الطاقة: "سعر البنزين اليوم" / "تعريفة الكهرباء اليوم" تقرير أسعار مش قرار
    if energy_mentions and not energy_change and (
            title_norm.startswith("سعر ") or title_norm.startswith("اسعار ")
            or "سعر البنزين" in title_norm or "سعر السولار" in title_norm
            or "سعر الكهرباء" in title_norm or "سعر الغاز" in title_norm
            or "سعر الاسطوانه" in title_norm or "اسعار البنزين" in title_norm
            or "اسعار الكهرباء" in title_norm or "قائمه الاسعار" in title_norm):
        return True
    return False


def is_opinion(title_norm):
    return any(p in title_norm for p in OPINION_PATTERNS)


def has_action(title_norm):
    return any(t in title_norm for t in ACTION_TOKENS)


def has_entity(title_norm, company_keys):
    if company_in_title(title_norm, company_keys):
        return True
    for group in (GOLD_WORDS, DOLLAR_WORDS, STOCKS_WORDS, ENERGY_WORDS):
        for w in group:
            if w in title_norm:
                return True
    return False


def classify(title_norm, company_keys, raw_title=""):
    """بيرجع (التصنيف، سبب) أو (None، سبب الرفض)."""
    if not title_norm or len(title_norm) < 15:
        return None, "عنوان قصير/فاضي"
    if is_price_table(title_norm):
        return None, "جدول أسعار"
    if is_opinion(title_norm):
        return None, "رأي/توقع"
    if not has_entity(title_norm, company_keys):
        return None, "مش مربوط بشركة أو أداة أو قرار"
    if re.match(r"^[^:\"]{3,30}[\"»]?:\s", raw_title) and not company_in_title(title_norm, company_keys):
        return None, "تعليق/رأي محلل"
    if not has_action(title_norm):
        return None, "مفيش حدث"
    if not company_in_title(title_norm, company_keys):
        # أداة أو سياسة بس: لازم سبب أو قرار، مش حركة سعر مجردة
        if not any(w in title_norm for w in DECISION_WORDS + ENERGY_DECISION_WORDS):
            return None, "حركة سعر من غير سبب"
    # التصنيف
    if company_in_title(title_norm, company_keys):
        return TAG_STOCKS, "شركة مقيدة"
    if any(w in title_norm for w in GOLD_WORDS):
        return TAG_GOLD, "ذهب"
    if any(w in title_norm for w in ENERGY_WORDS):
        return TAG_ENERGY, "طاقة"
    if any(w in title_norm for w in DOLLAR_WORDS):
        return TAG_DOLLAR, "دولار/سياسة نقدية"
    if any(w in title_norm for w in STOCKS_WORDS):
        return TAG_STOCKS, "بورصة"
    return None, "مفيش تصنيف"


# ---------------------------------------------------------------------------
# المصدر 1: إفصاحات الشركات (أخبار الشركات على egksco)
# ---------------------------------------------------------------------------

def parse_news_rows(soup):
    items = []
    for link in soup.select("a.NewsLinksssss"):
        title = clean_title(link.get_text(" ", strip=True))
        href = link.get("href") or ""
        date_txt = ""
        tr = link.find_parent("tr")
        while tr is not None:
            lab = tr.find("span", id=lambda x: x and "lbl_Date" in x)
            if lab:
                date_txt = lab.get_text(" ", strip=True)
                break
            tr = tr.find_parent("tr")
        dt = None
        for fmt in ("%b %d %Y %I:%M%p", "%b %d %Y %I:%M %p", "%d/%m/%Y"):
            try:
                dt = datetime.strptime(date_txt, fmt).replace(tzinfo=CAIRO)
                break
            except ValueError:
                continue
        items.append({"title": title, "href": href, "dt": dt, "raw_date": date_txt})
    return items


def fetch_company_news(session, days=COMPANY_NEWS_DAYS):
    """بيرجع (items, company_options). items=[] معناه المصدر فشل."""
    url = EGX + "CompNews.aspx"
    res = fetch(session, url)
    if res is None:
        return None, []
    soup = BeautifulSoup(res.text, "html.parser")
    hidden = hidden_fields(soup)

    sel = soup.find("select", id="ctl00_MainContent_drp_Companies")
    options = []
    if sel:
        options = [o.get_text(" ", strip=True) for o in sel.find_all("option") if o.get("value", "").strip()]

    today = datetime.now(CAIRO)
    start = today - timedelta(days=days)
    payload = dict(hidden)
    payload["ctl00$MainContent$txt_FromDate"] = start.strftime("%d/%m/%Y")
    payload["ctl00$MainContent$txt_ToDate"] = today.strftime("%d/%m/%Y")
    payload["ctl00$MainContent$btn_Search"] = "البحث"

    res2 = fetch(session, url, method="post", data=payload)
    if res2 is None:
        return None, options
    soup2 = BeautifulSoup(res2.text, "html.parser")
    items = parse_news_rows(soup2)

    # ترقيم الصفحات لو موجود: نجيب لحد 3 صفحات
    for page in range(2, 4):
        pager = [a for a in soup2.find_all("a", href=True)
                 if "Page$%d" % page in (a.get("href") or "")]
        if not pager:
            break
        payload2 = dict(hidden_fields(soup2))
        payload2["__EVENTTARGET"] = "ctl00$MainContent$gvNews2"
        payload2["__EVENTARGUMENT"] = "Page$%d" % page
        payload2["ctl00$MainContent$txt_FromDate"] = start.strftime("%d/%m/%Y")
        payload2["ctl00$MainContent$txt_ToDate"] = today.strftime("%d/%m/%Y")
        res3 = fetch(session, url, method="post", data=payload2)
        if res3 is None:
            break
        soup3 = BeautifulSoup(res3.text, "html.parser")
        more = parse_news_rows(soup3)
        if not more:
            break
        items.extend(more)
        soup2 = soup3

    return items, options


# ---------------------------------------------------------------------------
# المصدر 2 و3: أجندة البورصة (كوبونات / أسهم مجانية)
# ---------------------------------------------------------------------------

def parse_agenda(soup, width):
    """
    الجدول في الأجندة بيطلع كل صف مرتين: مرة بخلايا مدموجة (الصف الكلي) ومرة
    بخلايا عادية. بناخد الصفوف اللي عدد خلاياها = width بالظبط.
    """
    grid = soup.find(id=lambda x: x and x.startswith("ctl00_MainContent_dg_"))
    if grid is None:
        return []
    rows = []
    seen = set()
    for tr in grid.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
        if len(cells) != width:
            continue
        if cells[0].startswith("اسم الشركة"):
            continue
        key = tuple(cells)
        if key in seen:
            continue
        seen.add(key)
        rows.append(cells)
    return rows


def clean_company(name):
    """'624318 سيدى كرير للبتروكيماويات' -> 'سيدى كرير للبتروكيماويات'."""
    name = re.sub(r"^\d+\s+", "", clean_title(name))
    return name.strip()


def clean_amount(text):
    """'0.1136524318 جنيه' -> '0.11 جنيه'، و'0.25 سهم مجانى' زي ما هي."""
    text = clean_title(text)
    def repl(m):
        try:
            val = float(m.group(0))
        except ValueError:
            return m.group(0)
        out = ("%.4f" % val).rstrip("0").rstrip(".")
        return out
    text = re.sub(r"\d+\.\d{3,}", repl, text)
    text = text.replace("جنية", "جنيه").replace("جنيه مصرى", "جنيه")
    return text.strip()


def parse_dt(txt):
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(txt.strip(), fmt).replace(tzinfo=CAIRO)
        except (ValueError, AttributeError):
            continue
    return None


def fetch_dividends(session):
    url = EGX + "EAgenda/Dividends.aspx"
    res = fetch(session, url, timeout=90)
    if res is None:
        return None
    rows = parse_agenda(BeautifulSoup(res.text, "html.parser"), width=7)
    out = []
    now = datetime.now(CAIRO)
    for cells in rows:
        name = clean_company(cells[0])
        code = cells[1]
        value = clean_amount(cells[3])
        ex_date, pay_date = cells[4], cells[5]
        if not name or not value:
            continue
        dt = parse_dt(ex_date)
        if dt and not (now - timedelta(days=AGENDA_DAYS_BACK) <= dt <= now + timedelta(days=AGENDA_DAYS_AHEAD)):
            continue
        title = "%s: كوبون %s للسهم — استحقاق %s" % (name, value, ex_date)
        if pay_date:
            title += "، دفع %s" % pay_date
        out.append({"title": clean_title(title), "dt": dt or now,
                    "source": "كوبونات البورصة", "code": code})
    return out


def fetch_bonus_shares(session):
    url = EGX + "EAgenda/BonusShares.aspx"
    res = fetch(session, url, timeout=90)
    if res is None:
        return None
    rows = parse_agenda(BeautifulSoup(res.text, "html.parser"), width=5)
    out = []
    now = datetime.now(CAIRO)
    for cells in rows:
        name = clean_company(cells[0])
        code = cells[1]
        ex_date = cells[2]
        ratio = clean_amount(cells[4])
        if not name or not ratio:
            continue
        dt = parse_dt(ex_date)
        if dt and not (now - timedelta(days=AGENDA_DAYS_BACK) <= dt <= now + timedelta(days=AGENDA_DAYS_AHEAD)):
            continue
        title = "%s: %s — استحقاق %s" % (name, ratio, ex_date)
        out.append({"title": clean_title(title), "dt": dt or now,
                    "source": "أسهم مجانية — البورصة", "code": code})
    return out


# ---------------------------------------------------------------------------
# المصدر 4: جوجل نيوز
# ---------------------------------------------------------------------------

def fetch_rss(session, url):
    res = fetch(session, url, timeout=40)
    if res is None:
        return None
    soup = BeautifulSoup(res.content, "xml")
    out = []
    for item in soup.find_all("item"):
        title = item.find("title")
        pub = item.find("pubDate")
        src = item.find("source")
        if title is None:
            continue
        raw = clean_title(title.get_text(" ", strip=True))
        source = clean_title(src.get_text(" ", strip=True)) if src else ""
        if not source and " - " in raw:
            raw, source = raw.rsplit(" - ", 1)
        dt = None
        if pub is not None:
            try:
                dt = datetime.strptime(pub.get_text(strip=True), "%a, %d %b %Y %H:%M:%S %Z").replace(tzinfo=timezone.utc)
            except ValueError:
                dt = None
        out.append({"title": raw, "source": source or "جوجل نيوز", "dt": dt})
    return out


def strip_source_suffix(title, source):
    if source and title.endswith(" - " + source):
        return title[: -(len(source) + 3)].strip()
    return title


def collect_rss(session, tag, queries, company_keys, dropped):
    out = []
    cutoff = datetime.now(timezone.utc) - timedelta(hours=RSS_MAX_AGE_HOURS)
    for q in queries:
        url = ("https://news.google.com/rss/search?q=" + requests.utils.quote(q) +
               "&hl=ar&gl=EG&ceid=EG:ar")
        items = fetch_rss(session, url)
        if items is None:
            dropped.append({"title": "[فشل الاستعلام] " + q, "reason": "مصدر فشل"})
            continue
        for it in items:
            if it["dt"] and it["dt"] < cutoff:
                continue
            t_norm = norm(it["title"])
            cat, reason = classify(t_norm, company_keys, it["title"])
            if cat is None:
                dropped.append({"title": it["title"], "reason": reason})
                continue
            if cat != tag:
                # بيتصنف تحت تاب تاني — مش بنرميه، بنسيبه للتاب بتاعه
                continue
            out.append({"title": strip_source_suffix(it["title"], it["source"]),
                        "dt": it["dt"] or datetime.now(timezone.utc),
                        "source": it["source"], "tag": tag})
    return out




# ---------------------------------------------------------------------------
# المصدر 5: بيانات البنك المركزي (قرارات الفائدة، التضخم، الاحتياطي، التحويلات)
# ---------------------------------------------------------------------------

CBE_URL = "https://www.cbe.org.eg/ar/news-publications/news"
CBE_KEEP = ["السياسه النقديه", "الفائده", "التضخم", "الاحتياطي", "تحويلات",
            "ميزان المدفوعات", "سعر الصرف", "الجنيه", "الدولار", "الرقابه",
            "التسهيلات", "الائتمان", "الودائع", "الشمول المالي لا"]


def fetch_cbe(session, days=14):
    """
    بيانات البنك المركزي المصري. مصدر اختياري: لو الموقع رفض الطلب أو اتغير
    شكله، بنكمل من غير ما نوقف السكريبت — بس بنقول إنه فشل.
    """
    res = fetch(session, CBE_URL, attempts=2, timeout=40)
    if res is None:
        return None
    soup = BeautifulSoup(res.text, "html.parser")
    out = []
    seen = set()
    now = datetime.now(CAIRO)
    for a in soup.find_all("a", href=True):
        href = a["href"]
        m = re.search(r"/news/(\d{4})/(\d{1,2})/(\d{1,2})/", href)
        if not m:
            continue
        title = clean_title(a.get_text(" ", strip=True))
        if not title or title in seen:
            continue
        seen.add(title)
        try:
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=CAIRO)
        except ValueError:
            continue
        if dt < now - timedelta(days=days):
            continue
        t_norm = norm(title)
        if not any(w in t_norm for w in CBE_KEEP):
            continue
        if not has_action(t_norm):
            continue
        out.append({"title": title, "dt": dt, "source": "البنك المركزي المصري"})
    return out


# ---------------------------------------------------------------------------
# التجميع
# ---------------------------------------------------------------------------

def scrape():
    """
    بيرجع (final, counts, dropped).
    final: صفوف جاهزة للشيت. counts: {tag: n}. dropped: اللي اترمى وليه.
    """
    session = requests.Session()
    session.headers.update({"User-Agent": UA, "Accept-Language": "ar,en;q=0.8"})

    dropped = []
    news_rows = []
    agenda_rows = []
    rss_rows = {TAG_GOLD: [], TAG_DOLLAR: [], TAG_STOCKS: [], TAG_ENERGY: []}
    raw = {"news": 0, "dividends": 0, "bonus": 0, "rss": 0}

    # 1) إفصاحات الشركات — العمود الفقري
    print("📡 إفصاحات الشركات من البورصة...")
    items, options = fetch_company_news(session)
    if items is None:
        print("❌ صفحة إفصاحات الشركات ما ردتش — مش هنبعت حاجة.")
        sys.exit(1)
    company_keys = build_company_index(options)
    raw["news"] = len(items)
    print("   شركات في القائمة: %d — إفصاحات: %d" % (len(options), len(items)))
    for it in items:
        if is_price_table(norm(it["title"])):
            dropped.append({"title": it["title"], "reason": "جدول أسعار"})
            continue
        news_rows.append({"title": it["title"], "dt": it["dt"] or datetime.now(CAIRO),
                          "source": "إفصاحات الشركات"})

    # 2) أجندة البورصة
    print("📡 كوبونات الأرباح...")
    div = fetch_dividends(session)
    if div is None:
        print("❌ صفحة الكوبونات ما ردتش — مش هنبعت حاجة.")
        sys.exit(1)
    raw["dividends"] = len(div)
    print("   كوبونات في النافذة: %d" % len(div))

    print("📡 الأسهم المجانية...")
    bonus = fetch_bonus_shares(session)
    if bonus is None:
        print("❌ صفحة الأسهم المجانية ما ردتش — مش هنبعت حاجة.")
        sys.exit(1)
    raw["bonus"] = len(bonus)
    print("   أسهم مجانية في النافذة: %d" % len(bonus))

    now = datetime.now(CAIRO)
    agenda_rows = sorted(div + bonus, key=lambda r: (abs((r["dt"] - now).days), r["dt"]))

    # 3) البنك المركزي
    print("📡 بيانات البنك المركزي...")
    cbe = fetch_cbe(session)
    if cbe is None:
        print("   ⚠️ موقع البنك المركزي ما ردش — هنكمل من غير ما نوقف.")
        cbe = []
    else:
        print("   بيانات في النافذة: %d" % len(cbe))


    # 4) جوجل نيوز
    for tag, queries in RSS_QUERIES.items():
        print("📡 جوجل نيوز — %s..." % tag)
        got = collect_rss(session, tag, queries, company_keys, dropped)
        rss_rows[tag] = sorted(got, key=lambda r: r["dt"], reverse=True)
        raw["rss"] += len(got)
        print("   عدّى الفلتر: %d" % len(got))

    # 4) التجميع: إفصاحات النهاردة الأول، وبعدين الأجندة، وبعدين أخبار السوق
    final = []
    seen = set()

    kept_tokens = []

    def too_similar(t_norm):
        """نفس الخبر من 6 مواقع = خبر واحد. تشابه كلمات > 0.55 يبقى مكرر."""
        toks = set(t_norm.split())
        if not toks:
            return True
        for other in kept_tokens:
            inter = len(toks & other)
            union = len(toks | other)
            if union and inter / union >= 0.55:
                return True
        return False

    def add(rows, tag, cap):
        kept = 0
        for row in rows:
            if kept >= cap:
                break
            key = norm(row["title"])[:80]
            if key in seen or too_similar(key):
                continue
            seen.add(key)
            kept_tokens.append(set(key.split()))
            prefix = TAG_PREFIX.get(tag, tag)
            final.append({
                "category": TAB_FOR_TAG.get(tag, TAB_MARKETS),
                "title": shorten("%s: %s" % (prefix, row["title"])),
                "description": "المصدر: %s" % row["source"],
                "image": "",
                "time": iso(row["dt"]),
            })
            kept += 1
        return kept

    counts = {}
    counts[TAG_STOCKS] = (add(news_rows, TAG_STOCKS, 7)
                          + add(agenda_rows, TAG_STOCKS, 4)
                          + add(rss_rows[TAG_STOCKS], TAG_STOCKS, 4))
    # الدولار: بيانات البنك المركزي مضمونة (٣ بالكتير)، والباقي أخبار السوق
    dollar_rows = cbe[:3] + [r for r in rss_rows[TAG_DOLLAR] if r not in cbe[:3]][:8]
    dollar_rows.sort(key=lambda r: r["dt"], reverse=True)
    counts[TAG_DOLLAR] = add(dollar_rows, TAG_DOLLAR, 7)
    counts[TAG_GOLD] = add(rss_rows[TAG_GOLD], TAG_GOLD, 7)
    counts[TAG_ENERGY] = add(rss_rows[TAG_ENERGY], TAG_ENERGY, 8)

    final = final[:MAX_TOTAL]
    raw["company_news_kept"] = len(news_rows)
    return final, counts, dropped, raw


def main():
    print("🚀 بدأ سكريبت أخبار نبض الأسعار...")
    final, counts, dropped, raw = scrape()

    print("\n📊 النتيجة: %d خبر" % len(final))
    for tag in (TAG_STOCKS, TAG_DOLLAR, TAG_GOLD, TAG_ENERGY):
        print("   %s: %d" % (tag, counts[tag]))
    tab_counts = {TAB_STOCKS: 0, TAB_MARKETS: 0}
    for row in final:
        tab_counts[row["category"]] = tab_counts.get(row["category"], 0) + 1
    for tab in (TAB_STOCKS, TAB_MARKETS):
        print("   تاب %s: %d" % (tab, tab_counts.get(tab, 0)))
    print("   اتقرأ: إفصاحات %d، كوبونات %d، أسهم مجانية %d، جوجل %d"
          % (raw["news"], raw["dividends"], raw["bonus"], raw["rss"]))
    print("   اترمى في الفلترة: %d" % len(dropped))

    empty = [t for t in (TAG_STOCKS, TAG_DOLLAR, TAG_GOLD, TAG_ENERGY) if counts[t] == 0]
    if empty:
        print("⚠️ موضوع فاضي بعد الفلترة: %s — هنيجي عليه. باقي المصادر رجعت بيانات." % "، ".join(empty))
    for tab in (TAB_STOCKS, TAB_MARKETS):
        if tab_counts.get(tab, 0) == 0:
            print("⚠️ تاب %s طالع فاضي في التشغيلة دي." % tab)
    if len(final) < 8:
        print("🛑 عدد الأخبار قليل (%d) — مش هنبعت." % len(final))
        sys.exit(1)

    if not NEWS_SCRIPT_URL:
        print("\n(تشغيل تجريبي: مفيش NEWS_SCRIPT_URL — مش هيتبعت حاجة)\n")
        for row in final:
            print("  [%s] %s | %s | %s" % (row["category"], row["time"], row["title"], row["description"]))
        return

    try:
        res = requests.post(NEWS_SCRIPT_URL, json={"type": "update_news", "data": final}, timeout=120)
        print("🚀 رد جوجل شيت: %s" % res.text[:200])
        if res.status_code != 200:
            sys.exit(1)
    except Exception as exc:  # noqa: BLE001
        print("❌ فشل الإرسال: %s" % exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
