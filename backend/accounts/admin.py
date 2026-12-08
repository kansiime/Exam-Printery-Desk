from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from simple_history.admin import SimpleHistoryAdmin

from .models import Branch, SignIn, User


@admin.register(Branch)
class BranchAdmin(SimpleHistoryAdmin):
    list_display = ("name", "location", "phone", "is_active")


@admin.register(SignIn)
class SignInAdmin(admin.ModelAdmin):
    list_display = ("at", "username", "success", "ip")
    list_filter = ("success",)
    readonly_fields = [f.name for f in SignIn._meta.fields]


@admin.register(User)
class PrinteryUserAdmin(UserAdmin, SimpleHistoryAdmin):
    list_display = ("username", "first_name", "last_name", "role", "branch", "phone", "is_active")
    list_filter = ("role", "branch", "is_active")
    fieldsets = UserAdmin.fieldsets + (("Printery", {"fields": ("role", "branch", "phone")}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Printery", {"fields": ("first_name", "last_name", "role", "branch", "phone")}),)
