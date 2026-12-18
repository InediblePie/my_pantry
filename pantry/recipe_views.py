"""Recipe library pages and validated recipe/ingredient editing workflows."""
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models.deletion import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from .forms import IngredientFormSet, RecipeForm
from .models import Recipe
from .recipes import annotate_availability, save_recipe, with_ingredients


@login_required
def recipes(request):
    """Search saved recipe names and annotate the current page with ingredient availability."""
    query = request.GET.get("q", "").strip()[:150]
    queryset = Recipe.objects.all()
    if query:
        queryset = queryset.filter(name__icontains=query)
    page = Paginator(with_ingredients(queryset), 12).get_page(request.GET.get("page"))
    annotate_availability(page.object_list)
    return render(request, "pantry/recipes.html", {"page": page, "q": query,
                                                   "pagination_query": urlencode({"q": query})})


@login_required
def recipe_detail(request, pk):
    """Show a saved recipe with exact-variety presence checks and amount notes."""
    recipe = get_object_or_404(with_ingredients(Recipe.objects.all()), pk=pk)
    annotate_availability([recipe])
    return render(request, "pantry/recipe_detail.html", {"recipe": recipe})


@login_required
def recipe_edit(request, pk=None):
    """Validate recipe fields and all ingredient rows before one atomic save.

    Both forms are validated independently so the page can show all errors together.
    No new variety is created until the service commits the whole recipe.
    """
    recipe = get_object_or_404(Recipe, pk=pk) if pk else Recipe()
    data = request.POST if request.method == "POST" else None
    form = RecipeForm(data, instance=recipe)
    initial = [{"item_type": ingredient.item_type_id, "amount_text": ingredient.amount_text}
               for ingredient in recipe.ingredients.all()] if recipe.pk else []
    ingredients = IngredientFormSet(data, initial=initial, prefix="ingredients")
    if request.method == "POST":
        form_valid = form.is_valid()
        ingredients_valid = ingredients.is_valid()
        if form_valid and ingredients_valid:
            saved = save_recipe(form.save(commit=False), ingredients.cleaned_data)
            messages.success(request, "Recipe saved.")
            return redirect("pantry:recipe_detail", pk=saved.pk)
    return render(request, "pantry/recipe_form.html", {"form": form, "ingredients": ingredients,
        "recipe": recipe, "title": "Edit recipe" if pk else "New recipe"})


@login_required
def recipe_delete(request, pk):
    """Confirm deletion, protecting recipes that are still referenced by planned meals."""
    recipe = get_object_or_404(Recipe, pk=pk)
    if request.method == "POST":
        try:
            recipe.delete()
        except ProtectedError:
            messages.error(request, "This recipe is on your meal plan. Remove its planned meals before deleting it.")
            return redirect("pantry:recipe_detail", pk=pk)
        messages.success(request, "Recipe deleted.")
        return redirect("pantry:recipes")
    return render(request, "pantry/recipe_delete.html", {"recipe": recipe})
