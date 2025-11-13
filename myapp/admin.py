from django.contrib import admin

# Register your models here.
# myapp/admin.py
from .models import Profile
from django.utils.html import format_html
from .models import Profile

@admin.action(description="Activar perfiles seleccionados")
def activar_perfiles(modeladmin, request, queryset):
    queryset.update(is_active=True)

@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "universidad", "carrera", "semestre")
    actions = [activar_perfiles]

@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "universidad", "carrera", "ver_perfil")

    # Aquí defines la columna con el botón
    def ver_perfil(self, obj):
        return format_html(
            '<a class="button" href="/admin/myapp/profile/{}/change/">✏️ Editar</a>', obj.id
        )
    ver_perfil.short_description = "Acción"


@admin.action(description="Marcar como activos")
def marcar_activos(modeladmin, request, queryset):
    queryset.update(is_active=True)

@admin.register(Profile)
class ProfileAdmin(admin.ModelAdmin):
    actions = [marcar_activos]
