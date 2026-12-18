"""Recipe saving and presence-based ingredient matching."""
from django.db import transaction
from django.db.models import Prefetch
from .models import PantryItem, Recipe, RecipeIngredient
from .catalog import resolve_item_type


def with_ingredients(queryset):
    """Prefetch ingredient rows and their item types to avoid per-row database queries."""
    return queryset.prefetch_related(Prefetch("ingredients", queryset=RecipeIngredient.objects.select_related("item_type")))


def annotate_availability(recipes):
    """Attach ingredient_rows, missing_count, and ingredients_present to each recipe.

    Use one snapshot of active type IDs for the collection and return that same
    collection. Presence means at least one package, not enough contents or servings.
    """
    available = set(PantryItem.objects.filter(checked_out_at__isnull=True)
                    .order_by().values_list("item_type_id", flat=True).distinct())
    for recipe in recipes:
        recipe.ingredient_rows = [{"ingredient": ingredient, "available": ingredient.item_type_id in available}
                                  for ingredient in recipe.ingredients.all()]
        recipe.missing_count = sum(not row["available"] for row in recipe.ingredient_rows)
        recipe.ingredients_present = bool(recipe.ingredient_rows) and recipe.missing_count == 0
    return recipes


@transaction.atomic
def save_recipe(recipe, rows):
    """Replace a validated recipe's ingredients in the same transaction as its fields.

    Resolve new varieties only during saving. A failed ingredient insert restores
    the previous recipe, its old ingredient rows, and any newly created types.
    """
    if recipe.pk:
        Recipe.objects.select_for_update().get(pk=recipe.pk)
    recipe.save()
    ingredients = []
    for row in rows:
        if not row or row.get("DELETE"):
            continue
        item_type = row.get("item_type") or resolve_item_type(row["new_type_name"])
        ingredients.append(RecipeIngredient(recipe=recipe, item_type=item_type, amount_text=row.get("amount_text", "")))
    recipe.ingredients.all().delete()
    RecipeIngredient.objects.bulk_create(ingredients)
    return recipe
