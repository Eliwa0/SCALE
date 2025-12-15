from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth import authenticate, login, get_user_model
from django.contrib.auth.decorators import login_required, user_passes_test
from django.middleware.csrf import get_token
from django.http import JsonResponse, HttpResponseForbidden
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST
from django.db.models import Q
from .models import   Item, ItemElement, ScaleRecord, OperationRecord
import json, serial, threading, re
from .models import Vehicle
from django.utils import timezone
from .models import VehicleMovement
from decimal import Decimal, InvalidOperation
from django.views.decorators.csrf import csrf_exempt
from .models import Draft ,DraftItemElement , ScalePermit
import requests
import urllib3
from django.contrib import messages
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
#########################
User = get_user_model()  # استدعاء نموذج المستخدم المخصص


# ===== إعداد الميزان (COM/USB) =====
COM_PORT = "COM3"   # عدّل حسب المنفذ الفعلي
BAUD_RATE = 9600
latest_weight = 0.0  # لتخزين الوزن الأخير المقروء من الميزان

def scale_reader_thread():
    """تشغيل قراءة الميزان في الخلفية وتحديث latest_weight"""
    global latest_weight
    try:
        ser = serial.Serial(COM_PORT, BAUD_RATE, timeout=1)
        print("✅ متصل بالميزان على", COM_PORT)
        while True:
            line = ser.readline().decode(errors="ignore").strip()
            if line:
                match = re.search(r"(\d+(\.\d+)?)", line)
                if match:
                    try:
                        latest_weight = float(match.group(1))
                        print("📦 الوزن الحالي:", latest_weight)
                    except ValueError:
                        continue
    except Exception as e:
        print("❌ خطأ في الاتصال بالميزان:", e)

# بدء قراءة الميزان في Thread منفصل
threading.Thread(target=scale_reader_thread, daemon=True).start()


# ===== تسجيل الدخول =====
@csrf_protect
def login_view(request):
    """صفحة تسجيل الدخول"""
    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")
        user = authenticate(request, username=username, password=password)
        if user:
            login(request, user)
            return redirect("dashboard")
        return render(request, "login.html", {"error": "اسم المستخدم أو كلمة المرور غير صحيحة"})
    return render(request, "login.html")


# ===== لوحة التحكم =====
@login_required
def dashboard_view(request):
    """عرض لوحة التحكم"""
    return render(request, "dashboard.html", {"user": request.user})


# ===== إدارة المستخدمين =====
@login_required
def users_list_view(request):
    """عرض قائمة المستخدمين - فقط للمسؤول"""
    if request.user.role != "admin":
        return redirect("dashboard")
    users = User.objects.all()
    csrf_token = get_token(request)
    return render(request, "users_list.html", {"users": users, "csrf_token": csrf_token})


@login_required
@csrf_protect
def add_user_view(request):
    """إضافة مستخدم جديد - فقط للمسؤول"""
    if request.user.role != "admin":
        return redirect("dashboard")
    if request.method == "POST":
        username = request.POST.get("username")
        password = request.POST.get("password")
        role = request.POST.get("role")
        if username and password and role:
            user = User.objects.create_user(username=username, password=password, role=role)
            # تسجيل العملية في السجل التشغيلي
            OperationRecord.objects.create(
                user=request.user,
                operation_type="add_user",
                description=f"تم إضافة المستخدم {user.username} ({user.role})"
            )
            return redirect("users_list")
    return render(request, "add_user.html")


@login_required
@csrf_protect
def edit_user_view(request, user_id):
    """تعديل بيانات مستخدم - فقط للمسؤول"""
    if request.user.role != "admin":
        return redirect("dashboard")
    user = get_object_or_404(User, id=user_id)
    if request.method == "POST":
        old_username, old_role = user.username, user.role
        user.username = request.POST.get("username")
        role = request.POST.get("role")
        if role:
            user.role = role
        password = request.POST.get("password")
        if password:
            user.set_password(password)
        user.save()
        OperationRecord.objects.create(
            user=request.user,
            operation_type="edit_user",
            description=f"تم تعديل المستخدم {old_username} ({old_role}) إلى {user.username} ({user.role})"
        )
        return redirect("users_list")
    return render(request, "edit_user.html", {"user": user})


@login_required
@csrf_protect
def delete_user_view(request, user_id):
    """حذف مستخدم - فقط للمسؤول وبـ POST فقط"""
    if request.user.role != "admin":
        return redirect("dashboard")
    if request.method != "POST":
        return HttpResponseForbidden("فقط POST مسموح لحذف المستخدمين.")
    user = get_object_or_404(User, id=user_id)
    username, role = user.username, user.role
    user.delete()
    OperationRecord.objects.create(
        user=request.user,
        operation_type="delete_user",
        description=f"تم حذف المستخدم {username} ({role})"
    )
    return redirect("users_list")


# ===== إدارة الأصناف =====
@login_required
def items_list_view(request):
    """عرض جميع الأصناف"""
    items = Item.objects.all()
    return render(request, "items_list.html", {"items": items})


@login_required
@csrf_protect
def add_item_with_elements_view(request):
    """إضافة صنف مع عناصره - فقط للمسؤول"""
    if request.user.role != "admin":
        return redirect("dashboard")
    if request.method == "POST":
        item_name = request.POST.get("item_name")
        item_code = request.POST.get("item_code")
        item = Item.objects.create(name=item_name, code=item_code)

        OperationRecord.objects.create(
            user=request.user,
            operation_type="add_item",
            item=item,
            description=f"تم إضافة الصنف {item.name} ({item.code})"
        )

        element_names = request.POST.getlist("element_name[]")
        element_weights = request.POST.getlist("element_weight[]")

        for name, weight in zip(element_names, element_weights):
            if name and weight:
                element = ItemElement.objects.create(item=item, name=name, weight=weight)
                OperationRecord.objects.create(
                    user=request.user,
                    operation_type="add_element",
                    item=item,
                    element=element,
                    description=f"تم إضافة عنصر {element.name} للصنف {item.name}"
                )

        return redirect("items_list")

    return render(request, "add_item_with_elements.html")


# ===== حذف صنف أو عنصر =====
@login_required
@csrf_protect
def delete_item_view(request, item_id):
    """حذف صنف مع كل عناصره - POST فقط، للمسؤول فقط"""
    if request.user.role != "admin":
        return HttpResponseForbidden("غير مسموح لك بحذف هذا الصنف.")
    if request.method == "POST":
        item = get_object_or_404(Item, id=item_id)
        item.delete()  # سيمسح الصنف وكل العناصر المرتبطة به بسبب on_delete=models.CASCADE
    return redirect('items_list')


@login_required
@csrf_protect
def delete_element_view(request, element_id):
    """حذف عنصر من صنف - POST فقط، للمسؤول فقط"""
    if request.user.role != "admin":
        return HttpResponseForbidden("غير مسموح لك بحذف هذا العنصر.")
    if request.method == "POST":
        element = get_object_or_404(ItemElement, id=element_id)
        element.delete()
    return redirect('items_list')



@login_required
@csrf_protect
def scale_page_view(request, draft_id=None):
    global latest_weight
    items = Item.objects.all()
    vehicles = Vehicle.objects.filter(vehicle_type='weighing').exclude(
        movements__exit_time__isnull=False
    ).distinct()

    items_elements = {
        item.id: [{"id": el.id, "name": el.name, "weight": float(el.weight)} for el in item.elements.all()]
        for item in items
    }
    items_elements_json = json.dumps(items_elements, ensure_ascii=False)

    draft = None
    initial_weight = Decimal(str(latest_weight or 0))

    if draft_id:
        draft = get_object_or_404(Draft, id=draft_id)
        draft.refresh_from_db()
        
        if draft.weight_second is None:
            calculated_net_first = draft.calculated_net_weight_first
            initial_weight = Decimal(str(calculated_net_first or draft.weight_first or latest_weight or 0))
        else:
            calculated_net_second = draft.calculated_net_weight_second
            initial_weight = Decimal(str(calculated_net_second or draft.weight_second or latest_weight or 0))

    if request.method == "POST":
        vehicle_id = request.POST.get("vehicle") or (draft.vehicle.id if draft else None)
        item_id = request.POST.get("item") or (draft.item.id if draft else None)
        is_first_stage = not draft or draft.weight_first is None
        
        # ✅ قراءة حقل المورد وتحقق منه
        supplier = request.POST.get("supplier", "").strip()
        
        # ✅ التحقق من أن المورد مطلوب
        if not supplier:
            return render(request, "scale_page.html", {
                "vehicles": vehicles,
                "items": items,
                "items_elements_json": items_elements_json,
                "latest_weight": float(initial_weight),
                "draft": draft,
                "error": "يرجى إدخال اسم المورد."
            })
        
        # قراءة الوزن من الحقل المناسب
        weight_field = "weight_first" if is_first_stage else "weight_second"
        weight_str = request.POST.get(weight_field, "").strip()

        try:
            weight = Decimal(str(weight_str)) if weight_str else initial_weight
        except (InvalidOperation, TypeError):
            weight = initial_weight

        if weight < 0:
            weight = -weight

        if not vehicle_id or not item_id:
            return render(request, "scale_page.html", {
                "vehicles": vehicles,
                "items": items,
                "items_elements_json": items_elements_json,
                "latest_weight": float(initial_weight),
                "draft": draft,
                "error": "يرجى اختيار العربية والصنف قبل الحفظ."
            })

        vehicle = Vehicle.objects.get(id=vehicle_id)
        item = Item.objects.get(id=item_id)

        # ===== قراءة بيانات العناصر من الـhidden fields =====
        add_elements_data = request.POST.get("add_elements_first_data" if is_first_stage else "add_elements_second_data", "[]")
        remove_elements_data = request.POST.get("remove_elements_first_data" if is_first_stage else "remove_elements_second_data", "[]")

        # تحويل JSON strings إلى lists
        try:
            add_elements = json.loads(add_elements_data)
            remove_elements = json.loads(remove_elements_data)
        except json.JSONDecodeError:
            add_elements = []
            remove_elements = []

        print(f"DEBUG: مرحلة {'الأولى' if is_first_stage else 'الثانية'}")
        print(f"DEBUG: العناصر المضافة: {add_elements}")
        print(f"DEBUG: العناصر المخصومة: {remove_elements}")

        # ===== حساب الوزن الصافي مع العناصر =====
        total_adjustment = Decimal('0.00')
        
        # حساب الإضافات
        for el_data in add_elements:
            try:
                element = ItemElement.objects.get(id=el_data['id'])
                # الحصول على العدد من البيانات
                count = Decimal(str(el_data.get('count', 1)))
                print(f"DEBUG: إضافة عنصر {element.name} - الوزن: {element.weight} × العدد: {count} = {element.weight * count}")
                total_adjustment += element.weight * count
            except (ItemElement.DoesNotExist, KeyError, ValueError) as e:
                print(f"DEBUG خطأ في العنصر المضاف: {e}")
                continue
        
        # حساب الخصومات
        for el_data in remove_elements:
            try:
                element = ItemElement.objects.get(id=el_data['id'])
                # الحصول على العدد من البيانات
                count = Decimal(str(el_data.get('count', 1)))
                print(f"DEBUG: خصم عنصر {element.name} - الوزن: {element.weight} × العدد: {count} = -{element.weight * count}")
                total_adjustment -= element.weight * count
            except (ItemElement.DoesNotExist, KeyError, ValueError) as e:
                print(f"DEBUG خطأ في العنصر المخصوم: {e}")
                continue

        # الوزن الصافي = الوزن الإجمالي + التعديلات
        net_weight = (weight + total_adjustment).quantize(Decimal('0.01'))

        print(f"DEBUG: الوزن الإجمالي: {weight}, التعديلات: {total_adjustment}, الصافي: {net_weight}")

        # ===== حفظ المسودة =====
        if draft is None:
            draft = Draft.objects.create(
                vehicle=vehicle,
                item=item,
                supplier=supplier,  # ✅ حفظ المورد في المسودة
                weight_first=weight if is_first_stage else None,
                net_weight_first=net_weight if is_first_stage else None,
                weight_second=weight if not is_first_stage else None,
                net_weight_second=net_weight if not is_first_stage else None,
            )
        else:
            draft.supplier = supplier  # ✅ تحديث المورد في المسودة
            if is_first_stage:
                draft.weight_first = weight
                draft.net_weight_first = net_weight
            else:
                draft.weight_second = weight
                draft.net_weight_second = net_weight
                draft.is_closed = True

        draft.save()  # ✅ حفظ المسودة أولاً

        # ✅ إنشاء أو تحديث التصريح مع بيانات المورد
        permit_data = {
            'driver_name': vehicle.driver_name or '',
            'company': '',
            'purpose': f'شحن {item.name}',
            'supplier': supplier,  # ✅ حقل المورد
        }
        
        # التحقق إذا كان هناك تصريح موجود
        if hasattr(draft, 'permit'):
            # تحديث التصريح الموجود
            draft.permit.supplier = supplier
            draft.permit.save()
        else:
            # إنشاء تصريح جديد
            ScalePermit.objects.create(
                draft=draft,
                **permit_data,
                created_by=request.user
            )

        # حفظ العناصر في المسودة مع العدد
        if is_first_stage:
            # حذف العناصر القديمة
            DraftItemElement.objects.filter(draft=draft, stage=1).delete()
            
            # حفظ الإضافات للوزنة الأولى مع العدد
            for el_data in add_elements:
                try:
                    element = ItemElement.objects.get(id=el_data['id'])
                    count = int(el_data.get('count', 1))
                    # حفظ في DraftItemElement
                    DraftItemElement.objects.create(
                        draft=draft,
                        item_element=element,
                        count=count,
                        stage=1
                    )
                    # إضافة للعلاقات ManyToMany
                    draft.add_elements_first.add(element)
                except (ItemElement.DoesNotExist, KeyError):
                    continue
            
            # حفظ الخصومات للوزنة الأولى مع العدد
            for el_data in remove_elements:
                try:
                    element = ItemElement.objects.get(id=el_data['id'])
                    count = int(el_data.get('count', 1))
                    # حفظ في DraftItemElement
                    DraftItemElement.objects.create(
                        draft=draft,
                        item_element=element,
                        count=count,
                        stage=1
                    )
                    # إضافة للعلاقات ManyToMany
                    draft.remove_elements_first.add(element)
                except (ItemElement.DoesNotExist, KeyError):
                    continue
                    
        else:
            # حذف العناصر القديمة للوزنة الثانية
            DraftItemElement.objects.filter(draft=draft, stage=2).delete()
            
            # حفظ الإضافات للوزنة الثانية مع العدد
            for el_data in add_elements:
                try:
                    element = ItemElement.objects.get(id=el_data['id'])
                    count = int(el_data.get('count', 1))
                    DraftItemElement.objects.create(
                        draft=draft,
                        item_element=element,
                        count=count,
                        stage=2
                    )
                    # إضافة للعلاقات ManyToMany
                    draft.add_elements_second.add(element)
                except (ItemElement.DoesNotExist, KeyError):
                    continue
            
            # حفظ الخصومات للوزنة الثانية مع العدد
            for el_data in remove_elements:
                try:
                    element = ItemElement.objects.get(id=el_data['id'])
                    count = int(el_data.get('count', 1))
                    DraftItemElement.objects.create(
                        draft=draft,
                        item_element=element,
                        count=count,
                        stage=2
                    )
                    # إضافة للعلاقات ManyToMany
                    draft.remove_elements_second.add(element)
                except (ItemElement.DoesNotExist, KeyError):
                    continue

        # ===== حساب الصافي النهائي =====
        if draft.net_weight_first is not None and draft.net_weight_second is not None:
            draft.net_weight_final = abs(draft.net_weight_first - draft.net_weight_second).quantize(Decimal('0.01'))

        draft.save()

        OperationRecord.objects.create(
            user=request.user,
            operation_type="scale_record",
            description=f"تم تسجيل الوزنة {'الأولى' if is_first_stage else 'الثانية'} (مسودة #{draft.id}) - إجمالي: {weight} kg, صافي: {net_weight} kg - المورد: {supplier}"
        )

        # ===== التوجيه بعد الحفظ =====
        if is_first_stage:
            # ✅ بعد الوزنة الأولى: توجيه إلى صفحة التصريح
            messages.success(request, f"✅ تم حفظ الوزنة الأولى للمسودة #{draft.id} - المورد: {supplier}")
            return redirect('scale_permit', draft_id=draft.id)
            
        else:
            # ✅ بعد الوزنة الثانية: يطبع الكارت مباشرة
            messages.success(request, f"✅ تم استكمال الوزنة الثانية للمسودة #{draft.id} - المورد: {supplier}")
            return redirect('final_scale_card', draft_id=draft.id)

    context = {
        "vehicles": vehicles,
        "items": items,
        "items_elements_json": items_elements_json,
        "latest_weight": float(initial_weight),
        "draft": draft,
    }
    
    if draft:
        # جلب العناصر مع العدد للعرض
        context['draft_elements_first'] = draft.draft_elements.filter(stage=1)
        context['draft_elements_second'] = draft.draft_elements.filter(stage=2)
        context['calculated_net_weight_first'] = draft.calculated_net_weight_first
        context['calculated_net_weight_second'] = draft.calculated_net_weight_second
        
        # ✅ إضافة المورد للكونتكس
        context['supplier'] = draft.supplier if hasattr(draft, 'supplier') else ''
    
    return render(request, "scale_page.html", context)
# ===== السجل التشغيلي =====
@login_required
def operations_log_view(request):
    """عرض سجلات العمليات مع إمكانية الفلترة"""
    logs = OperationRecord.objects.all().order_by("-created_at")
    query = request.GET.get("q", "")
    filter_user = request.GET.get("user", "")
    filter_operation = request.GET.get("operation", "")
    filter_item = request.GET.get("item", "")

    if query:
        logs = logs.filter(
            Q(description__icontains=query)
            | Q(user__username__icontains=query)
            | Q(item__name__icontains=query)
            | Q(element__name__icontains=query)
        )

    if filter_user:
        logs = logs.filter(user_id=filter_user)
    if filter_operation:
        logs = logs.filter(operation_type=filter_operation)
    if filter_item:
        logs = logs.filter(item_id=filter_item)

    users = User.objects.all()
    items = Item.objects.all()

    return render(request, "operations_log.html", {
        "logs": logs,
        "users": users,
        "items": items,
        "query": query,
        "filter_user": filter_user,
        "filter_operation": filter_operation,
        "filter_item": filter_item,
    })


# ===== حذف سجل عملية (فقط للمسؤول) =====
@login_required
@require_POST
def delete_operation_view(request, log_id):
    if request.user.role != "admin":
        return HttpResponseForbidden("غير مسموح لك بحذف هذا السجل.")

    log = get_object_or_404(OperationRecord, pk=log_id)
    
    description = f"تم حذف سجل العملية: {log.description}"
    log.delete()
    
    OperationRecord.objects.create(
        user=request.user,
        operation_type="delete_log",
        description=description
    )
    
    return redirect("operations_log")


# ===== API: حفظ الوزن من AJAX مع CSRF =====
@login_required
@csrf_protect
def scale_record_ajax(request):
    """حفظ الوزن عبر AJAX"""
    if request.method != "POST":
        return JsonResponse({"status": "error", "message": "Invalid method"}, status=405)

    try:
        data = json.loads(request.body)
        item_id = data.get("item_id")
        weight = float(data.get("weight", 0))
    except (ValueError, json.JSONDecodeError):
        return JsonResponse({"status": "error", "message": "Invalid data"}, status=400)

    try:
        item = Item.objects.get(id=item_id)
        scale_record = ScaleRecord.objects.create(
            item=item,
            weight=weight,
            created_by=request.user
        )

        OperationRecord.objects.create(
            user=request.user,
            operation_type="scale_record_ajax",
            item=item,
            scale_record=scale_record,
            description=f"تم تسجيل وزن {weight} للصنف {item.name} عبر AJAX"
        )

        return JsonResponse({"status": "success", "weight": weight})
    except Item.DoesNotExist:
        return JsonResponse({"status": "error", "message": "Item not found"}, status=400)


# ===== API: جلب آخر وزن =====
@login_required
def get_latest_weight(request):
    """إرجاع آخر وزن مقروء من الميزان كـ JSON"""
    global latest_weight
    try:
        w = float(latest_weight) if latest_weight else 0.0
        return JsonResponse({"weight": w})
    except Exception as e:
        print("❌ Error in get_latest_weight:", e)
        return JsonResponse({"error": str(e)}, status=500)

from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from .models import Vehicle, VehicleMovement

@login_required
def vehicles_list_view(request):
    search_query = request.GET.get("search", "")

    if request.method == "POST":
        vehicle_number = request.POST.get("vehicle_number")
        driver_name = request.POST.get("driver_name")
        vehicle_type = request.POST.get("vehicle_type")

        # === التحقق الجديد: منع إضافة عربية بنفس رقم عربية لها حركة نشطة ===
        existing_active_vehicles = Vehicle.objects.filter(
            vehicle_number=vehicle_number
        )
        
        # التحقق إذا كان هناك أي عربية بنفس الرقم ولها حركة نشطة
        has_active_movement = False
        for v in existing_active_vehicles:
            if VehicleMovement.objects.filter(vehicle=v, exit_time__isnull=True).exists():
                has_active_movement = True
                break
        
        if has_active_movement:
            messages.error(request, f"لا يمكن إضافة العربية {vehicle_number} لأن هناك عربية أخرى بنفس الرقم ولديها حركة نشطة")
            return redirect("vehicles_list")

        # إذا لا توجد عربية نشطة بنفس الرقم، ننشئ العربية الجديدة
        vehicle = Vehicle.objects.create(
            vehicle_number=vehicle_number,
            driver_name=driver_name,
            vehicle_type=vehicle_type
        )
        
        # تسجيل دخول مباشر للعربية الجديدة
        VehicleMovement.objects.create(
            vehicle=vehicle,
            driver_name=driver_name,
            entry_time=timezone.now()
        )

        messages.success(request, f"تم إضافة العربية {vehicle_number} وتسجيل دخولها")
        return redirect("vehicles_list")

    # عرض العربيات مع البحث
    vehicles = Vehicle.objects.all().order_by('-id')
    if search_query:
        vehicles = vehicles.filter(vehicle_number__icontains=search_query)

    context = {
        "vehicles": vehicles,
        "search_query": search_query,
    }
    return render(request, "vehicles_list.html", context)

@login_required
def vehicle_entry_view(request, vehicle_id):
    vehicle = get_object_or_404(Vehicle, id=vehicle_id)
    
    # === التحقق الجديد: منع تسجيل دخول إذا كانت هناك عربية أخرى بنفس الرقم ولها حركة نشطة ===
    other_active_vehicles = Vehicle.objects.filter(
        vehicle_number=vehicle.vehicle_number
    ).exclude(id=vehicle_id)  # استبعاد العربية الحالية
    
    for other_vehicle in other_active_vehicles:
        if VehicleMovement.objects.filter(vehicle=other_vehicle, exit_time__isnull=True).exists():
            messages.error(request, f"لا يمكن تسجيل دخول العربية {vehicle.vehicle_number} لأن هناك عربية أخرى بنفس الرقم ولديها حركة نشطة")
            return redirect('vehicles_list')
    
    # التحقق الأصلي: منع تسجيل دخول مزدوج لنفس العربية
    has_active_movement = VehicleMovement.objects.filter(
        vehicle=vehicle, 
        exit_time__isnull=True
    ).exists()
    
    if not has_active_movement:
        VehicleMovement.objects.create(
            vehicle=vehicle,
            driver_name=vehicle.driver_name,
            entry_time=timezone.now()
        )
        messages.success(request, f"تم تسجيل دخول العربية {vehicle.vehicle_number}")
    else:
        messages.error(request, "هذه العربية مسجلة دخول بالفعل")
    
    return redirect('vehicles_list')

@login_required  
def vehicle_exit_view(request, vehicle_id):
    vehicle = get_object_or_404(Vehicle, id=vehicle_id)

    # بنسجل خروج لأخر حركة دخول active
    last_active_movement = VehicleMovement.objects.filter(
        vehicle=vehicle, 
        exit_time__isnull=True
    ).order_by('-entry_time').first()
    
    if last_active_movement:
        last_active_movement.exit_time = timezone.now()
        last_active_movement.save()
        messages.success(request, f"تم تسجيل خروج العربية {vehicle.vehicle_number} - العملية انتهت")
    else:
        messages.error(request, "لا توجد حركة دخول نشطة لهذه العربية")

    return redirect("vehicles_list")
@login_required
def draft_list_view(request):
    """عرض قائمة المسودات المفتوحة مع إمكانية البحث"""
    search_query = request.GET.get('search', '')
    
    # التعديل: شيل is_closed=False علشان تعرض كل المسودات
    drafts = Draft.objects.filter(weight_first__isnull=False).order_by('-created_at')
    
    # فلترة حسب رقم العربية إذا كان هناك بحث
    if search_query:
        drafts = drafts.filter(vehicle__vehicle_number__icontains=search_query)
    
    return render(request, 'drafts_list.html', {
        'drafts': drafts,
        'search_query': search_query
    })
@login_required
def resume_draft_view(request, draft_id):
    return scale_page_view(request, draft_id=draft_id)

@login_required
@csrf_exempt
def save_draft_ajax(request):
    if request.method != "POST":
        return JsonResponse({"success": False, "error": "طريقة الطلب غير صحيحة"})

    try:
        data = json.loads(request.body)

        draft_id = data.get("draft_id")
        vehicle_id = data.get("vehicle")
        item_id = data.get("item")

        weight_first = data.get("weight_first")
        weight_second = data.get("weight_second")

        add_elements_first = data.get("add_elements_first", [])
        remove_elements_first = data.get("remove_elements_first", [])
        add_elements_second = data.get("add_elements_second", [])
        remove_elements_second = data.get("remove_elements_second", [])

        # الحصول على المسودة أو إنشائها
        if draft_id:
            draft = Draft.objects.get(id=draft_id)
        else:
            # إنشاء المسودة أولاً بدون العناصر
            draft = Draft.objects.create(
                vehicle_id=vehicle_id, 
                item_id=item_id,
                weight_first=Decimal(str(weight_first)) if weight_first else None,
                weight_second=Decimal(str(weight_second)) if weight_second else None
            )

        # --------------------
        # الوزنة الأولى
        # --------------------
        if weight_first:
            draft.weight_first = Decimal(str(weight_first))
            total_adjustment_1 = Decimal('0.0')
            
            # معالجة العناصر المضافة للوزنة الأولى
            add_elements_first_ids = []
            for el in add_elements_first:
                element = ItemElement.objects.get(id=el["id"])
                count = Decimal(str(el["count"]))
                total_adjustment_1 += element.weight * count
                add_elements_first_ids.append(element.id)
            
            # معالجة العناصر المخصومة من الوزنة الأولى
            remove_elements_first_ids = []
            for el in remove_elements_first:
                element = ItemElement.objects.get(id=el["id"])
                count = Decimal(str(el["count"]))
                total_adjustment_1 -= element.weight * count
                remove_elements_first_ids.append(element.id)
            
            draft.net_weight_first = draft.weight_first + total_adjustment_1
            
            # حفظ العناصر بعد حفظ المسودة
            if add_elements_first_ids:
                draft.add_elements_first.set(ItemElement.objects.filter(id__in=add_elements_first_ids))
            if remove_elements_first_ids:
                draft.remove_elements_first.set(ItemElement.objects.filter(id__in=remove_elements_first_ids))

        # --------------------
        # الوزنة الثانية
        # --------------------
        if weight_second:
            draft.weight_second = Decimal(str(weight_second))
            total_adjustment_2 = Decimal('0.0')
            
            # معالجة العناصر المضافة للوزنة الثانية
            add_elements_second_ids = []
            for el in add_elements_second:
                element = ItemElement.objects.get(id=el["id"])
                count = Decimal(str(el["count"]))
                total_adjustment_2 += element.weight * count
                add_elements_second_ids.append(element.id)
            
            # معالجة العناصر المخصومة من الوزنة الثانية
            remove_elements_second_ids = []
            for el in remove_elements_second:
                element = ItemElement.objects.get(id=el["id"])
                count = Decimal(str(el["count"]))
                total_adjustment_2 -= element.weight * count
                remove_elements_second_ids.append(element.id)
            
            draft.net_weight_second = draft.weight_second + total_adjustment_2
            
            # حفظ العناصر بعد حفظ المسودة
            if add_elements_second_ids:
                draft.add_elements_second.set(ItemElement.objects.filter(id__in=add_elements_second_ids))
            if remove_elements_second_ids:
                draft.remove_elements_second.set(ItemElement.objects.filter(id__in=remove_elements_second_ids))

        # --------------------
        # الصافي النهائي = |الصافي الأول - الصافي الثاني| (القيمة المطلقة)
        # --------------------
        if draft.net_weight_first is not None and draft.net_weight_second is not None:
            # استخدام القيمة المطلقة لمنع القيم السالبة
            draft.net_weight_final = abs(draft.net_weight_first - draft.net_weight_second)

        draft.vehicle_id = vehicle_id
        draft.item_id = item_id
        draft.save()

        return JsonResponse({
            "success": True, 
            "draft_id": draft.id, 
            "net_weight_final": float(draft.net_weight_final or 0),
            "net_weight_first": float(draft.net_weight_first or 0),
            "net_weight_second": float(draft.net_weight_second or 0)
        })

    except ItemElement.DoesNotExist as e:
        return JsonResponse({"success": False, "error": f"عنصر غير موجود: {str(e)}"})
    except Vehicle.DoesNotExist as e:
        return JsonResponse({"success": False, "error": f"عربية غير موجودة: {str(e)}"})
    except Item.DoesNotExist as e:
        return JsonResponse({"success": False, "error": f"صنف غير موجود: {str(e)}"})
    except Exception as e:
        import traceback
        return JsonResponse({
            "success": False, 
            "error": f"خطأ غير متوقع: {str(e)}",
            "traceback": traceback.format_exc()
        })
def grpo_page(request, draft_id):
    draft = get_object_or_404(Draft, id=draft_id)
    return render(request, 'grpo.html', {'draft': draft})


# ===== Scale Permit Views =====
@login_required
def scale_permit_view(request, draft_id):
    """صفحة تصريح الدخول بعد الوزنة الأولى"""
    draft = get_object_or_404(Draft, id=draft_id)
    
    # التأكد من وجود الوزنة الأولى
    if not draft.weight_first:
        messages.error(request, "يجب تسجيل الوزنة الأولى أولاً")
        return redirect('scale_page')
    
    # التحقق إذا كان فيه تصريح موجود
    permit = getattr(draft, 'permit', None)
    
    if request.method == 'POST':
        # بس زر واحد - حفظ التصريح فقط
        if permit:
            # تحديث التصريح الموجود
            permit.driver_name = request.POST.get('driver_name', '')
            permit.driver_id = request.POST.get('driver_id', '')
            permit.phone = request.POST.get('phone', '')
            permit.company = request.POST.get('company', '')
            permit.purpose = request.POST.get('purpose', '')
            permit.notes = request.POST.get('notes', '')
            permit.supplier = request.POST.get('supplier', '')  # ✅ حقل المورد
            permit.save()
            messages.success(request, f"✅ تم تحديث بيانات التصريح للعربية {draft.vehicle.vehicle_number}")
        else:
            # إنشاء تصريح جديد
            permit = ScalePermit.objects.create(
                draft=draft,
                driver_name=request.POST.get('driver_name', draft.vehicle.driver_name or ''),
                driver_id=request.POST.get('driver_id', ''),
                phone=request.POST.get('phone', ''),
                company=request.POST.get('company', ''),
                purpose=request.POST.get('purpose', ''),
                notes=request.POST.get('notes', ''),
                supplier=request.POST.get('supplier', draft.supplier or ''),  # ✅ حقل المورد من المسودة
                created_by=request.user
            )
            messages.success(request, f"✅ تم حفظ بيانات التصريح للعربية {draft.vehicle.vehicle_number}")
        
        # إعادة تحميل الصفحة لعرض البيانات المحفوظة
        return redirect('scale_permit', draft_id=draft.id)
    
    # تحضير البيانات الأولية للعرض
    initial_data = {}
    if permit:
        # إذا فيه تصريح موجود، نعرض بياناته
        initial_data = {
            'driver_name': permit.driver_name,
            'driver_id': permit.driver_id,
            'phone': permit.phone,
            'company': permit.company,
            'purpose': permit.purpose,
            'notes': permit.notes,
            'supplier': permit.supplier,  # ✅ حقل المورد
        }
    else:
        # إذا مفيش تصريح، نستخدم بيانات العربية كقيم افتراضية
        initial_data = {
            'driver_name': draft.vehicle.driver_name or '',
            'driver_id': '',
            'phone': '',
            'company': '',
            'purpose': f'شحن {draft.item.name}',
            'notes': '',
            'supplier': draft.supplier or '',  # ✅ حقل المورد من المسودة
        }
    
    # جلب العناصر المضافة والمخصومة للوزنة الأولى
    draft_elements_first = draft.draft_elements.filter(stage=1)
    
    # حساب الوزن الصافي للوزنة الأولى
    calculated_net_first = draft.calculated_net_weight_first
    
    return render(request, 'scale_permit.html', {
        'draft': draft,
        'permit': permit,
        'initial_data': initial_data,
        'calculated_net_first': calculated_net_first,
        'draft_elements_first': draft_elements_first,
        'has_weight_second': bool(draft.weight_second)
    })
@login_required
def final_scale_card_view(request, draft_id):
    """صفحة كارت الميزان النهائي بعد الوزنة الثانية"""
    draft = get_object_or_404(Draft, id=draft_id)
    
    # التأكد من اكتمال الوزنتين
    if not draft.weight_second:
        messages.error(request, "يجب إكمال الوزنة الثانية أولاً")
        return redirect('resume_draft', draft_id=draft_id)
    
    if request.method == 'POST':
        # إذا ضغط زر الإغلاق أو الطباعة
        return redirect('scale_page')  # يرجع لصفحة الوزنة الأولى (عربية جديدة)
    
    return render(request, 'final_scale_card.html', {
        'draft': draft,
        'calculated_net_first': draft.calculated_net_weight_first,
        'calculated_net_second': draft.calculated_net_weight_second,
        'calculated_net_final': draft.calculated_net_weight_final
    })






##########################



import json
import requests
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

SAP_BASE_URL = "https://192.168.1.102:50000/b1s/v2"
SAP_USER = "manager"
SAP_PASSWORD = "P@55w0rd"
SAP_COMPANYDB = "FINAL_EGAST_27012025"

class SAPSession:
    def __init__(self):
        self.session = requests.Session()
        self.session.verify = False
    
    def __enter__(self):
        # تسجيل الدخول
        login_payload = {
            "CompanyDB": SAP_COMPANYDB,
            "UserName": SAP_USER,
            "Password": SAP_PASSWORD
        }
        login_response = self.session.post(f"{SAP_BASE_URL}/Login", json=login_payload)
        if login_response.status_code != 200:
            raise Exception(f"Login failed: {login_response.text}")
        return self.session
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        # تسجيل الخروج
        self.session.post(f"{SAP_BASE_URL}/Logout")
        self.session.close()

def get_grpo_with_lines(request):
    try:
        with SAPSession() as session:
            # جلب GRPO
            grpo_response = session.get(
                f"{SAP_BASE_URL}/PurchaseDeliveryNotes",
                params={
                    "$select": "DocEntry,DocNum,DocDate,CardCode,CardName,DocTotal",
                    "$top": 5
                }
            )
            
            if grpo_response.status_code != 200:
                return JsonResponse({
                    "error": "Failed to fetch GRPO", 
                    "details": grpo_response.text
                }, status=grpo_response.status_code)

            grpo_data = grpo_response.json()
            documents = grpo_data.get('value', [])
            
            # جلب الـ Lines لكل مستند
            for doc in documents:
                doc_entry = doc.get('DocEntry')
                if doc_entry:
                    full_doc_response = session.get(
                        f"{SAP_BASE_URL}/PurchaseDeliveryNotes({doc_entry})"
                    )
                    if full_doc_response.status_code == 200:
                        full_doc = full_doc_response.json()
                        doc['DocumentLines'] = full_doc.get('DocumentLines', [])

            return JsonResponse({
                "success": True,
                "data": grpo_data
            }, safe=False)

    except Exception as e:
        return JsonResponse({
            "success": False,
            "error": "Unexpected error", 
            "details": str(e)
        }, status=500)

def grpo_form(request):
    return render(request, "grpo_app/grpo.html")

@csrf_exempt
def post_grpo(request):
    if request.method != "POST":
        return JsonResponse({
            "success": False,
            "error": "Method not allowed"
        }, status=405)

    session = None
    try:
        # طباعة البيانات الواردة للمساعدة في debugging
        raw_body = request.body.decode('utf-8')
        print("\n" + "="*50)
        print("Raw Request Body")
        print("="*50)
        print(raw_body)
        
        data = json.loads(raw_body)
        print("\n" + "="*50)
        print("Parsed JSON Data")
        print("="*50)
        print(json.dumps(data, indent=2))

        # التحقق من هيكل البيانات قبل الإرسال
        print("\n" + "="*50)
        print("VALIDATING DATA STRUCTURE")
        print("="*50)
        
        # التحقق من DocumentLines
        if 'DocumentLines' not in data:
            return JsonResponse({
                "success": False,
                "error": "Missing DocumentLines in request"
            }, status=400)
        
        for i, line in enumerate(data['DocumentLines']):
            print(f"Line {i}: {line.get('ItemCode')}, Qty: {line.get('Quantity')}")
            
            # التحقق من BatchNumbers
            if 'BatchNumbers' in line:
                for j, batch in enumerate(line['BatchNumbers']):
                    print(f"  Batch {j}: {batch.get('BatchNumber')}, Qty: {batch.get('Quantity')}")
                    if batch.get('Quantity', 0) <= 0:
                        return JsonResponse({
                            "success": False,
                            "error": f"Batch quantity must be positive in line {i}"
                        }, status=400)
            
            # التحقق من DocumentLinesBinAllocations
            if 'DocumentLinesBinAllocations' in line:
                for k, bin_alloc in enumerate(line['DocumentLinesBinAllocations']):
                    print(f"  Bin {k}: {bin_alloc.get('BinLocationCode')}, Qty: {bin_alloc.get('Quantity')}")
                    if bin_alloc.get('Quantity', 0) <= 0:
                        return JsonResponse({
                            "success": False,
                            "error": f"Bin allocation quantity must be positive in line {i}"
                        }, status=400)

        # إنشاء الجلسة
        session = requests.Session()
        session.verify = False

        # 1) تسجيل الدخول
        login_payload = {
            "CompanyDB": SAP_COMPANYDB,
            "UserName": SAP_USER,
            "Password": SAP_PASSWORD
        }
        
        print("\n" + "="*50)
        print("SAP Login Attempt")
        print("="*50)
        login_response = session.post(f"{SAP_BASE_URL}/Login", json=login_payload)
        
        print(f"Status: {login_response.status_code}")
        if login_response.status_code != 200:
            print(f"Login Failed: {login_response.text}")
            return JsonResponse({
                "success": False,
                "error": "SAP Login failed", 
                "sap_status": login_response.status_code,
                "details": login_response.text
            }, status=401)
        
        print("Login Successful")
        session_id = login_response.json().get('SessionId', 'Unknown')
        print(f"Session ID: {session_id}")

        # 2) POST إلى SAP
        print("\n" + "="*50)
        print("Sending GRPO to SAP")
        print("="*50)
        print(f"URL: {SAP_BASE_URL}/PurchaseDeliveryNotes")
        
        # إرسال البيانات كما هي بدون تعديل
        grpo_response = session.post(
            f"{SAP_BASE_URL}/PurchaseDeliveryNotes",
            json=data,
            headers={'Content-Type': 'application/json'},
            timeout=30
        )

        print(f"Status Code: {grpo_response.status_code}")
        print(f"Response: {grpo_response.text}")

        # 3) تسجيل الخروج
        print("\n" + "="*50)
        print("SAP Logout")
        print("="*50)
        try:
            logout_response = session.post(f"{SAP_BASE_URL}/Logout")
            print(f"Logout Status: {logout_response.status_code}")
        except Exception as logout_error:
            print(f"Logout warning: {logout_error}")

        # معالجة الرد من SAP
        if grpo_response.status_code in (200, 201):
            try:
                response_data = grpo_response.json()
                print("\n" + "="*50)
                print("SUCCESS - GRPO Created")
                print("="*50)
                print(f"DocEntry: {response_data.get('DocEntry')}")
                print(f"DocNum: {response_data.get('DocNum')}")
                
                return JsonResponse({
                    "success": True,
                    "message": "GRPO created successfully",
                    "data": response_data
                })
            except json.JSONDecodeError as json_error:
                print(f"JSON Parse Error but GRPO created: {json_error}")
                return JsonResponse({
                    "success": True,
                    "message": "GRPO created successfully but could not parse response",
                    "raw_response": grpo_response.text
                })
        else:
            # محاولة parsing الخطأ
            error_message = "Unknown error"
            try:
                error_details = grpo_response.json()
                error_message = error_details.get('error', {}).get('message', str(error_details))
                print(f"\nSAP Error Details: {error_message}")
            except json.JSONDecodeError:
                error_details = {"raw_error": grpo_response.text}
                error_message = grpo_response.text
                print(f"\nSAP Raw Error: {error_message}")
            
            return JsonResponse({
                "success": False,
                "error": f"SAP API Error: {error_message}",
                "sap_status": grpo_response.status_code,
                "details": error_details
            }, status=400)

    except json.JSONDecodeError as e:
        print("\n" + "="*50)
        print("JSON DECODE ERROR")
        print("="*50)
        print(f"Error: {str(e)}")
        return JsonResponse({
            "success": False,
            "error": "Invalid JSON in request body",
            "details": str(e)
        }, status=400)
    
    except requests.exceptions.Timeout:
        print("\n" + "="*50)
        print("TIMEOUT ERROR")
        print("="*50)
        return JsonResponse({
            "success": False,
            "error": "SAP server timeout - request took too long",
            "details": "Please try again later"
        }, status=408)
    
    except requests.exceptions.ConnectionError:
        print("\n" + "="*50)
        print("CONNECTION ERROR")
        print("="*50)
        return JsonResponse({
            "success": False,
            "error": "Cannot connect to SAP server",
            "details": "Check SAP server availability and network connection"
        }, status=503)
    
    except Exception as e:
        print("\n" + "="*50)
        print("UNEXPECTED ERROR")
        print("="*50)
        print(f"Error: {str(e)}")
        print(f"Error type: {type(e).__name__}")
        import traceback
        print(f"Traceback: {traceback.format_exc()}")
        
        return JsonResponse({
            "success": False,
            "error": "Unexpected server error",
            "details": str(e)
        }, status=500)
    
    finally:
        # التأكد من إغلاق الجلسة في جميع الأحوال
        if session:
            try:
                session.close()
            except:
                pass

# دالة مساعدة للتحقق من اتصال SAP
def check_sap_connection(request):
    """للتحقق من اتصال SAP"""
    session = None
    try:
        session = requests.Session()
        session.verify = False
        
        login_payload = {
            "CompanyDB": SAP_COMPANYDB,
            "UserName": SAP_USER,
            "Password": SAP_PASSWORD
        }
        
        login_response = session.post(f"{SAP_BASE_URL}/Login", json=login_payload)
        
        if login_response.status_code == 200:
            # محاولة جلب بعض البيانات للتأكد من أن API يعمل
            test_response = session.get(f"{SAP_BASE_URL}/PurchaseDeliveryNotes?$top=1")
            session.post(f"{SAP_BASE_URL}/Logout")
            
            return JsonResponse({
                "success": True,
                "message": "SAP connection is working",
                "login_status": "success",
                "api_test": "success" if test_response.status_code == 200 else "failed"
            })
        else:
            return JsonResponse({
                "success": False,
                "message": "SAP login failed",
                "login_status": "failed",
                "details": login_response.text
            }, status=401)
            
    except Exception as e:
        return JsonResponse({
            "success": False,
            "message": "SAP connection failed",
            "error": str(e)
        }, status=500)
    finally:
        if session:
            session.close()

@csrf_exempt
def get_bin_locations(request):
    """جلب البن لوكيشنات الحقيقية من SAP بدون أي قيم افتراضية"""
    print("=== تم استدعاء get_available_bins ===")
    warehouse = request.GET.get('warehouse', '')
    print(f"المستودع: {warehouse}")
    
    if request.method != "GET":
        return JsonResponse({
            "success": False,
            "error": "Method not allowed"
        }, status=405)

    if not warehouse:
        return JsonResponse({
            "success": False,
            "error": "Warehouse code is required"
        }, status=400)

    session = None
    try:
        session = requests.Session()
        session.verify = False

        # تسجيل الدخول إلى SAP
        login_payload = {
            "CompanyDB": SAP_COMPANYDB,
            "UserName": SAP_USER,
            "Password": SAP_PASSWORD
        }
        
        login_response = session.post(f"{SAP_BASE_URL}/Login", json=login_payload)
        if login_response.status_code != 200:
            return JsonResponse({
                "success": False,
                "error": "SAP Login failed",
                "details": login_response.text
            }, status=401)

        print(f"جلب البن لوكيشنات للمستودع: {warehouse}")

        # جلب البن لوكيشنات من BinLocations — بالقيمة الحقيقية فقط
        print("جلب البن لوكيشنات من BinLocations API...")
        all_bin_locations = []
        skip = 0
        top = 100
        has_more = True
        
        while has_more:
            response = session.get(
                f"{SAP_BASE_URL}/BinLocations",
                params={
                    "$select": "AbsEntry,BinCode,Warehouse,Sublevel1,Sublevel2,Sublevel3",
                    "$filter": f"Warehouse eq '{warehouse}'",
                    "$orderby": "AbsEntry",
                    "$top": top,
                    "$skip": skip
                }
            )
            
            if response.status_code == 200:
                data = response.json()
                bin_locations = data.get('value', [])
                
                if not bin_locations:
                    has_more = False
                else:
                    all_bin_locations.extend(bin_locations)
                    skip += top
                    print(f"تم جلب {len(bin_locations)} بن لوكيشن، المجموع: {len(all_bin_locations)}")
                    
                    if len(bin_locations) < top:
                        has_more = False
            else:
                print(f"خطأ في جلب البن لوكيشنات: {response.status_code} - {response.text}")
                has_more = False

        print(f"إجمالي البن لوكيشنات للمستودع {warehouse}: {len(all_bin_locations)}")

        # استخدام القيم الحقيقية فقط بدون أي قيم افتراضية
        processed_bins = []
        for bin_loc in all_bin_locations:
            # القيمة الحقيقية المسجلة في SAP كما هي
            bin_code = bin_loc.get("BinCode")

            processed_bins.append({
                "AbsEntry": bin_loc.get("AbsEntry"),
                "BinCode": bin_code,
                "Description": f"موقع {bin_code}" if bin_code else "",
                "Warehouse": bin_loc.get("Warehouse", warehouse),
                "Sublevel1": bin_loc.get("Sublevel1"),
                "Sublevel2": bin_loc.get("Sublevel2"),
                "Sublevel3": bin_loc.get("Sublevel3"),
            })

        # تسجيل الخروج
        session.post(f"{SAP_BASE_URL}/Logout")

        # لو مفيش بن لوكيشنات
        if not processed_bins:
            return JsonResponse({
                "success": False,
                "error": f"لا توجد بن لوكيشنات للمستودع {warehouse} في النظام",
                "warehouse": warehouse,
                "note": "يجب إنشاء بن لوكيشنات لهذا المستودع في نظام SAP أولاً"
            }, status=404)

        return JsonResponse({
            "success": True,
            "bins": processed_bins,
            "count": len(processed_bins),
            "warehouse": warehouse,
            "note": f"تم جلب البن لوكيشنات الحقيقية من SAP بدون أي قيم افتراضية"
        })

    except Exception as e:
        print(f"خطأ غير متوقع: {str(e)}")
        import traceback
        print(f"Traceback: {traceback.format_exc()}")
        
        return JsonResponse({
            "success": False,
            "error": f"حدث خطأ في الاتصال بالنظام: {str(e)}",
            "warehouse": warehouse
        }, status=500)
    finally:
        if session:
            session.close()