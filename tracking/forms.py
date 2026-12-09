from django import forms
from django.conf import settings
from django.contrib.auth.forms import AuthenticationForm

from .models import Empresa, RoleDefinition
from .services.erp_queries import NUMERO_HOJA_RE


def _role_choices(current_role: str | None = None) -> list[tuple[str, str]]:
    roles = list(RoleDefinition.objects.filter(active=True).order_by("label").values_list("code", "label"))
    seen = {code for code, _ in roles}

    if current_role and current_role not in seen:
        role = RoleDefinition.objects.filter(code=current_role).first()
        if role:
            roles.append((role.code, role.label))

    return roles


class ImportPdfForm(forms.Form):
    pdf_file = forms.FileField(label="PDF de Hoja de Ruta")

    def clean_pdf_file(self):
        pdf_file = self.cleaned_data["pdf_file"]
        name = (pdf_file.name or "").lower()
        content_type = getattr(pdf_file, "content_type", "") or ""
        if not name.endswith(".pdf") and content_type != "application/pdf":
            raise forms.ValidationError("El archivo debe ser un PDF.")
        return pdf_file


class ImportErpForm(forms.Form):
    numero_hoja = forms.CharField(
        label="Numero de entrega reparto",
        max_length=24,
        widget=forms.TextInput(attrs={"placeholder": "ER0010017635", "autocomplete": "off", "autocapitalize": "characters"}),
    )

    def clean_numero_hoja(self):
        numero = (self.cleaned_data["numero_hoja"] or "").strip().upper()
        if not NUMERO_HOJA_RE.match(numero):
            raise forms.ValidationError("Debe ser 'ER' seguido de digitos (ej: ER0010017635).")
        return numero


class ImportSpreadsheetForm(forms.Form):
    empresa = forms.ModelChoiceField(
        label="Empresa",
        queryset=Empresa.objects.none(),
        empty_label=None,
    )
    archivo = forms.FileField(label="Excel o CSV de Hoja de Ruta")

    def __init__(self, *args, empresas=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["empresa"].queryset = empresas if empresas is not None else Empresa.objects.filter(active=True)

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        name = (archivo.name or "").lower()
        content_type = getattr(archivo, "content_type", "") or ""
        allowed_extensions = (".xlsx", ".xlsm", ".csv")
        allowed_types = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
            "text/csv",
            "application/csv",
        )
        if not any(name.endswith(ext) for ext in allowed_extensions) and content_type not in allowed_types:
            raise forms.ValidationError("El archivo debe ser Excel (.xlsx) o CSV.")
        return archivo


class ImportUsersForm(forms.Form):
    archivo = forms.FileField(label="Excel de usuarios")

    def clean_archivo(self):
        archivo = self.cleaned_data["archivo"]
        name = (archivo.name or "").lower()
        content_type = getattr(archivo, "content_type", "") or ""
        allowed_types = (
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/vnd.ms-excel",
        )
        if not name.endswith((".xlsx", ".xlsm")) and content_type not in allowed_types:
            raise forms.ValidationError("El archivo debe ser Excel (.xlsx o .xlsm).")
        return archivo


class EvidenciaForm(forms.Form):
    archivo = forms.FileField(
        label="Archivo de conformado",
        required=True,
        widget=forms.ClearableFileInput(attrs={"accept": "image/*,.pdf,application/pdf"}),
    )
    comentario = forms.CharField(label="Comentario", required=False, widget=forms.Textarea)
    origen = forms.CharField(label="Origen", required=False)
    confirmar_duplicada = forms.BooleanField(label="Confirmo que deseo cargar otra evidencia", required=False)

    def _validate_evidence_file(self, archivo):
        name = (archivo.name or "").lower()
        content_type = getattr(archivo, "content_type", "") or ""
        is_pdf = name.endswith(".pdf") or content_type == "application/pdf"
        is_image = any(name.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")) or content_type.startswith("image/")
        if not is_image and not is_pdf:
            raise forms.ValidationError("El archivo debe ser una imagen o PDF.")

        max_size_mb = settings.EVIDENCIA_MAX_PDF_SIZE_MB if is_pdf else settings.EVIDENCIA_MAX_IMAGE_SIZE_MB
        max_size_bytes = max_size_mb * 1024 * 1024
        if getattr(archivo, "size", 0) > max_size_bytes:
            raise forms.ValidationError(f"El archivo no puede pesar mas de {max_size_mb} MB.")
        return archivo

    def clean_archivo(self):
        archivo = self.cleaned_data.get("archivo")
        if not archivo:
            raise forms.ValidationError("Debes cargar una foto o archivo.")
        return self._validate_evidence_file(archivo)


NO_ENTREGADO_CHOICES = [
    ("cliente_ausente", "Cliente ausente"),
    ("fuera_de_horario", "Fuera de horario"),
    ("direccion_incorrecta", "Direccion incorrecta"),
    ("cliente_rechaza_entrega", "Cliente rechaza entrega"),
    ("falta_documentacion", "Falta documentacion"),
    ("acceso_restringido", "Acceso restringido"),
    ("otro", "Otro"),
]


class NoEntregadoForm(forms.Form):
    motivo = forms.ChoiceField(choices=NO_ENTREGADO_CHOICES)
    comentario = forms.CharField(label="Comentario", required=False, widget=forms.Textarea)
    archivo = forms.FileField(
        label="Constancia de visita (foto opcional)",
        required=False,
        widget=forms.ClearableFileInput(attrs={"accept": "image/*"}),
    )

    def clean_archivo(self):
        archivo = self.cleaned_data.get("archivo")
        if not archivo:
            return archivo
        name = (archivo.name or "").lower()
        content_type = getattr(archivo, "content_type", "") or ""
        is_image = any(name.endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")) or content_type.startswith("image/")
        if not is_image:
            raise forms.ValidationError("La constancia de visita debe ser una imagen.")
        max_bytes = settings.EVIDENCIA_MAX_IMAGE_SIZE_MB * 1024 * 1024
        if getattr(archivo, "size", 0) > max_bytes:
            raise forms.ValidationError(f"La imagen no puede pesar más de {settings.EVIDENCIA_MAX_IMAGE_SIZE_MB} MB.")
        return archivo


class ValidacionEvidenciaForm(forms.Form):
    estado = forms.ChoiceField(
        choices=[
            ("validada", "Validada"),
            ("observada", "Observada"),
            ("rechazada", "Rechazada"),
        ]
    )
    comentario = forms.CharField(label="Comentario", required=False, widget=forms.Textarea)

    def clean(self):
        cleaned_data = super().clean()
        estado = cleaned_data.get("estado")
        comentario = (cleaned_data.get("comentario") or "").strip()
        if estado in {"observada", "rechazada"} and not comentario:
            raise forms.ValidationError("El comentario es obligatorio para observaciones o rechazos.")
        return cleaned_data


class CierreHojaForm(forms.Form):
    comentario = forms.CharField(label="Comentario", required=False, widget=forms.Textarea)


class AnularHojaForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo de anulación",
        required=True,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Describí el motivo por el que se anula esta hoja de ruta."}),
    )


class LoginForm(AuthenticationForm):
    username = forms.CharField(label="Usuario", widget=forms.TextInput(attrs={"autofocus": True}))
    password = forms.CharField(label="Contrasena", strip=False, widget=forms.PasswordInput)


class UserCreateForm(forms.Form):
    username = forms.CharField(label="Usuario", max_length=150)
    email = forms.EmailField(label="Email", required=False)
    password1 = forms.CharField(label="Contrasena", widget=forms.PasswordInput)
    password2 = forms.CharField(label="Confirmar contrasena", widget=forms.PasswordInput)
    rol = forms.ChoiceField(
        label="Rol",
        choices=(),
    )
    empresa_principal = forms.ModelChoiceField(
        label="Empresa principal",
        queryset=Empresa.objects.none(),
        required=True,
        empty_label=None,
    )
    empresas = forms.ModelMultipleChoiceField(
        label="Empresas autorizadas",
        queryset=Empresa.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    share_logistica = forms.BooleanField(label="Permitir compartir link logistica", required=False)
    share_cliente = forms.BooleanField(label="Permitir compartir link cliente", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["rol"].choices = _role_choices()
        empresas = Empresa.objects.filter(active=True).order_by("name")
        self.fields["empresa_principal"].queryset = empresas
        self.fields["empresas"].queryset = empresas

    def clean(self):
        cleaned_data = super().clean()
        if cleaned_data.get("password1") != cleaned_data.get("password2"):
            raise forms.ValidationError("Las contrasenas no coinciden.")
        empresa_principal = cleaned_data.get("empresa_principal")
        empresas = list(cleaned_data.get("empresas") or [])
        if empresa_principal and empresa_principal not in empresas:
            empresas.append(empresa_principal)
            cleaned_data["empresas"] = empresas
        return cleaned_data


class UserUpdateForm(forms.Form):
    username = forms.CharField(label="Usuario", max_length=150)
    email = forms.EmailField(label="Email", required=False)
    password = forms.CharField(label="Nueva contrasena (opcional)", required=False, widget=forms.PasswordInput)
    rol = forms.ChoiceField(
        label="Rol",
        choices=(),
    )
    empresa_principal = forms.ModelChoiceField(
        label="Empresa principal",
        queryset=Empresa.objects.none(),
        required=True,
        empty_label=None,
    )
    empresas = forms.ModelMultipleChoiceField(
        label="Empresas autorizadas",
        queryset=Empresa.objects.none(),
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    share_logistica = forms.BooleanField(label="Permitir compartir link logistica", required=False)
    share_cliente = forms.BooleanField(label="Permitir compartir link cliente", required=False)
    is_active = forms.BooleanField(label="Usuario activo", required=False)
    is_staff = forms.BooleanField(label="Acceso staff", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        current_role = ""
        if self.data:
            current_role = self.data.get("rol", "")
        if not current_role:
            current_role = self.initial.get("rol", "")
        self.fields["rol"].choices = _role_choices(current_role)
        empresas = Empresa.objects.filter(active=True).order_by("name")
        self.fields["empresa_principal"].queryset = empresas
        self.fields["empresas"].queryset = empresas

    def clean(self):
        cleaned_data = super().clean()
        empresa_principal = cleaned_data.get("empresa_principal")
        empresas = list(cleaned_data.get("empresas") or [])
        if empresa_principal and empresa_principal not in empresas:
            empresas.append(empresa_principal)
            cleaned_data["empresas"] = empresas
        return cleaned_data


class UserDeleteForm(forms.Form):
    confirm = forms.BooleanField(label="Confirmo eliminar este usuario")
