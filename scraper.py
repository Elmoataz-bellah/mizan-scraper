import requests
from bs4 import BeautifulSoup
import json
import re
import sys
import time
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

# الرابط الخاص ببيانات القطاعات والأسهم
url = "https://egksco-online.com/etrade/Sectors.aspx"
# يفضل دائماً استخدام Environment Variable للرابط، لكن وضعته لك هنا مباشرة كما طلبت
APP_SCRIPT_URL = "https://script.google.com/macros/s/AKfycbwKgLqlMs6BJPSw1pRMekZYS0xBgU6iZUggxZzwLhFZ3BsXdW4GmK5VV5HffKu45URp/exec"

# أقل عدد شركات مقبول قبل الإرسال.
# لو الصفحة رجعت أقل من كده، السكريبت بيفشل ويبعت إشارة حمراء، والشيت بيفضل زي ما هو
# بدل ما قائمة كاملة تتمسح وتتحول لـ٢٢ شركة.
MIN_STOCKS = 120

# ===== السوق: المؤشرات وقيمة التداول =====
# المؤشرات من مباشر (نفس الأرقام اللي في كارت الأسعار اليومي)
MUBASHER_URL = "https://www.mubasher.info/markets/EGX"
# قيمة التداول الإجمالية للجلسة من ملخص السوق
EAC_URL = "https://eac-finance.com/en/market-summary/"
# كود المؤشر في مباشر -> الاسم اللي التطبيق بيستخدمه
INDEX_CODES = [("EGX30", "egx30"), ("EGX70 EWI", "egx70"),
               ("EGX100 EWI", "egx100"), ("SHARIAH", "shariah")]
# قيمة تداول أقل/أكبر من كده معناها إن القراءة بايظة — منبعتهاش
VALUE_MIN, VALUE_MAX = 50_000_000, 300_000_000_000
# لو أكتر من النسبة دي من غير آخر سعر، الصفحة بايظة ومبنبعتش
MAX_NO_PRICE_RATIO = 0.25
_NO_LAST_PRICE = 0   # كام سهم جاله آخر سعر صفر

# ===== نافذة الجلسة =====
# البورصة المصرية: الأحد-الخميس، الجلسة 10:00 لـ 14:30.
# بنسيب هامش لحد 15:45 عشان إقفال اليوم يتسجل بعد القفل. الجمعة والسبت إجازة.
# أي تشغيلة بره النافذة دي بتخرج بنجاح من غير سحب ولا إرسال (مش عايزين أحمر كدّاب).
SESSION_WEEKDAYS = (6, 0, 1, 2, 3)   # الأحد=6، الاثنين=0 ... الخميس=3 (datetime.weekday)
SESSION_START_HHMM = 1000
SESSION_END_HHMM = 1545
# الصفحة أحياناً بترجع جدول فاضي أو ناقص في أول لحظة. بنعيد السحب كذا دورة قبل ما نفشل.
MAX_FETCH_CYCLES = 3
FETCH_CYCLE_SLEEP = 45   # ثانية بين كل دورة

# ===== فحص EGX30 من مصدر تاني =====
# مباشر هو المصدر اللي بنقرا منه المؤشرات. قبل ما نبعت، بنقارن EGX30 بمصدر مستقل
# (TradingView) — لو الفرق أكبر من ١٪ يبقى فيه حاجة غلط ومبنبعتش.
CROSS_CHECK_URL = "https://scanner.tradingview.com/egypt/scan"
CROSS_CHECK_MAX_DIFF = 1.0   # نسبة مئوية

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
        # صفوف المؤشرات مش أسهم — متتبعتش مع قائمة الشركات
        if "INDEX" in name_raw.upper() or "مؤشر" in name_raw:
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

# ===== السوق: المؤشرات وقيمة التداول =====

def json_array_after(html_text, key):
    """مصفوفة JSON مدمجة في صفحة مباشر — بنقصّها بقوس متوازن ونقراها"""
    i = html_text.find('"%s":[' % key)
    if i < 0:
        return None
    j = html_text.index('[', i)
    depth = 0
    for k in range(j, len(html_text)):
        ch = html_text[k]
        if ch == '[':
            depth += 1
        elif ch == ']':
            depth -= 1
            if depth == 0:
                return html_text[j:k + 1]
    return None

def fetch_indices():
    """EGX30 وEGX70 وEGX100 والشريعة — القيمة ونسبة التغير وتاريخ الجلسة.
    بيرجع dict فاضي لو فشل، والسيرفر بيسيب آخر أرقام زي ما هي."""
    out = {}
    try:
        r = requests.get(MUBASHER_URL, headers=browser_headers(), timeout=25)
        r.raise_for_status()
        raw = json_array_after(r.text, "indices")
        if not raw:
            raise ValueError("مفيش جدول مؤشرات في الصفحة")
        wanted = dict(INDEX_CODES)
        for item in json.loads(raw):
            code = (item.get("code") or "").strip()
            if code not in wanted:
                continue
            key = wanted[code]
            value = item.get("value")
            if value is None:
                continue
            out[key] = float(value)
            out[key + "_pct"] = float(item.get("changePercentage") or 0)
            if item.get("priceDate"):
                out["date"] = item["priceDate"]
    except Exception as e:
        print(f"⚠️ المؤشرات: {type(e).__name__}: {e}")
        return {}
    print(f"📊 المؤشرات: EGX30 {out.get('egx30')} | EGX70 {out.get('egx70')} | "
          f"EGX100 {out.get('egx100')} | الشريعة {out.get('shariah')} | جلسة {out.get('date')}")
    return out

def fetch_trading_value():
    """قيمة التداول الإجمالية للجلسة بالجنيه"""
    try:
        r = requests.get(EAC_URL, headers=browser_headers(), timeout=25)
        r.raise_for_status()
        # الرقم في الصفحة جوه خلية لوحده، فبنشيل الوسوم الأول
        text = BeautifulSoup(r.text, "html.parser").get_text(" ")
        m = re.search(r"Trading Value\s*([\d,]{6,})", text)
        if not m:
            raise ValueError("مفيش قيمة تداول في الصفحة")
        v = float(m.group(1).replace(",", ""))
        if not (VALUE_MIN <= v <= VALUE_MAX):
            raise ValueError(f"قيمة مش منطقية: {v:,.0f}")
        print(f"💰 قيمة التداول: {v:,.0f} جنيه")
        return v
    except Exception as e:
        print(f"⚠️ قيمة التداول: {type(e).__name__}: {e}")
        return None

def market_payload():
    """اللي بيتبعت جوه نفس البوست بتاع الأسهم تحت مفتاح market"""
    m = fetch_indices()
    value = fetch_trading_value()
    if value:
        m["value"] = value
    m["source"] = "scraper"
    m["time"] = datetime.now().strftime("%H:%M")
    m.setdefault("date", date.today().isoformat())
    return m

def cairo_now():
    """الوقت دلوقتي بتوقيت القاهرة (سيرفرات GitHub بتشتغل UTC)."""
    try:
        return datetime.now(ZoneInfo("Africa/Cairo"))
    except Exception:
        # لو مفيش بيانات مناطق زمنية على السيرفر: القاهرة = UTC+2 في الشتاء
        return datetime.utcnow() + timedelta(hours=2)


def in_session_window(now=None):
    """جوه نافذة الجلسة؟ (الأحد-الخميس، 10:00-15:45 بتوقيت القاهرة)"""
    now = now or cairo_now()
    if now.weekday() not in SESSION_WEEKDAYS:
        return False
    hhmm = now.hour * 100 + now.minute
    return SESSION_START_HHMM <= hhmm <= SESSION_END_HHMM


def reset_no_last_counter():
    global _NO_LAST_PRICE
    _NO_LAST_PRICE = 0


def fetch_egx30_cross_check():
    """EGX30 من TradingView — مصدر مستقل عن مباشر. بيرجع None لو فشل."""
    try:
        r = requests.post(
            CROSS_CHECK_URL,
            json={"symbols": {"tickers": ["EGX:EGX30"]}, "columns": ["close"]},
            headers={"User-Agent": browser_headers()["User-Agent"],
                     "Content-Type": "application/json"},
            timeout=25,
        )
        r.raise_for_status()
        for row in (r.json().get("data") or []):
            if row.get("s") == "EGX:EGX30":
                vals = row.get("d") or []
                if vals and isinstance(vals[0], (int, float)) and vals[0] > 0:
                    return float(vals[0])
        print("⚠️ فحص EGX30 التاني: مفيش قيمة في رد TradingView")
        return None
    except Exception as e:
        print(f"⚠️ فحص EGX30 التاني: {type(e).__name__}: {e}")
        return None


def cross_check_egx30(ours):
    """يقارن EGX30 اللي هنبعته بمصدر تاني. True = آمن للإرسال."""
    other = fetch_egx30_cross_check()
    if not ours or not other:
        print("⚠️ فحص EGX30: المصدر التاني مش متاح — هنبعت من غير فحص.")
        return True
    diff = abs(float(ours) - float(other)) / float(other) * 100.0
    if diff > CROSS_CHECK_MAX_DIFF:
        print(f"🛑 EGX30 مش متطابق: عندنا {float(ours):,.2f} والمصدر التاني {float(other):,.2f}"
              f" (فرق {diff:.2f}%). مش حينفع أبعت الأسهم — الشيت سايب زي ما هو.")
        return False
    print(f"✅ فحص EGX30: {float(ours):,.2f} ضد {float(other):,.2f} (فرق {diff:.2f}%) — مطابق.")
    return True


# --- تنفيذ السكريبت ---
# 1) بره الجلسة: خروج بنجاح من غير سحب ولا إرسال.
_now = cairo_now()
if not in_session_window(_now):
    print("⏸️ بره وقت الجلسة (%s %s) — مفيش سحب ولا إرسال، التشغيلة انتهت بنجاح."
          % (_now.strftime("%Y-%m-%d"), _now.strftime("%H:%M")))
    sys.exit(0)

# 2) السحب: كذا دورة قبل الحكم بالفشل.
unique_stocks = []
_no_last = 0
_ratio = 1.0
for _cycle in range(1, MAX_FETCH_CYCLES + 1):
    reset_no_last_counter()
    stocks = get_stocks_data()
    # حذف التكرار: بالكود لو موجود، وإلا بالاسم
    unique_stocks = list({(v.get('code') or v['name']): v for v in stocks}.values())
    _no_last = _NO_LAST_PRICE
    _ratio = (_no_last / float(len(unique_stocks))) if unique_stocks else 1.0
    print(f"📊 دورة {_cycle}/{MAX_FETCH_CYCLES}: {len(unique_stocks)} شركة، "
          f"من غير آخر سعر {_no_last} ({_ratio*100:.0f}%)")
    if len(unique_stocks) >= MIN_STOCKS and _ratio <= MAX_NO_PRICE_RATIO:
        break
    if _cycle < MAX_FETCH_CYCLES:
        print(f"⚠️ الدورة {_cycle} ناقصة — إعادة السحب بعد {FETCH_CYCLE_SLEEP} ثانية")
        time.sleep(FETCH_CYCLE_SLEEP)

# 3) حماية: مش بنمسح الشيت بقائمة ناقصة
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
# حماية: مش بنبعت قائمة أصغر من اللي في التطبيق
    try:
        _cur = requests.get(APP_SCRIPT_URL + "?t=" + str(int(time.time())), timeout=60).json()
        _cur_n = len(_cur.get("stocks") or [])
    except Exception:
        _cur_n = 0
    if _cur_n and len(unique_stocks) < int(_cur_n * 0.95):
        print("القائمة الجديدة أقل: %d مقابل %d" % (len(unique_stocks), _cur_n))
        sys.exit(1)
    market = market_payload()
    if not cross_check_egx30(market.get("egx30")):
        sys.exit(1)
    res = requests.post(
        APP_SCRIPT_URL,
        json={"type": "update_stocks", "data": unique_stocks, "market": market},
        timeout=120
    )
    print(f"🚀 رد جوجل شيت: {res.text}")
except Exception as e:
    print(f"❌ فشل الإرسال لجوجل: {e}")
    sys.exit(1)


