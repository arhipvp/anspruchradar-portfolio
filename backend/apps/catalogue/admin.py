from django.contrib import admin
from django.db import transaction

from .models import Category, Company, CompanyAlias, LegalEntity, Product


class AliasInline(admin.TabularInline):
    model = CompanyAlias
    extra = 1
    fields = ["name"]


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ["name", "slug_de", "slug_en", "editorial_saved_at"]
    readonly_fields = ["editorial_saved_at"]
    search_fields = ["name", "aliases__name"]
    inlines = [AliasInline]
    filter_horizontal = ["categories", "legal_entities"]

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (
            ["slug_de", "slug_en"] if obj and obj.editorial_saved_at else []
        )

    def save_model(self, request, obj, form, change):
        # ModelAdmin's POST transaction also includes inlines and M2M saves.
        with transaction.atomic():
            if change:
                Company.objects.select_for_update().get(pk=obj.pk)
            obj.save_from_editor(request.user)


admin.site.register(Category)
admin.site.register(LegalEntity)
admin.site.register(Product)
