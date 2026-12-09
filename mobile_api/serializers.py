from rest_framework import serializers
from tracking.forms import NO_ENTREGADO_CHOICES


class RegistroSerializer(serializers.Serializer):
    install_id = serializers.UUIDField()
    secreto = serializers.RegexField(r"\A[A-Za-z0-9_-]{43,128}\Z", write_only=True)
    nombre = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class ResolverSerializer(serializers.Serializer):
    # Opcional: sin empresa se busca en todas las empresas activas por OID/numero.
    empresa = serializers.SlugField(max_length=60, required=False)
    codigo = serializers.CharField(max_length=200)
    hoja_oid = serializers.UUIDField(required=False)


class CargaSerializer(serializers.Serializer):
    empresa = serializers.SlugField(max_length=60)
    remito_id = serializers.IntegerField(min_value=1)
    client_upload_id = serializers.UUIDField()
    canal = serializers.ChoiceField(choices=["logistica", "cliente"], default="logistica")
    comentario = serializers.CharField(max_length=2000, allow_blank=True, default="")
    permitir_duplicada = serializers.BooleanField(default=False)
    confirmar_legibilidad = serializers.BooleanField(default=False)
    motivo = serializers.ChoiceField(choices=NO_ENTREGADO_CHOICES, required=False)
