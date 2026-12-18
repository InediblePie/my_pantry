"""Validate household input before views call the transactional business services."""
from datetime import date
import uuid

from django import forms
from django.db.models import Count, Q
from django.forms import BaseFormSet, formset_factory

from .models import ItemType, MealPlanEntry, PantryItem, Recipe


class ItemTypeForm(forms.ModelForm):
    """Catalog editing form with normalized, case-insensitive duplicate checks."""
    class Meta:
        """Bind the editable model fields and their household-facing widgets."""
        model = ItemType
        fields = ["name"]
        labels = {"name": "Item type name"}
        widgets = {"name": forms.TextInput(attrs={"placeholder": "e.g. Brown rice", "autofocus": True})}

    def clean_name(self):
        """Normalize the name and reject case-insensitive duplicates, excluding this edited type."""
        name = " ".join(self.cleaned_data["name"].split())
        if ItemType.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("This item type already exists. Choose a different name.")
        return name


class PantryItemForm(forms.ModelForm):
    """Editable package details; identity and availability are deliberately excluded."""
    class Meta:
        """Bind the editable model fields and their household-facing widgets."""
        model = PantryItem
        fields = ["item_type", "expiration_date"]
        widgets = {"expiration_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")}
        help_texts = {"expiration_date": "Leave blank if the date is unknown."}


class AddPackagesForm(PantryItemForm):
    """Quick entry for several physical packages of a single variety."""
    count = forms.IntegerField(min_value=1, max_value=100, initial=1, label="Number of packages",
        help_text="Each package gets its own serial number and label.")


class ScanForm(forms.Form):
    """Accept the keyboard text emitted by a scanner or typed by a household member."""
    serial = forms.CharField(max_length=64, label="Scan or enter serial number", widget=forms.TextInput(attrs={
        "autofocus": True, "autocomplete": "off", "spellcheck": "false", "placeholder": "Scan a pantry label…",
        "autocapitalize": "characters"}))


class RecipeForm(forms.ModelForm):
    """Editable recipe name and instructions, separate from ingredient-row validation."""
    class Meta:
        """Bind the editable model fields and their household-facing widgets."""
        model = Recipe
        fields = ["name", "instructions"]
        widgets = {
            "name": forms.TextInput(attrs={"placeholder": "e.g. Rice and bean bowls", "autofocus": True}),
            "instructions": forms.Textarea(attrs={"rows": 7, "placeholder": "How do you make it?"}),
        }


class ItemSelectionForm(forms.Form):
    """Shared existing-or-new variety selection used by recipes and shopping trips."""
    item_type = forms.ModelChoiceField(queryset=ItemType.objects.all(), required=False, label="Existing item type")
    new_type_name = forms.CharField(max_length=100, required=False, label="Or create a new variety",
                                   widget=forms.TextInput(attrs={"placeholder": "e.g. Red lentils"}))

    def clean_new_type_name(self):
        """Normalize a proposed variety name without creating any database records."""
        return " ".join(self.cleaned_data.get("new_type_name", "").split())

    def clean(self):
        """Require exactly one selection source: an existing type or a proposed new name."""
        data = super().clean()
        selected, new = data.get("item_type"), data.get("new_type_name")
        if selected and new:
            raise forms.ValidationError("Choose an existing item type or enter a new variety, using one field only.")
        if not selected and not new:
            raise forms.ValidationError("Choose an item type or enter a new variety.")
        return data


class IngredientForm(ItemSelectionForm):
    """A recipe ingredient with optional free-text cooking amounts or preparation notes."""
    amount_text = forms.CharField(max_length=100, required=False, label="Amount / notes (optional)",
                                 widget=forms.TextInput(attrs={"placeholder": "e.g. 1 cup, rinsed"}))


class BaseIngredientFormSet(BaseFormSet):
    """Cross-row validation for the recipe's unique ingredient types."""
    def clean(self):
        """Reject repeated varieties after valid, non-deleted ingredient rows are collected."""
        if any(self.errors):
            return
        seen = set()
        for form in self.forms:
            data = form.cleaned_data
            if not data or data.get("DELETE"):
                continue
            item_type = data.get("item_type")
            name = item_type.name if item_type else data["new_type_name"]
            key = name.casefold()
            if key in seen:
                raise forms.ValidationError("List each item type once. Combine its amounts or notes in a single row.")
            seen.add(key)


# min_num requires an ingredient; max_num validates real rows and absolute_max bounds forged POST allocation.
IngredientFormSet = formset_factory(IngredientForm, formset=BaseIngredientFormSet,
    extra=1, min_num=1, validate_min=True, max_num=100, validate_max=True, absolute_max=200, can_delete=True)


class PlanDateField(forms.DateField):
    """Date field bounded to keep Monday–Sunday navigation safe."""
    def validate(self, value):
        """Keep dates within a range that safely supports week navigation and date arithmetic."""
        super().validate(value)
        if value is not None and not date(1900, 1, 1) <= value <= date(9998, 12, 20):
            raise forms.ValidationError("Choose a date between 1900-01-01 and 9998-12-20.")


class WeekForm(forms.Form):
    """Choose the week containing a household-local date."""
    week = PlanDateField(label="Week containing", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))


class MealPlanForm(forms.ModelForm):
    """Choose a recipe, day, and meal slot without modifying inventory."""
    date = PlanDateField(widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    class Meta:
        """Bind the editable model fields and their household-facing widgets."""
        model = MealPlanEntry
        fields = ["recipe", "date", "slot"]
        labels = {"slot": "Meal"}


class AdditionForm(forms.Form):
    """Shopping-trip header with a hidden unique submission key for safe retries."""
    submission_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    name = forms.CharField(max_length=100, required=False, label="Trip name (optional)",
                           widget=forms.TextInput(attrs={"placeholder": "e.g. Weekly grocery run"}))


class AdditionLineForm(ItemSelectionForm):
    """One variety/date group that creates count separate physical package records."""
    expiration_date = forms.DateField(required=False, label="Expiration date (optional)",
        widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    count = forms.IntegerField(min_value=1, max_value=100, initial=1, label="Packages")

    def has_changed(self):
        # Blank extra rows should remain empty even when a browser omits their
        # initial count or normalizes an empty date field.
        """Treat untouched extra rows as blank despite their default package count.

        A date, variety, changed count, or deletion flag still causes normal validation.
        """
        if self.is_bound and not any(self.data.get(self.add_prefix(field), "")
                                     for field in ("item_type", "new_type_name", "expiration_date")):
            count = self.data.get(self.add_prefix("count"), "")
            if count in ("", "1", 1) and not self.data.get(self.add_prefix("DELETE")):
                return False
        return super().has_changed()


class BaseAdditionFormSet(BaseFormSet):
    """Apply the trip-wide package limit across otherwise valid entry rows."""
    def clean(self):
        """Enforce the trip-wide package limit after individual rows pass validation."""
        if any(self.errors):
            return
        total = sum(form.cleaned_data.get("count", 0) for form in self.forms
                    if form.cleaned_data and not form.cleaned_data.get("DELETE"))
        if total > 200:
            raise forms.ValidationError("Add up to 200 packages per shopping trip. Split larger trips into separate batches.")


# Row limits and the formset-wide package limit complement per-row count validation.
AdditionLineFormSet = formset_factory(AdditionLineForm, formset=BaseAdditionFormSet,
    extra=2, min_num=1, validate_min=True, max_num=50, validate_max=True, absolute_max=100, can_delete=True)


class AvailableItemTypeChoice(forms.ModelChoiceField):
    """Dropdown option labels that expose the active-package count."""
    def label_from_instance(self, obj):
        """Include the annotated active-package count in each item-type option."""
        return f"{obj.name} ({obj.available} available)"


class TypeCheckoutForm(forms.Form):
    """Manual checkout selection with a unique request key and fresh in-stock choices."""
    request_id = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)
    item_type = AvailableItemTypeChoice(queryset=ItemType.objects.none(), label="Item type",
        empty_label="Choose an item type…",
        error_messages={"invalid_choice": "This item type has no available packages. Choose another type."})

    def __init__(self, *args, **kwargs):
        """Refresh in-stock choices for this request instead of caching stock at import time."""
        super().__init__(*args, **kwargs)
        self.fields["item_type"].queryset = (ItemType.objects.annotate(
            available=Count("packages", filter=Q(packages__checked_out_at__isnull=True)))
            .filter(available__gt=0).order_by("name"))
