"""Shared item-type creation for recipes and shopping trips."""
from django.db import IntegrityError, transaction
from .models import ItemType


def resolve_item_type(name):
    """Reuse a case-insensitive catalog match or create the already-normalized name.

    The inner savepoint lets a uniqueness race roll back without poisoning an outer
    recipe/trip transaction; the winning request's item type is then reused.
    """
    existing = ItemType.objects.filter(name__iexact=name).first()
    if existing:
        return existing
    try:
        with transaction.atomic():
            return ItemType.objects.create(name=name)
    except IntegrityError:
        # Another request may have created the same variety while the form was open.
        return ItemType.objects.get(name__iexact=name)


