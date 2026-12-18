"""Recipe validation, ingredient presence, weekly planning, and inventory-preservation regressions."""
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase
from django.urls import reverse

from .models import InventoryEvent, ItemType, MealPlanEntry, PantryItem, Recipe, RecipeIngredient
from .recipes import annotate_availability, with_ingredients
from .services import add_packages, checkout, undo_checkout


class RecipeAndMealTests(TestCase):
    """Exercise saved recipes, exact ingredient matching, and non-consuming meal plans."""
    def setUp(self):
        """Create isolated household and catalog fixtures shared by this test case."""
        self.user = get_user_model().objects.create_user('meal-tests', password='test-password')
        self.client.force_login(self.user)
        self.rice = ItemType.objects.create(name='Brown rice')
        self.white_rice = ItemType.objects.create(name='White rice')
        self.beans = ItemType.objects.create(name='Black beans')
        self.recipe = Recipe.objects.create(name='Rice bowls', instructions='Cook rice.\nAdd beans.')
        RecipeIngredient.objects.create(recipe=self.recipe, item_type=self.rice, amount_text='1 cup')
        RecipeIngredient.objects.create(recipe=self.recipe, item_type=self.beans)
        self.monday = date(2026, 10, 12)

    def recipe_data(self, rows, **overrides):
        """Build a recipe POST with ingredient management fields and optional header overrides."""
        data = {'name': 'Lentil soup', 'instructions': 'Simmer.', 'ingredients-TOTAL_FORMS': str(len(rows)),
                'ingredients-INITIAL_FORMS': '0', 'ingredients-MIN_NUM_FORMS': '1', 'ingredients-MAX_NUM_FORMS': '100'}
        for index, row in enumerate(rows):
            for key, value in row.items():
                data[f'ingredients-{index}-{key}'] = value
        data.update(overrides)
        return data

    def availability(self):
        """Reload this recipe and calculate current package-presence results for assertions."""
        return annotate_availability(list(with_ingredients(Recipe.objects.filter(pk=self.recipe.pk))))[0]

    def test_recipe_creation_with_inline_variety_and_amount(self):
        """Verify recipe creation with inline variety and amount."""
        response = self.client.post(reverse('pantry:recipe_add'), self.recipe_data([
            {'new_type_name': ' Red   lentils ', 'amount_text': '2 cups'}, {'item_type': self.beans.pk}]))
        recipe = Recipe.objects.get(name='Lentil soup')
        self.assertRedirects(response, reverse('pantry:recipe_detail', args=[recipe.pk]))
        self.assertEqual(list(recipe.ingredients.values_list('item_type__name', flat=True)), ['Red lentils', 'Black beans'])
        self.assertEqual(recipe.ingredients.first().amount_text, '2 cups')
        self.assertFalse(PantryItem.objects.exists())

    def test_inline_variety_reuses_existing_case_insensitive_type(self):
        """Verify inline variety reuses existing case insensitive type."""
        self.client.post(reverse('pantry:recipe_add'), self.recipe_data([{'new_type_name': ' BROWN   RICE '}]))
        recipe = Recipe.objects.get(name='Lentil soup')
        self.assertEqual(recipe.ingredients.get().item_type_id, self.rice.pk)
        self.assertEqual(ItemType.objects.count(), 3)

    def test_duplicate_or_ambiguous_ingredients_do_not_save(self):
        """Verify duplicate or ambiguous ingredients do not save."""
        cases = [
            [{'item_type': self.rice.pk}, {'new_type_name': 'brown rice'}],
            [{'item_type': self.rice.pk, 'new_type_name': 'Red lentils'}],
            [{'amount_text': 'one cup'}],
        ]
        for rows in cases:
            response = self.client.post(reverse('pantry:recipe_add'), self.recipe_data(rows))
            self.assertEqual(response.status_code, 200)
            self.assertFalse(Recipe.objects.filter(name='Lentil soup').exists())
        self.assertFalse(ItemType.objects.filter(name='Red lentils').exists())

    def test_at_least_one_ingredient_is_required(self):
        """Verify at least one ingredient is required."""
        for rows in ([], [{'item_type': self.rice.pk, 'DELETE': 'on'}], [{}]):
            response = self.client.post(reverse('pantry:recipe_add'), self.recipe_data(rows))
            self.assertEqual(response.status_code, 200)
            self.assertFalse(Recipe.objects.filter(name='Lentil soup').exists())

    def test_formset_management_and_limit_validation(self):
        """Verify formset management and limit validation."""
        response = self.client.post(reverse('pantry:recipe_add'), {'name': 'Invalid recipe'})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Recipe.objects.filter(name='Invalid recipe').exists())
        data = self.recipe_data([{'item_type': self.rice.pk}])
        data['ingredients-TOTAL_FORMS'] = '100000'
        response = self.client.post(reverse('pantry:recipe_add'), data)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Recipe.objects.filter(name='Lentil soup').exists())

    def test_edit_replaces_ingredients_and_deleted_rows_are_ignored(self):
        """Verify edit replaces ingredients and deleted rows are ignored."""
        data = self.recipe_data([{'item_type': self.white_rice.pk, 'amount_text': 'a handful'},
                                 {'item_type': self.beans.pk, 'DELETE': 'on'}], name='Simple rice')
        response = self.client.post(reverse('pantry:recipe_edit', args=[self.recipe.pk]), data)
        self.assertEqual(response.status_code, 302)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.name, 'Simple rice')
        self.assertEqual(self.recipe.ingredients.get().item_type_id, self.white_rice.pk)
        self.assertEqual(self.recipe.ingredients.get().amount_text, 'a handful')

    def test_failed_recipe_save_rolls_back_recipe_and_new_type(self):
        """Verify failed recipe save rolls back recipe and new type."""
        data = self.recipe_data([{'new_type_name': 'Red lentils'}], name='Changed title')
        with patch('pantry.recipes.RecipeIngredient.objects.bulk_create', side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):
                self.client.post(reverse('pantry:recipe_edit', args=[self.recipe.pk]), data)
        self.recipe.refresh_from_db()
        self.assertEqual(self.recipe.name, 'Rice bowls')
        self.assertEqual(self.recipe.ingredients.count(), 2)
        self.assertFalse(ItemType.objects.filter(name='Red lentils').exists())

    def test_matching_uses_exact_variety_and_active_packages(self):
        """Verify matching uses exact variety and active packages."""
        add_packages(self.white_rice, None, 2)
        beans = add_packages(self.beans, None, 2)
        result = self.availability()
        self.assertEqual(result.missing_count, 1)
        self.assertFalse(result.ingredients_present)
        brown = add_packages(self.rice, None, 1)[0]
        self.assertTrue(self.availability().ingredients_present)
        checkout(beans[0].serial)
        self.assertTrue(self.availability().ingredients_present)
        checkout(brown.serial)
        self.assertEqual(self.availability().missing_count, 1)
        undo_checkout(brown.events.first().pk)
        self.assertTrue(self.availability().ingredients_present)

    def test_recipe_pages_search_and_presence_note(self):
        """Verify recipe pages search and presence note."""
        response = self.client.get(reverse('pantry:recipe_detail', args=[self.recipe.pk]))
        self.assertContains(response, 'Presence does not guarantee sufficient amount')
        self.assertContains(response, '2 ingredient types missing')
        self.assertContains(response, 'Cook rice.<br>Add beans.')
        response = self.client.get(reverse('pantry:recipes'), {'q': 'bowls'})
        self.assertEqual(list(response.context['page']), [self.recipe])
        response = self.client.get(reverse('pantry:recipes'), {'q': 'not found'})
        self.assertContains(response, 'No matching recipes')
        self.assertEqual(self.client.get(reverse('pantry:recipe_edit', args=[self.recipe.pk])).status_code, 200)

    def test_recipe_delete_is_confirmed_and_protects_planned_meals(self):
        """Verify recipe delete is confirmed and protects planned meals."""
        url = reverse('pantry:recipe_delete', args=[self.recipe.pk])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertTrue(Recipe.objects.filter(pk=self.recipe.pk).exists())
        entry = MealPlanEntry.objects.create(recipe=self.recipe, date=self.monday, slot='dinner')
        self.client.post(url)
        self.assertTrue(Recipe.objects.filter(pk=self.recipe.pk).exists())
        entry.delete()
        self.client.post(url)
        self.assertFalse(Recipe.objects.filter(pk=self.recipe.pk).exists())
        self.assertFalse(RecipeIngredient.objects.filter(recipe_id=self.recipe.pk).exists())
        self.assertTrue(ItemType.objects.filter(pk=self.rice.pk).exists())

    def test_ingredient_type_is_protected_when_referenced_only_by_recipe(self):
        """Verify ingredient type is protected when referenced only by recipe."""
        with self.assertRaises(ProtectedError):
            self.rice.delete()

    def test_plan_create_move_and_remove_do_not_change_inventory(self):
        """Verify plan create move and remove do not change inventory."""
        items = add_packages(self.rice, None, 2)
        before = list(PantryItem.objects.values())
        add_url = reverse('pantry:meal_add')
        response = self.client.post(add_url, {'recipe': self.recipe.pk, 'date': self.monday.isoformat(), 'slot': 'dinner'})
        entry = MealPlanEntry.objects.get()
        self.assertEqual(response.status_code, 302)
        self.client.post(add_url, {'recipe': self.recipe.pk, 'date': self.monday.isoformat(), 'slot': 'dinner'})
        self.assertEqual(MealPlanEntry.objects.count(), 2)
        response = self.client.post(reverse('pantry:meal_edit', args=[entry.pk]),
            {'recipe': self.recipe.pk, 'date': '2026-10-21', 'slot': 'lunch'})
        self.assertRedirects(response, reverse('pantry:meal_plan') + '?week=2026-10-19')
        entry.refresh_from_db()
        self.assertEqual(entry.date, date(2026, 10, 21))
        self.assertEqual(entry.slot, 'lunch')
        response = self.client.get(reverse('pantry:meal_edit', args=[entry.pk]))
        self.assertEqual(response.context['form']['date'].value(), date(2026, 10, 21))
        self.assertEqual(response.context['form']['slot'].value(), 'lunch')
        remove = reverse('pantry:meal_delete', args=[entry.pk])
        self.assertEqual(self.client.get(remove).status_code, 200)
        self.assertTrue(MealPlanEntry.objects.filter(pk=entry.pk).exists())
        self.client.post(remove)
        self.assertFalse(MealPlanEntry.objects.filter(pk=entry.pk).exists())
        self.assertTrue(Recipe.objects.filter(pk=self.recipe.pk).exists())
        self.assertEqual(list(PantryItem.objects.values()), before)
        self.assertFalse(InventoryEvent.objects.exists())
        self.assertEqual(len(items), 2)

    def test_week_is_monday_to_sunday_and_excludes_adjacent_weeks(self):
        """Verify week is monday to sunday and excludes adjacent weeks."""
        MealPlanEntry.objects.create(recipe=self.recipe, date=self.monday, slot='breakfast')
        MealPlanEntry.objects.create(recipe=self.recipe, date=self.monday + timedelta(days=6), slot='dinner')
        MealPlanEntry.objects.create(recipe=self.recipe, date=self.monday + timedelta(days=7), slot='lunch')
        response = self.client.get(reverse('pantry:meal_plan'), {'week': '2026-10-17'})
        self.assertEqual(response.context['start'], self.monday)
        self.assertEqual(response.context['end'], date(2026, 10, 18))
        self.assertEqual(response.context['entry_count'], 2)
        self.assertEqual(len(response.context['days']), 7)
        self.assertEqual([s['value'] for s in response.context['days'][0]['slots']], ['breakfast', 'lunch', 'dinner'])

    def test_missing_list_combines_varieties_across_meals_and_updates(self):
        """Verify missing list combines varieties across meals and updates."""
        second = Recipe.objects.create(name='Beans on toast')
        RecipeIngredient.objects.create(recipe=second, item_type=self.beans)
        for recipe in (self.recipe, second, self.recipe):
            MealPlanEntry.objects.create(recipe=recipe, date=self.monday, slot='dinner')
        add_packages(self.rice, None, 1)
        response = self.client.get(reverse('pantry:meal_plan'), {'week': self.monday.isoformat()})
        self.assertEqual(len(response.context['missing']), 1)
        self.assertEqual(response.context['missing'][0]['item_type'], self.beans)
        self.assertEqual(response.context['missing'][0]['recipe_names'], ['Beans on toast', 'Rice bowls'])
        bean = add_packages(self.beans, None, 1)[0]
        response = self.client.get(reverse('pantry:meal_plan'), {'week': self.monday.isoformat()})
        self.assertEqual(response.context['missing'], [])
        checkout(bean.serial)
        response = self.client.get(reverse('pantry:meal_plan'), {'week': self.monday.isoformat()})
        self.assertEqual(len(response.context['missing']), 1)
        undo_checkout(bean.events.first().pk)
        response = self.client.get(reverse('pantry:meal_plan'), {'week': self.monday.isoformat()})
        self.assertEqual(response.context['missing'], [])

    def test_invalid_week_or_meal_values_show_validation_errors(self):
        """Verify invalid week or meal values show validation errors."""
        for day in ('not-a-date', '9999-12-31', '0001-01-01'):
            response = self.client.get(reverse('pantry:meal_plan'), {'week': day})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['week_form'].errors)
        for data in ({'recipe': self.recipe.pk, 'date': '2026-10-17', 'slot': 'midnight'},
                     {'recipe': self.recipe.pk, 'date': '9999-12-31', 'slot': 'dinner'},
                     {'recipe': 999999, 'date': '2026-10-17', 'slot': 'lunch'}):
            response = self.client.post(reverse('pantry:meal_add'), data)
            self.assertTrue(response.context['form'].errors)
        self.assertFalse(MealPlanEntry.objects.exists())

    def test_prefilled_plan_form_uses_recipe_date_and_slot(self):
        """Verify prefilled plan form uses recipe date and slot."""
        response = self.client.get(reverse('pantry:meal_add'), {'recipe': self.recipe.pk, 'date': '2026-10-13', 'slot': 'lunch'})
        self.assertEqual(str(response.context['form']['recipe'].value()), str(self.recipe.pk))
        self.assertEqual(response.context['form']['date'].value(), date(2026, 10, 13))
        self.assertEqual(response.context['form']['slot'].value(), 'lunch')

    def test_new_pages_require_login_and_mutations_require_csrf(self):
        """Verify new pages require login and mutations require csrf."""
        entry = MealPlanEntry.objects.create(recipe=self.recipe, date=self.monday, slot='dinner')
        urls = [reverse('pantry:recipe_add'), reverse('pantry:recipe_detail', args=[self.recipe.pk]),
                reverse('pantry:recipe_edit', args=[self.recipe.pk]), reverse('pantry:recipe_delete', args=[self.recipe.pk]),
                reverse('pantry:meal_add'), reverse('pantry:meal_edit', args=[entry.pk]),
                reverse('pantry:meal_delete', args=[entry.pk])]
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.user)
        for url in urls:
            self.assertEqual(secure.post(url, {}).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)
