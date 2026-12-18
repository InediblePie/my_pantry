"""Named application routes referenced by views, templates, and reverse() calls."""
from django.urls import path
from . import addition_views, planning_views, recipe_views, views
app_name = "pantry"
urlpatterns = [
    path("", views.inventory, name="inventory"),
    # Persistent trip UUIDs reopen batch labels without long lists of package IDs in the URL.
    path("shopping-trips/", addition_views.addition_list, name="additions"),
    path("shopping-trips/add/", addition_views.addition_create, name="addition_create"),
    path("shopping-trips/<uuid:pk>/labels/", addition_views.addition_labels, name="addition_labels"),
    # Single-package/variety maintenance and explicit label selection.
    path("items/add/", views.add_items, name="add_items"),
    path("items/<int:pk>/edit/", views.edit_item, name="edit_item"),
    path("items/<int:pk>/label.png", views.label_image, name="label_image"),
    path("labels/", views.print_labels, name="print_labels"),
    path("types/", views.item_types, name="item_types"),
    path("types/add/", views.edit_type, name="add_type"),
    path("types/<int:pk>/edit/", views.edit_type, name="edit_type"),
    # Both checkout methods share audit history; mutations validate POST/CSRF in their views.
    path("checkout/", views.scan, name="scan"),
    path("checkout/by-type/", views.type_checkout, name="type_checkout"),
    path("history/", views.history, name="history"),
    path("history/<int:pk>/undo/", views.undo, name="undo"),
    # Recipe editing and planning are separate from inventory consumption.
    path("recipes/", recipe_views.recipes, name="recipes"),
    path("recipes/add/", recipe_views.recipe_edit, name="recipe_add"),
    path("recipes/<int:pk>/", recipe_views.recipe_detail, name="recipe_detail"),
    path("recipes/<int:pk>/edit/", recipe_views.recipe_edit, name="recipe_edit"),
    path("recipes/<int:pk>/delete/", recipe_views.recipe_delete, name="recipe_delete"),
    path("meal-plan/", planning_views.meal_plan, name="meal_plan"),
    path("meal-plan/add/", planning_views.meal_edit, name="meal_add"),
    path("meal-plan/<int:pk>/edit/", planning_views.meal_edit, name="meal_edit"),
    path("meal-plan/<int:pk>/delete/", planning_views.meal_delete, name="meal_delete"),
]
