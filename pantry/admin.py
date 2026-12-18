"""Maintenance screens; inventory identity and audit history remain protected."""
from django.contrib import admin
from .forms import ItemTypeForm
from .models import InventoryEvent, ItemType, MealPlanEntry, PantryAddition, PantryItem, Recipe, RecipeIngredient

admin.site.site_header = "My Pantry"
admin.site.site_title = "My Pantry"
admin.site.index_title = "Household administration"


@admin.register(ItemType)
class ItemTypeAdmin(admin.ModelAdmin):
    """Reuse household name validation in the catalog maintenance screen."""
    form = ItemTypeForm
    search_fields = ["name"]


@admin.register(PantryItem)
class PantryItemAdmin(admin.ModelAdmin):
    """Allow detail corrections while preserving package identity and retained history."""
    list_display = ["serial", "item_type", "expiration_date", "checked_out_at"]
    search_fields = ["serial", "item_type__name"]
    readonly_fields = ["serial", "created_at", "checked_out_at", "addition"]

    def has_delete_permission(self, request, obj=None):
        """Prevent deletion so retained package, event, or trip references remain intact."""
        return False


@admin.register(InventoryEvent)
class InventoryEventAdmin(admin.ModelAdmin):
    """Expose retained audit records without allowing manual creation or deletion."""
    list_display = ["item", "action", "created_at"]
    readonly_fields = ["item", "action", "created_at"]

    def has_add_permission(self, request):
        """Require creation through the application service rather than this maintenance screen."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Prevent deletion so retained package, event, or trip references remain intact."""
        return False


class IngredientInline(admin.TabularInline):
    """Edit recipe ingredient rows inside the recipe administration page."""
    model = RecipeIngredient
    extra = 1
    min_num = 1


@admin.register(Recipe)
class RecipeAdmin(admin.ModelAdmin):
    """Search recipes and maintain their ingredient requirements together."""
    search_fields = ["name"]
    inlines = [IngredientInline]


@admin.register(MealPlanEntry)
class MealPlanEntryAdmin(admin.ModelAdmin):
    """Inspect and maintain planned recipes by date or meal slot."""
    list_display = ["date", "slot", "recipe"]
    list_filter = ["slot", "date"]


@admin.register(PantryAddition)
class PantryAdditionAdmin(admin.ModelAdmin):
    """Inspect committed trips without bypassing the transaction service."""
    list_display = ["id", "name", "created_at"]
    readonly_fields = ["id", "name", "created_at"]

    def has_add_permission(self, request):
        """Require creation through the application service rather than this maintenance screen."""
        return False

    def has_delete_permission(self, request, obj=None):
        """Prevent deletion so retained package, event, or trip references remain intact."""
        return False
