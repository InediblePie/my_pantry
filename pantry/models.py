"""Database records and constraints for packages, audit history, recipes, and meal plans."""
import uuid
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models.functions import Lower


def generate_serial():
    """Generate the printable package identifier; the database enforces uniqueness."""
    return "P" + uuid.uuid4().hex[:16].upper()


class ItemType(models.Model):
    """Reusable catalog entry for an ingredient variety, independent of physical packages."""
    name = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["name"]
        constraints = [models.UniqueConstraint(Lower("name"), name="item_type_name_case_insensitive")]

    def clean(self):
        """Normalize internal whitespace and reject an empty catalog name."""
        self.name = " ".join(self.name.split())
        if not self.name:
            raise ValidationError({"name": "Enter an item type name."})

    def __str__(self):
        """Use the variety name in dropdowns and administration screens."""
        return self.name


class PantryAddition(models.Model):
    """One committed shopping trip; its UUID also protects against repeated submissions."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["-created_at", "-pk"]

    def __str__(self):
        """Display the optional trip name, falling back to a generic shopping-trip label."""
        return self.name or "Shopping trip"


class PantryItem(models.Model):
    """One physical package; null checked_out_at means it is currently available."""
    # Nullable for inventory predating shopping trips; PROTECT preserves committed trip history.
    addition = models.ForeignKey(PantryAddition, null=True, blank=True, on_delete=models.PROTECT, related_name="items")
    item_type = models.ForeignKey(ItemType, on_delete=models.PROTECT, related_name="packages")
    serial = models.CharField(max_length=17, unique=True, default=generate_serial, editable=False)
    expiration_date = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    # Keep the package row after checkout so audit events, reprints, and undo retain its identity.
    checked_out_at = models.DateTimeField(null=True, blank=True, editable=False, db_index=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["-created_at", "-pk"]

    def save(self, *args, **kwargs):
        """Reject serial changes on instance saves before delegating to Django.

        Serials are immutable identities. QuerySet.update bypasses this hook, so callers
        must never use that API to rewrite serials.
        """
        if self.pk and type(self).objects.filter(pk=self.pk).exclude(serial=self.serial).exists():
            raise ValidationError("An item's serial number cannot be changed.")
        super().save(*args, **kwargs)

    def __str__(self):
        """Identify a specific physical package by its variety and serial."""
        return f"{self.item_type} · {self.serial}"


class InventoryEvent(models.Model):
    """Retained checkout/restore audit entry, with optional unique manual-request identity."""
    class Action(models.TextChoices):
        """Allowed inventory transitions stored in the audit log."""
        CHECKOUT = "checkout", "Checked out"
        RESTORE = "restore", "Restored"
    item = models.ForeignKey(PantryItem, on_delete=models.PROTECT, related_name="events")
    action = models.CharField(max_length=10, choices=Action.choices)
    # Null for serial checkout/restore; non-null UUIDs identify one manual checkout submission.
    request_id = models.UUIDField(null=True, blank=True, unique=True, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["-pk"]
        constraints = [models.CheckConstraint(condition=models.Q(action__in=["checkout", "restore"]),
            name="valid_inventory_event_action")]


class Recipe(models.Model):
    """Saved meal instructions; ingredient requirements live in related rows."""
    name = models.CharField(max_length=150)
    instructions = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["name", "pk"]

    def __str__(self):
        """Use the saved recipe name in selectors and administration screens."""
        return self.name


class RecipeIngredient(models.Model):
    """One exact item-type requirement; amount_text is a note, not measured inventory."""
    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="ingredients")
    item_type = models.ForeignKey(ItemType, on_delete=models.PROTECT, related_name="recipe_ingredients")
    # Cooking notes are intentionally not numeric stock balances or package reservations.
    amount_text = models.CharField(max_length=100, blank=True)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["pk"]
        constraints = [models.UniqueConstraint(fields=["recipe", "item_type"], name="recipe_item_type_unique")]

    def __str__(self):
        """Describe which item type belongs to which recipe."""
        return f"{self.recipe}: {self.item_type}"


class MealPlanEntry(models.Model):
    """One recipe assigned to a date and slot; multiple entries may share a slot."""
    class Slot(models.TextChoices):
        """Supported meal slots; entries in a slot are not required to be unique."""
        BREAKFAST = "breakfast", "Breakfast"
        LUNCH = "lunch", "Lunch"
        DINNER = "dinner", "Dinner"

    recipe = models.ForeignKey(Recipe, on_delete=models.PROTECT, related_name="meal_entries")
    date = models.DateField(db_index=True)
    slot = models.CharField(max_length=10, choices=Slot.choices, default=Slot.DINNER)

    class Meta:
        """Configure model ordering/constraints."""
        ordering = ["date", "slot", "pk"]
        constraints = [models.CheckConstraint(condition=models.Q(slot__in=["breakfast", "lunch", "dinner"]),
                                               name="valid_meal_slot")]

    def __str__(self):
        """Describe the planned date, human-readable meal slot, and recipe."""
        return f"{self.date} {self.get_slot_display()}: {self.recipe}"
