from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import (
    AcademicSupportRequest,
    Appointment,
    Bill,
    CourseClass,
    Doctor,
    Notification,
    Patient,
    Prescription,
    Schedule,
    User,
)


class CustomUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (
        ('Role Configuration', {'fields': ('role',)}),
    )


admin.site.register(User, CustomUserAdmin)
admin.site.register(Patient)
admin.site.register(Doctor)
admin.site.register(Schedule)
admin.site.register(Appointment)
admin.site.register(Prescription)
admin.site.register(CourseClass)
admin.site.register(AcademicSupportRequest)
admin.site.register(Bill)
admin.site.register(Notification)
