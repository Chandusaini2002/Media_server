from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import User, SiteSettings, Media
@admin.register(User)
class AccountAdmin(UserAdmin):
    def has_delete_permission(self,request,obj=None): return False
    fieldsets=UserAdmin.fieldsets+(("Media settings",{'fields':('bio','quota')}),)
@admin.register(SiteSettings)
class SettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self,request): return not SiteSettings.objects.exists()
    def has_delete_permission(self,request,obj=None): return False
@admin.register(Media)
class PublicModeration(admin.ModelAdmin):
    list_display=('title','owner','kind','created')
    readonly_fields=('title','owner','kind','description','created')
    fields=readonly_fields+('public',)
    def get_queryset(self,request): return super().get_queryset(request).filter(public=True)
    def has_add_permission(self,request): return False
    def has_delete_permission(self,request,obj=None): return False
