import requests
from bs4 import BeautifulSoup
import json
import re
import sys
import time
from datetime import date, datetime

# الرابط الخاص ببيانات القطاعات والأسهم
url = "https://egksco-online.com/etrade/Sectors.aspx"
# يفضل دائماً استخدام Environment Variable للرابط، لكن وضعته لك هنا مباشرة كما طلبت
APP_SCRIPT_URL = "https://script.google.com/macros/s/AKfycbzHsQnJf_H8OHvg4bgH9qyBtqjYWVj3jaSDL0Nx5RLF-BNBS3Qno0fF35CA1v9pCRo/exec"

# أقل عدد شركات مقبول قبل الإرسال.
# لو الصفحة رجعت أقل من كده، السكريبت بيفشل ويبعت إشارة حمراء، والشيت بيفضل زي ما هو
# بدل ما قائمة كاملة تتمسح وتتحول لـ٢٢ شركة.
MIN_STOCKS = 120
# لو أكتر من النسبة دي من غير آخر سعر، الصفحة بايظة ومبنبعتش
MAX_NO_PRICE_RATIO = 0.25
_NO_LAST_PRICE = 0   # كام سهم جاله آخر سعر صفر

ZERO = ["0", "0.00", "0.0", ""]

# ===== القطاعات =====
# نفس الصفحة فيها قائمة منسدلة بالقطاعات. اختيار قطاع = postback عادي،
# وبيرجع نفس الجدول بس متفلتر على القطاع. القيم دي من الصفحة نفسها:
# 1 = كل السوق (مش محتاجينه، إحنا عندنا قائمة الأسهم أصلاً)، والباقي القطاعات.
SECTOR_DROPDOWN = "ctl00$MainContent$SectorsDropDownList"
SECTOR_GRID = "ctl00_MainContent_SymbolsGridView1"
SECTORS = [
    ("2", "اتصالات"),
    ("3", "بنوك"),          # المصدر بيسميه BANK — بنعرضه بالعربي زي باقي القطاعات
    ("6", "الكيماويات"),
    ("8", "الاسكان"),
    ("9", "موارد اساسيه"),
    ("10", "التشييد ومواد البناء"),
    ("11", "خدمات مالية"),
    ("12", "اغذية ومشروبات"),
    ("13", "رعاية صحية وادوية"),
    ("14", "اعلام"),
    ("15", "غاز وبترول"),
    ("16", "سياحة وترفية"),
    ("17", "تكنولوجيا"),
    ("18", "موزعون وتجارة تجزئة"),
    ("20", "خدمات ومنتجات صناعية وسيارات"),
    ("21", "منتجات منزلية وشخصية"),
    ("22", "OTC"),
    ("23", "بورصة النيل"),
]
# عضوية الشركة في قطاعها مش بتتغير كل يوم، فبنحفظ الخريطة في ملف جنب السكريبت
# وبنحدّثها مرة في الأسبوع بالكتير. لو الملف مش موجود (زي أول تشغيلة على GitHub)
# بنجيبها كلها من جديد.
SECTOR_CACHE_FILE = "sector_map.json"
SECTOR_CACHE_DAYS = 7
# صفحات القطاعات تقيلة (حوالي ١.٣ ميجا للصفحة)، فبناخدها واحدة ورا التانية
# بفاصل صغير بدل ما نضرب الموقع بكل الطلبات مرة واحدة.
SECTOR_PAUSE = 0.6
# أقل عدد أكواد مقبول في الخريطة قبل ما نعتبرها فاشلة.
# أقل من كده معناها إن الصفحات رجعت ناقصة، وساعتها منبعتش قطاعات غلط.
SECTOR_MIN_CODES = 50

def clean_name(name):
    """تنظيف اسم الشركة ليحتوي على أول 3 كلمات فقط"""
    words = name.split()
    out = " ".join(words[:3]) if len(words) > 3 else name
    out = out.strip()
    # قوس مفتوح اتقطع في النص بيبان غلط في التطبيق
    if out.count("(") > out.count(")"):
        out = out.replace("(", "", 1).strip()
    return out

def to_num(text):
    """خلية نصية -> رقم. بترجع None لو مش رقم (فراغ، نص، أو شرطة)"""
    if text is None:
        return None
    t = text.replace(",", "").replace("%", "").strip()
    if t in ZERO:
        return None
    try:
        return float(t)
    except ValueError:
        return None

def browser_headers():
    return {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    }

def fetch_table():
    """سحب الصفحة مع ٣ محاولات — الموقع بيرجع صفحات ناقصة أحياناً"""
    headers = browser_headers()
    last_err = None
    for attempt in range(1, 4):
        try:
            print(f"📡 محاولة {attempt}: جاري سحب بيانات الأسهم...")
            response = requests.get(url, headers=headers, timeout=25)
            response.raise_for_status()
            soup = BeautifulSoup(response.content, 'html.parser')
            table = soup.find("table", {"id": "ctl00_MainContent_SymbolsGridView1"})
            if table:
                return table
            last_err = "لم يتم العثور على جدول البيانات"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        print(f"⚠️ المحاولة {attempt} فشلت: {last_err}")
        if attempt < 3:
            time.sleep(10)
    return None

def stock_code(cell):
    """كود السهم من لينك الصفحة (زي ODHN.CA) — مفتاح ثابت مش بيتغير زي الاسم"""
    a = cell.find("a")
    if not a:
        return ""
    href = a.get("href") or ""
    m = re.search(r"Code=([A-Za-z0-9.\-]+)", href)
    return m.group(1).strip() if m else ""

def get_stocks_data():
    table = fetch_table()
    if table is None:
        print("❌ مفيش جدول بيانات بعد ٣ محاولات — مش حينفع أبعت حاجة")
        return []

    rows = table.find_all("tr")
    results = []

    # ترتيب الأعمدة في الجدول (٩ أعمدة في صف العنوان):
    # 0 الاسم | 1 اخر سعر | 2 سعر الفتح | 3 أعلى سعر | 4 أقل سعر | 5 إقفال سابق | 6 نسبة التغير | 7 الكمية | 8 القيمة
    # صفوف الشركات فيها ١٣ خلية (الزيادة من صف نسبة التغير المتكسّر في الصفحة)،
    # بس أول ٦ خلايا بنفس الترتيب، فبنتعامل مع الأرقام الثابتة دي.
    for row in rows[1:]:
        cols = row.find_all("td")
        if len(cols) < 6:
            continue

        name_raw = cols[0].text.strip()

        # صفوف العنوان بتتكرر جوه الجدول كل شوية — مش شركات
        if not name_raw or "اسم الشركة" in name_raw:
            continue
        # الاسم لازم يكون نص حقيقي مش رقم
        if name_raw.replace('.', '').isdigit():
            continue

        last_price = to_num(cols[1].text)    # اخر سعر
        open_price = to_num(cols[2].text)    # سعر الفتح
        prev_close = to_num(cols[5].text)    # إقفال سابق

        # السهم اللي ما اتداولش النهاردة: بناخد إقفال سابق بدل ما نشيله
        price = last_price if (last_price and last_price > 0) else prev_close
        if not price or price <= 0:
            continue

        if not (last_price and last_price > 0):
            # الصفحة بترجع صفر في عمود آخر سعر أحياناً وهي بتتحدث.
            # بنعدّهم عشان مننشرش أسعار قديمة على إنها النهاردة.
            global _NO_LAST_PRICE
            _NO_LAST_PRICE += 1

        results.append({
            "code": stock_code(cols[0]),                      # كود السهم — المفتاح الثابت
            "name": clean_name(name_raw),
            "price": price,                                   # اخر سعر
            "change": prev_close if prev_close else 0,        # إقفال سابق — صفر لو المصدر مش باعته
            "open": open_price if open_price else 0           # سعر الفتح — مرجع بديل
        })

    return results

# ===== خريطة القطاعات =====

def hidden_fields(soup):
    """حقول الفورم المخفية (__VIEWSTATE واخواتها) — من غيرها الـ postback بيترفض"""
    data = {}
    for inp in soup.find_all("input", {"type": "hidden"}):
        name = inp.get("name")
        if name:
            data[name] = inp.get("value", "")
    return data

def sector_page(session, headers):
    """الصفحة الأصلية — منها بناخد حقول الفورم ومنها بنستخرج الخريطة"""
    r = session.get(url, headers=headers, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.content, 'html.parser')

def sector_codes(soup, label, mapping):
    """أكواد شركات القطاع من الجدول اللي رجع بعد الـ postback"""
    table = soup.find("table", {"id": SECTOR_GRID})
    if not table:
        return 0
    added = 0
    for row in table.find_all("tr")[1:]:
        cols = row.find_all("td")
        if not cols:
            continue
        code = stock_code(cols[0])
        if not code:
            continue
        mapping[code] = label
        added += 1
    return added

def fetch_sector_map():
    """بنلف على القطاعات واحد واحد ونبني كود السهم -> القطاع.
    أي قطاع يفشل بيتخطى، والسكريبت بيكمل — القطاع مش سبب كافي لضرب التشغيلة كلها."""
    headers = browser_headers()
    session = requests.Session()
    mapping = {}
    ok = 0
    try:
        base = sector_page(session, headers)
        state = hidden_fields(base)
    except Exception as e:
        print(f"⚠️ مقدرتش أفتح صفحة القطاعات: {type(e).__name__}: {e}")
        return {}

    for value, label in SECTORS:
        soup = None
        for attempt in (1, 2):
            data = dict(state)
            data["__EVENTTARGET"] = SECTOR_DROPDOWN
            data["__EVENTARGUMENT"] = ""
            data[SECTOR_DROPDOWN] = value
            try:
                r = session.post(url, data=data, headers=headers, timeout=40)
                r.raise_for_status()
                soup = BeautifulSoup(r.content, 'html.parser')
                if soup.find("table", {"id": SECTOR_GRID}):
                    break
                soup = None
            except Exception as e:
                print(f"⚠️ قطاع {label} محاولة {attempt}: {type(e).__name__}: {e}")
                soup = None
            if soup is None and attempt == 1:
                # الحالة بتبوظ بعد فشل — بنجيب صفحة جديدة ونحاول تاني
                try:
                    state = hidden_fields(sector_page(session, headers))
                except Exception:
                    pass
                time.sleep(2)

        if soup is None:
            print(f"⚠️ قطاع {label}: اتخطى (الصفحة مجابتش الجدول)")
            continue

        added = sector_codes(soup, label, mapping)
        if added:
            ok += 1
        print(f"🏷️ قطاع {label}: {added} شركة")

        # بنحدّث الحالة من الرد نفسه عشان الـ postback اللي بعده يبقى سليم
        fresh = hidden_fields(soup)
        if fresh:
            state = fresh
        time.sleep(SECTOR_PAUSE)

    if ok < 3 or len(mapping) < SECTOR_MIN_CODES:
        print(f"⚠️ خريطة القطاعات ناقصة ({len(mapping)} كود من {ok} قطاع) — مش هستخدمها")
        return {}
    return mapping

def load_sector_cache():
    """الخريطة المحفوظة، بشرط إنها مش أقدم من أسبوع"""
    try:
        with open(SECTOR_CACHE_FILE, encoding="utf-8") as f:
            data = json.load(f)
        mapping = data.get("map") or {}
        saved = data.get("saved") or ""
        if not isinstance(mapping, dict) or not mapping:
            return None
        age = (date.today() - datetime.strptime(saved, "%Y-%m-%d").date()).days
        if age < 0 or age > SECTOR_CACHE_DAYS:
            return None
        print(f"🗂️ خريطة القطاعات محفوظة من {saved} ({len(mapping)} كود) — مش محتاجة تحديث")
        return mapping
    except Exception:
        return None

def save_sector_cache(mapping):
    try:
        with open(SECTOR_CACHE_FILE, "w", encoding="utf-8") as f:
            json.dump({"saved": date.today().isoformat(), "map": mapping}, f, ensure_ascii=False)
    except Exception as e:
        print(f"⚠️ مش قادر أحفظ خريطة القطاعات: {type(e).__name__}: {e}")

def with_sectors(stocks, mapping):
    """إضافة القطاع لكل سهم. اللي مش موجود في الخريطة بياخد نص فاضي،
    والسيرفر بيسيب قطاعه القديم زي ما هو."""
    found = 0
    for s in stocks:
        sector = mapping.get(s.get("code") or "", "")
        s["sector"] = sector
        if sector:
            found += 1
    return found

# --- تنفيذ السكريبت ---
stocks = get_stocks_data()

if not stocks:
    print("⚠️ لا توجد بيانات صالحة لإرسالها.")
    sys.exit(1)

# حذف التكرار: بالكود لو موجود، وإلا بالاسم
unique_stocks = list({(v.get('code') or v['name']): v for v in stocks}.values())

print(f"✅ تم تصفية البيانات: متبقي {len(unique_stocks)} شركة (بعد حذف الأصفار والتكرار).")

# حماية: مش بنمسح الشيت بقائمة ناقصة
_no_last = _NO_LAST_PRICE
_ratio = (_no_last / float(len(unique_stocks))) if unique_stocks else 1.0
if _ratio > MAX_NO_PRICE_RATIO:
    print("🛑 الصفحة راجعة ناقصة: %d شركة من %d من غير آخر سعر (%.0f%%)."
          " مش حينفع أبعت أسعار قديمة — الشيت سايب زي ما هو."
          % (_no_last, len(unique_stocks), _ratio * 100))
    sys.exit(1)

if len(unique_stocks) < MIN_STOCKS:
    print(f"🛑 البيانات ناقصة: {len(unique_stocks)} شركة بس (الحد الأدنى {MIN_STOCKS})."
          " مش حينفع أبعت — الشيت سايب زي ما هو.")
    sys.exit(1)

# القطاعات: مش بتوقف الإرسال لو فشلت
sector_map = load_sector_cache()
if sector_map is None:
    print("🗂️ جاري تحديث خريطة القطاعات...")
    try:
        sector_map = fetch_sector_map()
    except Exception as e:
        print(f"⚠️ خريطة القطاعات فشلت: {type(e).__name__}: {e}")
        sector_map = {}
    if sector_map:
        save_sector_cache(sector_map)
if sector_map:
    mapped = with_sectors(unique_stocks, sector_map)
    print(f"🏷️ القطاعات: {mapped} من {len(unique_stocks)} شركة ليها قطاع")
else:
    print("⚠️ مفيش خريطة قطاعات — هنبعت الأسهم من غير قطاع، والسيرفر بيسيب القطاعات القديمة")

try:
    # إرسال البيانات إلى Google Apps Script
    res = requests.post(
        APP_SCRIPT_URL,
        json={"type": "update_stocks", "data": unique_stocks},
        timeout=120
    )
    print(f"🚀 رد جوجل شيت: {res.text}")
except Exception as e:
    print(f"❌ فشل الإرسال لجوجل: {e}")
    sys.exit(1)
