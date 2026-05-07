# Muqawil Suppliers Scraper — Windows Run Instructions

## السحب الكامل من جهازك (Recommended)

### 1. تثبيت المتطلبات (مرة واحدة)

افتح **PowerShell** أو **CMD** وشغل:

```powershell
cd "C:\Users\PC\Documents\AI Sales OS\pipelines\muqawil_suppliers"
pip install -r requirements.txt
```

### 2. السحب الكامل (~9,300 مورد، 3-4 ساعات)

```powershell
cd "C:\Users\PC\Documents\AI Sales OS\pipelines\muqawil_suppliers"
python muqawil_suppliers_scraper.py
```

**لا تغلق نافذة الـ Terminal** حتى يكتمل. الـ scraper:
- يحفظ checkpoint كل 5 صفحات (لو انقطع — يكمل من نفس النقطة)
- يطبع progress كل 25 صفحة
- ينتج Excel + CSV + JSON في `output/`

### 3. لو انقطع — استئناف

```powershell
python muqawil_suppliers_scraper.py --resume
```

### 4. خيارات إضافية

```powershell
# اختبار بسيط 50 مورد
python muqawil_suppliers_scraper.py --limit 50

# السحب من صفحة معينة
python muqawil_suppliers_scraper.py --start-page 100

# اختبار 3 صفحات فقط
python muqawil_suppliers_scraper.py --test 3
```

### 5. النتائج النهائية

بعد اكتمال السحب، الملفات تكون في:
```
pipelines/muqawil_suppliers/output/
├── muqawil_suppliers.xlsx     ← الملف الرئيسي
├── muqawil_suppliers.csv      ← نسخة CSV
├── data_raw.json              ← البيانات الخام
├── checkpoint.json            ← آخر نقطة (للاستئناف)
└── errors.log                 ← سجل الأخطاء
```

### 6. بعد اكتمال السحب — رفع Notion

شغل الـ Notion sync script (سيتم إنشاؤه قريباً):
```powershell
python notion_sync.py
```

---

## معلومات تقنية

- **عدد الصفحات:** 930
- **موردين/صفحة:** 10
- **إجمالي متوقع:** ~9,300 مورد
- **معدل السحب:** ~2,500 مورد/ساعة (~1.4 ثانية لكل مورد)
- **الوقت المتوقع:** 3.5-4 ساعات
- **Concurrency:** 3 طلبات متوازية (لطيف على السيرفر)

## الحقول المستخرجة

| الحقل | المصدر | مثال |
|---|---|---|
| `supplier_id` | URL | `1` |
| `company_name` | h2.card-title | `مصنع شركة المستقبل للسيراميك والبورسلان` |
| `email` | Cloudflare-decoded | `h.alyousef@futureceramic.com` |
| `city` | detail page info-box | `الدمام` |
| `region` | detail page info-box | `المنطقة الشرقية` |
| `primary_specialist_id` | listing card | `2516120005` |
| `primary_specialist_name` | listing card | `الواح جرانيت` |
| `activities` | detail page (h3 الأنشطة) | `صنع المنتجات الطفلية الانشائية` |
| `products` | detail page (h3 المنتجات) | `الواح جرانيت \| جرانيت ارضيات...` |
| `company_url` | listing | `https://muqawil.org/ar/suppliers/1` |
| `scraped_at` | timestamp | `2026-05-04T10:45:25` |
