from django.db import models
from django.contrib.auth.models import AbstractUser
from django.conf import settings
from decimal import Decimal
from django.utils import timezone


# ===== Custom User =====
class CustomUser(AbstractUser):
    ROLE_CHOICES = (
        ('admin', 'Admin'),
        ('operator', 'Operator'),
        ('viewer', 'Viewer'),
    )
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='viewer')

    def __str__(self):
        return f"{self.username} ({self.role})"


# ===== Items =====
class Item(models.Model):
    name = models.CharField(max_length=100)
    code = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return f"{self.name} ({self.code})"


# ===== Item Elements =====
class ItemElement(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='elements')
    name = models.CharField(max_length=100)
    weight = models.DecimalField(max_digits=10, decimal_places=2)

    def __str__(self):
        return f"{self.name} - {self.weight}kg"


# ===== Scale Records =====
class ScaleRecord(models.Model):
    item = models.ForeignKey(Item, on_delete=models.CASCADE)
    vehicle = models.ForeignKey("Vehicle", on_delete=models.SET_NULL, null=True, blank=True)
    weight = models.DecimalField(max_digits=10, decimal_places=2)
    net_weight = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if self.net_weight is None and self.item:
            elements_total = sum((el.weight for el in self.item.elements.all()), Decimal('0.00'))
            self.net_weight = Decimal(self.weight) - elements_total
        super().save(*args, **kwargs)


# ===== Operation Records =====
class OperationRecord(models.Model):
    OPERATION_CHOICES = (
        ('add_item', 'إضافة صنف'),
        ('edit_item', 'تعديل صنف'),
        ('delete_item', 'حذف صنف'),
        ('scale_record', 'تسجيل وزن'),
        ('add_element', 'إضافة عنصر'),
        ('edit_element', 'تعديل عنصر'),
        ('delete_element', 'حذف عنصر'),
    )

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    operation_type = models.CharField(max_length=20, choices=OPERATION_CHOICES)
    item = models.ForeignKey(Item, on_delete=models.SET_NULL, null=True, blank=True)
    element = models.ForeignKey(ItemElement, on_delete=models.SET_NULL, null=True, blank=True)
    scale_record = models.ForeignKey(ScaleRecord, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.get_operation_type_display()} - {self.user} - {self.created_at}"


# ===== Vehicles =====
class Vehicle(models.Model):
    VEHICLE_TYPE_CHOICES = [
        ('weighing', 'للتوزين'),
        ('visit', 'زيارة فقط'),
    ]

    vehicle_number = models.CharField(max_length=20)
    driver_name = models.CharField(max_length=100, blank=True, null=True)
    vehicle_type = models.CharField(max_length=10, choices=VEHICLE_TYPE_CHOICES)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.vehicle_number} | {self.driver_name or 'بدون سائق'}"

    @property
    def current_status(self):
        """الحالة الحالية للعربية بناءً على آخر حركة"""
        last_movement = self.movements.order_by('-entry_time').first()
        if last_movement:
            if last_movement.exit_time is None:
                return "متواجدة"
            else:
                return "مغادرة"
        return "لم يتم التسجيل"

    @property
    def last_entry_time(self):
        """آخر وقت دخول"""
        last_movement = self.movements.order_by('-entry_time').first()
        return last_movement.entry_time if last_movement else None

    @property
    def last_exit_time(self):
        """آخر وقت خروج"""
        last_movement = self.movements.order_by('-entry_time').first()
        return last_movement.exit_time if last_movement else None


# ===== Vehicle Movements =====
class VehicleMovement(models.Model):
    vehicle = models.ForeignKey("Vehicle", on_delete=models.CASCADE, related_name="movements")
    driver_name = models.CharField(max_length=100, blank=True, null=True)
    entry_time = models.DateTimeField(default=timezone.now)
    exit_time = models.DateTimeField(blank=True, null=True)
    
    items_added = models.ManyToManyField(ItemElement, blank=True, related_name="added_to_movements")
    items_removed = models.ManyToManyField(ItemElement, blank=True, related_name="removed_from_movements")

    def __str__(self):
        status = "نشطة" if self.exit_time is None else "مكتملة"
        return f"{self.vehicle.vehicle_number} - {self.entry_time} ({status})"

    @property
    def is_active(self):
        """هل الحركة لسة نشطة (لم يتم الخروج بعد)؟"""
        return self.exit_time is None

    def net_weight_change(self):
        """تحسب مجموع الوزن المضاف أو المخصوم في الحركة"""
        added_weight = sum(el.weight for el in self.items_added.all())
        removed_weight = sum(el.weight for el in self.items_removed.all())
        return added_weight - removed_weight

    def duration(self):
        """مدة التواجد (إذا تم الخروج)"""
        if self.exit_time:
            return self.exit_time - self.entry_time
        return None


# ===== DraftItemElement =====
class DraftItemElement(models.Model):
    draft = models.ForeignKey('Draft', on_delete=models.CASCADE, related_name='draft_elements')
    item_element = models.ForeignKey('ItemElement', on_delete=models.CASCADE)
    count = models.PositiveIntegerField(default=1)
    stage = models.IntegerField(default=1)  # 1 للوزنة الأولى، 2 للثانية

    def __str__(self):
        return f"{self.item_element.name} x {self.count}"
    
    @property
    def action_display(self):
        """تحديد الإجراء إضافة أو خصم بناءً على علاقات المسودة"""
        if hasattr(self, '_action_cache'):
            return self._action_cache
        
        try:
            # التحقق من مرحلة الوزنة
            if self.stage == 1:
                if self.draft.add_elements_first.filter(id=self.item_element.id).exists():
                    self._action_cache = ("➕ إضافة", "success")
                elif self.draft.remove_elements_first.filter(id=self.item_element.id).exists():
                    self._action_cache = ("➖ خصم", "danger")
                else:
                    self._action_cache = ("❓ غير محدد", "warning")
            elif self.stage == 2:
                if self.draft.add_elements_second.filter(id=self.item_element.id).exists():
                    self._action_cache = ("➕ إضافة", "success")
                elif self.draft.remove_elements_second.filter(id=self.item_element.id).exists():
                    self._action_cache = ("➖ خصم", "danger")
                else:
                    self._action_cache = ("❓ غير محدد", "warning")
            else:
                self._action_cache = ("❓ غير محدد", "warning")
        except Exception:
            self._action_cache = ("❓ غير محدد", "warning")
        
        return self._action_cache
    
    @property
    def total_weight(self):
        """حساب الوزن الكلي للعنصر (الوزن × العدد)"""
        try:
            return self.item_element.weight * self.count
        except:
            return Decimal('0.00')


# ===== Drafts =====
class Draft(models.Model):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE)
    item = models.ForeignKey(Item, on_delete=models.CASCADE)
    supplier = models.CharField(max_length=200, verbose_name="المورد", null=True, blank=True)
    # الوزنة الأولى
    weight_first = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    net_weight_first = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    
    # العناصر المرتبطة بالوزنة الأولى
    add_elements_first = models.ManyToManyField(ItemElement, related_name='drafts_added_first', blank=True)
    remove_elements_first = models.ManyToManyField(ItemElement, related_name='drafts_removed_first', blank=True)

    # الوزنة الثانية
    weight_second = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    net_weight_second = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    
    # العناصر المرتبطة بالوزنة الثانية
    add_elements_second = models.ManyToManyField(ItemElement, related_name='drafts_added_second', blank=True)
    remove_elements_second = models.ManyToManyField(ItemElement, related_name='drafts_removed_second', blank=True)

    # الصافي النهائي = |الصافي الأول - الصافي الثاني| (القيمة المطلقة)
    net_weight_final = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)

    is_closed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    grpo_created = models.BooleanField(default=False)

    def __str__(self):
        return f"Draft {self.id} - {self.vehicle.vehicle_number} - {self.item.name}"

    def calculate_net_weights(self):
        """احسب الصافي لكل مرحلة والصافي النهائي"""
        # الوزنة الأولى
        if self.weight_first is not None:
            total_adjustment_1 = Decimal('0.00')
            try:
                # حساب التعديلات من DraftItemElement للوزنة الأولى
                draft_elements_1 = self.draft_elements.filter(stage=1)
                for draft_element in draft_elements_1:
                    element = draft_element.item_element
                    count = draft_element.count
                    
                    # تحديد إذا كانت إضافة أو خصم
                    if self.add_elements_first.filter(id=element.id).exists():
                        total_adjustment_1 += element.weight * count
                    elif self.remove_elements_first.filter(id=element.id).exists():
                        total_adjustment_1 -= element.weight * count
                
                self.net_weight_first = self.weight_first + total_adjustment_1
            except (ValueError, AttributeError) as e:
                print(f"Error calculating net weight first: {e}")
                self.net_weight_first = self.weight_first

        # الوزنة الثانية
        if self.weight_second is not None:
            total_adjustment_2 = Decimal('0.00')
            try:
                # حساب التعديلات من DraftItemElement للوزنة الثانية
                draft_elements_2 = self.draft_elements.filter(stage=2)
                for draft_element in draft_elements_2:
                    element = draft_element.item_element
                    count = draft_element.count
                    
                    # تحديد إذا كانت إضافة أو خصم
                    if self.add_elements_second.filter(id=element.id).exists():
                        total_adjustment_2 += element.weight * count
                    elif self.remove_elements_second.filter(id=element.id).exists():
                        total_adjustment_2 -= element.weight * count
                
                self.net_weight_second = self.weight_second + total_adjustment_2
            except (ValueError, AttributeError) as e:
                print(f"Error calculating net weight second: {e}")
                self.net_weight_second = self.weight_second

        # الصافي النهائي = |الصافي الأول - الصافي الثاني| (القيمة المطلقة)
        if (self.net_weight_first is not None and 
            self.net_weight_second is not None):
            self.net_weight_final = abs(self.net_weight_first - self.net_weight_second).quantize(Decimal('0.01'))

    @property
    def calculated_net_weight_first(self):
        """احسب الوزن الصافي للوزنة الأولى مع العناصر (للعرض فقط)"""
        if self.weight_first is None:
            return None
        
        net = self.weight_first
        try:
            # حساب من DraftItemElement
            draft_elements = self.draft_elements.filter(stage=1)
            for draft_element in draft_elements:
                element = draft_element.item_element
                count = draft_element.count
                
                # تحديد إذا كانت إضافة أو خصم
                if self.add_elements_first.filter(id=element.id).exists():
                    net += (element.weight * count)
                elif self.remove_elements_first.filter(id=element.id).exists():
                    net -= (element.weight * count)
        except (ValueError, AttributeError) as e:
            print(f"Error calculating net weight first (property): {e}")
            pass
        return net

    @property
    def calculated_net_weight_second(self):
        """احسب الوزن الصافي للوزنة الثانية مع العناصر (للعرض فقط)"""
        if self.weight_second is None:
            return None
        
        net = self.weight_second
        try:
            # حساب من DraftItemElement
            draft_elements = self.draft_elements.filter(stage=2)
            for draft_element in draft_elements:
                element = draft_element.item_element
                count = draft_element.count
                
                # تحديد إذا كانت إضافة أو خصم
                if self.add_elements_second.filter(id=element.id).exists():
                    net += (element.weight * count)
                elif self.remove_elements_second.filter(id=element.id).exists():
                    net -= (element.weight * count)
        except (ValueError, AttributeError) as e:
            print(f"Error calculating net weight second (property): {e}")
            pass
        return net

    @property
    def calculated_net_weight_final(self):
        """احسب الصافي النهائي (للعرض فقط)"""
        if self.calculated_net_weight_first is None or self.calculated_net_weight_second is None:
            return None
        return abs(self.calculated_net_weight_first - self.calculated_net_weight_second)

    # ===== الخصائص الجديدة =====
    @property
    def has_permit(self):
        """هل للمسودة تصريح مرتبط؟"""
        return hasattr(self, 'permit')
    
    @property  
    def current_stage(self):
        """المرحلة الحالية"""
        if self.weight_second:
            return "مكتملة"
        elif self.weight_first:
            return "في انتظار الوزنة الثانية"
        else:
            return "في انتظار الوزنة الأولى"
    
    @property
    def can_create_permit(self):
        """هل يمكن إنشاء تصريح؟ (بعد الوزنة الأولى)"""
        return self.weight_first is not None and not self.has_permit
    
    @property
    def can_show_final_card(self):
        """هل يمكن عرض الكارت النهائي؟ (بعد الوزنة الثانية)"""
        return self.weight_second is not None

    def save(self, *args, **kwargs):
        """تحديث الحسابات قبل الحفظ"""
        self.calculate_net_weights()
        super().save(*args, **kwargs)
        
    def get_elements_for_stage(self, stage):
        """الحصول على عناصر مرحلة معينة مع العدد"""
        return self.draft_elements.filter(stage=stage)
    
    def get_total_adjustment_for_stage(self, stage):
        """حساب مجموع التعديلات لمرحلة معينة"""
        total = Decimal('0.00')
        try:
            draft_elements = self.draft_elements.filter(stage=stage)
            for draft_element in draft_elements:
                element = draft_element.item_element
                count = draft_element.count
                
                if stage == 1:
                    if self.add_elements_first.filter(id=element.id).exists():
                        total += (element.weight * count)
                    elif self.remove_elements_first.filter(id=element.id).exists():
                        total -= (element.weight * count)
                elif stage == 2:
                    if self.add_elements_second.filter(id=element.id).exists():
                        total += (element.weight * count)
                    elif self.remove_elements_second.filter(id=element.id).exists():
                        total -= (element.weight * count)
        except:
            pass
        return total


# ===== Scale Permit =====
class ScalePermit(models.Model):
    PERMIT_TYPE_CHOICES = [
        ('entry', 'تصريح دخول'),
        ('exit', 'تصريح خروج'), 
        ('both', 'دخول وخروج')
    ]
    
    draft = models.OneToOneField(Draft, on_delete=models.CASCADE, related_name='permit')
    permit_type = models.CharField(max_length=10, choices=PERMIT_TYPE_CHOICES, default='both')
    
    # بيانات السائق (يمكن التعديل عليها في التصريح)
    driver_name = models.CharField(max_length=100)
    driver_id = models.CharField(max_length=20, blank=True, null=True)
    phone = models.CharField(max_length=15, blank=True, null=True)
    company = models.CharField(max_length=100)
    purpose = models.TextField()
    supplier = models.CharField(max_length=200, verbose_name="المورد")   # التوقيتات
    entry_time = models.DateTimeField(auto_now_add=True)
    exit_time = models.DateTimeField(null=True, blank=True)
    
    # ملاحظات إضافية
    notes = models.TextField(blank=True, null=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"تصريح #{self.id} - {self.draft.vehicle.vehicle_number} - {self.driver_name}"
    
    @property
    def permit_status(self):
        """حالة التصريح"""
        if self.exit_time:
            return "مكتمل"
        return "نشط"
    
    @property
    def duration(self):
        """مدة التواجد"""
        if self.exit_time and self.entry_time:
            return self.exit_time - self.entry_time
        return None