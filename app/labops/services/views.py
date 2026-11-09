from urllib.parse import urlencode

from django.conf import settings
from django.contrib import admin
from django.db import DatabaseError, connection
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_GET

from .models import Service


def admin_login(request):
    if settings.LABOPS_OIDC_ENABLED and request.GET.get("local") != "1":
        next_url = urlencode({"next": "/labops/admin/"})
        return redirect(f"{reverse('oidc_authentication_init')}?{next_url}")
    return admin.site.login(request)


@require_GET
def service_list(request):
    services = Service.objects.all()
    return render(request, "services/list.html", {"services": services})


@require_GET
def service_detail(request, slug):
    service = get_object_or_404(Service, slug=slug)
    return render(request, "services/detail.html", {"service": service})


@require_GET
def healthz(request):
    return HttpResponse("ok", content_type="text/plain")


@require_GET
def readyz(request):
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
    except DatabaseError:
        return JsonResponse({"status": "not_ready"}, status=503)
    return JsonResponse({"status": "ready"})