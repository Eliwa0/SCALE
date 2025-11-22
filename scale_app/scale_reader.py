import serial
import re
from decimal import Decimal
from scale_app.models import ScaleRecord  # تأكد من مسار الاستيراد الصحيح
from django.contrib.auth import get_user_model

# إعدادات الاتصال بالميزان
COM_PORT = "COM3"  # عدّل على حسب البورت
BAUD_RATE = 9600

# متغير عالمي لتخزين أحدث وزن
latest_weight = Decimal("0.0")

def scale_reader_thread():
    global latest_weight
    try:
        ser = serial.Serial(COM_PORT, BAUD_RATE, timeout=1)
        print("✅ متصل بالميزان على", COM_PORT)
        
        while True:
            line = ser.readline().decode(errors="ignore").strip()
            if line:
                # البحث عن أي رقم عشري أو صحيح في السطر
                match = re.search(r"[-+]?\d*\.\d+|\d+", line)
                if match:
                    try:
                        # تحويل الوزن لـ Decimal لتوافق Django DecimalField
                        latest_weight = Decimal(match.group(0))
                        print("📦 الوزن الحالي:", latest_weight)
                    except Exception as e:
                        print("⚠️ خطأ في تحويل الوزن:", e)
                        continue
                        
    except Exception as e:
        print("❌ خطأ في الاتصال بالميزان:", e)

# مثال لحفظ الوزن في قاعدة البيانات
def save_latest_weight(item_id, user_id):
    global latest_weight
    from scale_app.models import Item

    try:
        item = Item.objects.get(id=item_id)
        user_model = get_user_model()
        user = user_model.objects.get(id=user_id)
        
        # حساب الوزن الصافي من عناصر الصنف
        elements_total = sum(el.weight for el in item.elements.all())
        net_weight = latest_weight - elements_total  # هنا latest_weight و elements_total كلاهما Decimal
        
        # حفظ السجل
        scale_record = ScaleRecord.objects.create(
            item=item,
            weight=latest_weight,
            net_weight=net_weight,
            created_by=user
        )
        print(f"💾 تم حفظ الوزن: {latest_weight}kg | صافي: {net_weight}kg")
        return scale_record
    
    except Exception as e:
        print("❌ خطأ أثناء حفظ الوزن:", e)
        return None
