"""Panel local de demo; solo montado por settings.emulator."""
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from tracking.forms import ValidacionEvidenciaForm
from tracking.models import Evidencia
from tracking.services.admin_ops import validar_evidencia


def health(request):
    return JsonResponse({"mode": "conformados-emulator-demo", "storage": "memory", "erp": "simulated"})


@require_http_methods(["GET", "POST"])
def panel(request):
    error = ""
    if request.method == "POST":
        evidencia = get_object_or_404(Evidencia, pk=request.POST.get("id"))
        form = ValidacionEvidenciaForm(request.POST)
        if form.is_valid():
            validar_evidencia(evidencia=evidencia, **form.cleaned_data)
            return redirect("demo-panel")
        error = "Indica estado y comentario para observar o rechazar."
    return render(request, "emulator.html", {"evidencias": Evidencia.objects.select_related("remito").order_by("-pk"), "error": error})


def image(request, pk):
    evidencia = get_object_or_404(Evidencia, pk=pk)
    if not evidencia.archivo:
        raise Http404
    return FileResponse(evidencia.archivo.open("rb"), content_type="image/jpeg")
