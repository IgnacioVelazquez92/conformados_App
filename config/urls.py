from django.contrib import admin
from django.conf import settings
from django.urls import include, path
from django.conf.urls.static import static

urlpatterns = [
    path("api/app/v1/", include("mobile_api.urls")),
    path("app/", include("mobile_api.public_urls")),
    path("admin/", admin.site.urls),
    path("", include("tracking.urls")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
