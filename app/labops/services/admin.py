from django.contrib import admin

from .models import Service


@admin.register(Service)
class ServiceAdmin(admin.ModelAdmin):
    list_display = ("name", "environment", "namespace", "status", "deployed_version", "updated_at")
    list_filter = ("environment", "status", "namespace")
    search_fields = ("name", "slug", "namespace", "owner", "repository")
    prepopulated_fields = {"slug": ("name",)}
    readonly_fields = ("created_at", "updated_at")