from django.contrib import admin

from .models import AppAndroidRelease


@admin.register(AppAndroidRelease)
class AppAndroidReleaseAdmin(admin.ModelAdmin):
    list_display = ("version", "tamano", "activa", "created_at")
    list_filter = ("activa",)
    readonly_fields = ("tamano", "created_at")
