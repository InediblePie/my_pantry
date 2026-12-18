"""Build weekly meal-plan pages without reserving or consuming pantry packages."""
from datetime import date, timedelta
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from .forms import MealPlanForm, WeekForm
from .models import MealPlanEntry, Recipe
from .recipes import annotate_availability, with_ingredients


def week_start(day):
    """Return the Monday containing day; all displayed weeks use this same boundary."""
    return day - timedelta(days=day.weekday())


def plan_url(day):
    """Build the named planner URL for the week containing a saved or removed meal."""
    return reverse("pantry:meal_plan") + "?week=" + week_start(day).isoformat()


@login_required
def meal_plan(request):
    """Assemble seven days of slots and one deduplicated missing-ingredient list.

    Recipes share one availability snapshot. Repeated meals reuse recipe data;
    missing types list each requiring recipe once without allocating quantities.
    """
    today = timezone.localdate()
    week_form = WeekForm(request.GET if "week" in request.GET else None, initial={"week": today})
    selected = week_form.cleaned_data["week"] if week_form.is_bound and week_form.is_valid() else today
    start = week_start(selected)
    end = start + timedelta(days=6)
    entries = list(MealPlanEntry.objects.filter(date__range=(start, end)).select_related("recipe"))
    # Load each distinct planned recipe once, even when it appears on several dates.
    recipe_ids = {entry.recipe_id for entry in entries}
    recipes = {recipe.pk: recipe for recipe in annotate_availability(
        list(with_ingredients(Recipe.objects.filter(pk__in=recipe_ids))))}
    missing = {}
    for entry in entries:
        # Replace the ORM instance with the shared instance carrying availability attributes.
        entry.recipe = recipes[entry.recipe_id]
        for row in entry.recipe.ingredient_rows:
            if row["available"]:
                continue
            ingredient = row["ingredient"]
            # Key by type ID and recipe ID: repeated meals should not duplicate shopping-list lines.
            record = missing.setdefault(ingredient.item_type_id, {"item_type": ingredient.item_type, "recipes": {}})
            record["recipes"][entry.recipe_id] = entry.recipe.name
    # Shape server-side data into seven days and explicit slots for a simple template loop.
    days = []
    for offset in range(7):
        day = start + timedelta(days=offset)
        days.append({"date": day, "is_today": day == today, "slots": [
            {"value": slot, "label": label, "entries": [entry for entry in entries if entry.date == day and entry.slot == slot]}
            for slot, label in MealPlanEntry.Slot.choices]})
    missing_rows = sorted(missing.values(), key=lambda row: row["item_type"].name.casefold())
    for row in missing_rows:
        row["recipe_names"] = sorted(row.pop("recipes").values(), key=str.casefold)
    return render(request, "pantry/meal_plan.html", {"days": days, "start": start, "end": end,
        "previous_week": start - timedelta(days=7) if start >= date(1900, 1, 8) else None,
        "next_week": start + timedelta(days=7) if start + timedelta(days=7) <= date(9998, 12, 20) else None,
        "week_form": week_form, "entry_count": len(entries), "missing": missing_rows})


@login_required
def meal_edit(request, pk=None):
    """Create or move a planned meal, preserving stored date/slot when editing.

    Query parameters prefill new entries only. Saving updates planning records,
    never pantry availability or checkout history.
    """
    entry = get_object_or_404(MealPlanEntry, pk=pk) if pk else None
    initial = {} if entry else {"date": timezone.localdate(), "slot": MealPlanEntry.Slot.DINNER}
    if not entry:
        date_form = WeekForm({"week": request.GET.get("date", timezone.localdate().isoformat())})
        if date_form.is_valid():
            initial["date"] = date_form.cleaned_data["week"]
        if request.GET.get("slot") in MealPlanEntry.Slot.values:
            initial["slot"] = request.GET["slot"]
        if request.GET.get("recipe", "").isdigit():
            initial["recipe"] = request.GET["recipe"]
    form = MealPlanForm(request.POST if request.method == "POST" else None, instance=entry, initial=initial)
    if request.method == "POST" and form.is_valid():
        entry = form.save()
        messages.success(request, "Planned meal saved. Your pantry is unchanged.")
        return redirect(plan_url(entry.date))
    return render(request, "pantry/meal_form.html", {"form": form, "entry": entry})


@login_required
def meal_delete(request, pk):
    """Confirm removal on GET and delete only the plan entry on POST."""
    entry = get_object_or_404(MealPlanEntry.objects.select_related("recipe"), pk=pk)
    if request.method == "POST":
        day = entry.date
        entry.delete()
        messages.success(request, "Planned meal removed. Your saved recipe and pantry are unchanged.")
        return redirect(plan_url(day))
    return render(request, "pantry/meal_delete.html", {"entry": entry})
