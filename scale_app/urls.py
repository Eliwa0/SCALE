from django.urls import path
from django.contrib.auth.views import LogoutView
from . import views

urlpatterns = [
    # ======== تسجيل الدخول والداشبورد ========
    path('', views.login_view, name='login'),
    path('dashboard/', views.dashboard_view, name='dashboard'),

    # ======== إدارة المستخدمين ========
    path('users/', views.users_list_view, name='users_list'),
    path('users/add/', views.add_user_view, name='add_user'),
    path('users/edit/<int:user_id>/', views.edit_user_view, name='edit_user'),
    path('users/delete/<int:user_id>/', views.delete_user_view, name='delete_user'),

    # ======== إدارة الأصناف ========
    path('items/', views.items_list_view, name='items_list'),
    path('items/add/', views.add_item_with_elements_view, name='add_item'),
    path('items/delete/<int:item_id>/', views.delete_item_view, name='delete_item'),
    path('items/delete-element/<int:element_id>/', views.delete_element_view, name='delete_element'),

    # ======== صفحة الميزان ========
    path('scale/', views.scale_page_view, name='scale_page'),
    path('scale/<int:draft_id>/', views.scale_page_view, name='scale_page_with_draft'),  # رابط جديد للوزنة الثانية
    path('get-latest-weight/', views.get_latest_weight, name='get_latest_weight'),
    path('scale-record-ajax/', views.scale_record_ajax, name='scale_record_ajax'),

    # ======== سجلات العمليات ========
    path('operations-log/', views.operations_log_view, name='operations_log'),
    path('operations-log/delete/<int:log_id>/', views.delete_operation_view, name='delete_operation'),

    # ======== إدارة العربيات ========
    path('vehicles/', views.vehicles_list_view, name='vehicles_list'),
    path('vehicles/exit/<int:vehicle_id>/', views.vehicle_exit_view, name='vehicle_exit'),
    path('vehicles/entry/<int:vehicle_id>/', views.vehicle_entry_view, name='vehicle_entry'),
    
    # ======== المسودات ========
    path('drafts/', views.draft_list_view, name='drafts_page'),  # تم تصحيح الاسم هنا
    path('drafts/resume/<int:draft_id>/', views.resume_draft_view, name='resume_draft'),
    path('save-draft/', views.save_draft_ajax, name='save_draft_ajax'),

    # ======== صفحة GRPO ========
    path('grpo/<int:draft_id>/', views.grpo_page, name='grpo_page'),
    path('grpo/post-grpo/', views.post_grpo, name='post_grpo'),
    path('grpo/get-bin-locations/', views.get_bin_locations, name='get_bin_locations'),
    
    # ======== صفحات الميزان الإضافية ========
    path('scale/final-card/<int:draft_id>/', views.final_scale_card_view, name='final_scale_card'),
    path('scale/permit/<int:draft_id>/', views.scale_permit_view, name='scale_permit'),
    
    # ======== صفحات إضافية ========
    path('check-sap/', views.check_sap_connection, name='check_sap_connection'),
    path('get-grpo/', views.get_grpo_with_lines, name='get_grpo_with_lines'),
    
    # ======== تسجيل الخروج ========
    path('logout/', LogoutView.as_view(next_page='/'), name='logout'),
]