import requests
from bs4 import BeautifulSoup
import re
import sys
import time

# الرابط الخاص ببيانات القطاعات والأسهم
url = "https://egksco-online.com/etrade/Sectors.aspx"
# يفضل دائماً استخدام Environment Variable للرابط، لكن وضعته لك هنا مباشرة كما طلبت
APP_SCRIPT_URL = "https://script.google.com/macros/s/AKfycbzHsQnJf_H8OHvg4bgH9qyBtqjYWVj3jaSDL0Nx5RLF-BNBS3Qno0fF35CA1v9pCRo/exec"

# أقل عدد شركات مقبول قبل الإرسال.
# لو الصفحة رجعت أقل من كده، السكريبت بيفشل ويبعت إشارة حمراء، والشيت بيفضل زي ما هو
# بدل ما قائمة كاملة تتمسح وتتحول لـ٢٢ شركة.
MIN_STOCKS = 120

ZERO = ["0", "0.00", "0.0", ""]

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

def fetch_table():
    """سحب الصفحة مع ٣ محاولات — الموقع بيرجع صفحات ناقصة أحياناً"""
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    }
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

        results.append({
            "code": stock_code(cols[0]),                      # كود السهم — المفتاح الثابت
            "name": clean_name(name_raw),
            "price": price,                                   # اخر سعر
            "change": prev_close if prev_close else 0,        # إقفال سابق — صفر لو المصدر مش باعته
            "open": open_price if open_price else 0           # سعر الفتح — مرجع بديل
        })

    return results

# --- تنفيذ السكريبت ---
stocks = get_stocks_data()

if not stocks:
    print("⚠️ لا توجد بيانات صالحة لإرسالها.")
    sys.exit(1)

# حذف التكرار: بالكود لو موجود، وإلا بالاسم
unique_stocks = list({(v.get('code') or v['name']): v for v in stocks}.values())

print(f"✅ تم تصفية البيانات: متبقي {len(unique_stocks)} شركة (بعد حذف الأصفار والتكرار).")

# حماية: مش بنمسح الشيت بقائمة ناقصة
if len(unique_stocks) < MIN_STOCKS:
    print(f"🛑 البيانات ناقصة: {len(unique_stocks)} شركة بس (الحد الأدنى {MIN_STOCKS})."
          " مش حينفع أبعت — الشيت سايب زي ما هو.")
    sys.exit(1)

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
