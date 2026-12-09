from django.db import migrations

# Tenant del ERP (slug de /api/<tenant>/) por empresa existente. Solo completa los vacios.
# Fenix no figura: no existe como Empresa en este sistema (se carga desde el admin con erp_identifier="fenix").
ERP_TENANTS = {
    "pharmacenter": "pharma",
    "salud_renal": "saludrenal",
    "dynamic": "dynamic",
}


def seed_erp_identifier(apps, schema_editor):
    Empresa = apps.get_model("tracking", "Empresa")
    for code, tenant in ERP_TENANTS.items():
        Empresa.objects.filter(code=code, erp_identifier="").update(erp_identifier=tenant)


class Migration(migrations.Migration):
    dependencies = [
        ("tracking", "0012_intento_entrega_archivo"),
    ]

    operations = [
        migrations.RunPython(seed_erp_identifier, migrations.RunPython.noop),
    ]
