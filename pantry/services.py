"""Inventory changes and history always commit together."""
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone
from .models import InventoryEvent, ItemType, PantryAddition, PantryItem
from .catalog import resolve_item_type


class InventoryError(ValueError):
    """Expected inventory-rule failure that views can present without a server error."""
    pass


@transaction.atomic
def add_packages(item_type, expiration_date, count, addition=None):
    """Create count separate package records, optionally linked to a shopping trip.

    Each record receives its own generated serial; count is not a remaining-content
    quantity. The caller must pass a resolved item type and a count from 1 to 100.
    """
    if not 1 <= count <= 100:
        raise InventoryError("Add between 1 and 100 packages at a time.")
    return PantryItem.objects.bulk_create([
        PantryItem(item_type=item_type, expiration_date=expiration_date, addition=addition) for _ in range(count)
    ])


@transaction.atomic
def checkout(serial):
    """Lock and check out one exact serial number, returning its package.

    Whitespace/case normalization accepts scanner input. Unknown or already used
    serials raise InventoryError; package state and history commit together.
    """
    try:
        item = PantryItem.objects.select_for_update().get(serial=serial.strip().upper())
    except PantryItem.DoesNotExist:
        raise InventoryError("Serial number not found. No items were changed.") from None
    _record_checkout(item)
    return item


def _record_checkout(item, request_id=None):
    """Mark a locked package unavailable and append its checkout event.

    The caller must hold the package lock inside an atomic transaction. An optional
    unique request ID makes manual checkout retries identifiable in history.
    """
    if item.checked_out_at is not None:
        raise InventoryError("This package is already checked out. No items were changed.")
    item.checked_out_at = timezone.now()
    item.save(update_fields=["checked_out_at"])
    InventoryEvent.objects.create(item=item, action=InventoryEvent.Action.CHECKOUT, request_id=request_id)


def checkout_by_type(item_type_id, request_id):
    """Check out the earliest-expiring available package of an exact item type.

    Return (package, created), where created is false for an already processed
    request ID. Known dates sort first, then unknown dates; creation time and
    primary key break ties. Locks and a unique event request ID prevent races.
    """
    if request_id is None:
        raise InventoryError("Refresh the checkout page and try again.")
    try:
        with transaction.atomic():
            try:
                # Serialize manual checkouts of a type so each request sees the
                # remaining earliest package after previous requests commit.
                ItemType.objects.select_for_update().get(pk=item_type_id)
            except ItemType.DoesNotExist:
                raise InventoryError("Item type not found. No items were changed.") from None
            previous = InventoryEvent.objects.filter(request_id=request_id).select_related("item__item_type").first()
            if previous:
                return previous.item, False
            item = (PantryItem.objects.select_for_update().filter(item_type_id=item_type_id, checked_out_at__isnull=True)
                    .order_by(F("expiration_date").asc(nulls_last=True), "created_at", "pk").first())
            if item is None:
                raise InventoryError("No available packages of this item type. No items were changed.")
            _record_checkout(item, request_id=request_id)
            return item, True
    except IntegrityError:
        # Reusing a request ID with a different type can race on another type
        # lock. The uniqueness constraint rolls back the extra checkout.
        previous = InventoryEvent.objects.filter(request_id=request_id).select_related("item__item_type").first()
        if previous:
            return previous.item, False
        raise


@transaction.atomic
def undo_checkout(event_id):
    """Restore the package only if event_id is its current checkout.

    Reject stale history links, including checkouts already undone or followed
    by another checkout. Restoration and its audit event are one transaction.
    """
    try:
        event = InventoryEvent.objects.get(pk=event_id, action=InventoryEvent.Action.CHECKOUT)
    except InventoryEvent.DoesNotExist:
        raise InventoryError("Checkout event not found.") from None
    item = PantryItem.objects.select_for_update().get(pk=event.item_id)
    latest = item.events.first()
    if not item.checked_out_at or latest.pk != event.pk:
        raise InventoryError("This checkout is no longer current. No items were changed.")
    item.checked_out_at = None
    item.save(update_fields=["checked_out_at"])
    InventoryEvent.objects.create(item=item, action=InventoryEvent.Action.RESTORE)
    return item


@transaction.atomic
def save_addition(submission_id, name, rows):
    """Commit validated shopping-trip rows and return (addition, created).

    Blank/deleted rows are ignored. New varieties and packages share the outer
    transaction, so any failure rolls them all back. Reusing submission_id returns
    the existing trip without adding packages again.
    """
    lines = [row for row in rows if row and not row.get("DELETE")]
    if not lines or len(lines) > 50 or any(not 1 <= row.get("count", 0) <= 100 for row in lines):
        raise InventoryError("Add between 1 and 50 valid item rows, with 1–100 packages in each row.")
    if sum(row["count"] for row in lines) > 200:
        raise InventoryError("Add up to 200 packages per shopping trip.")
    # The trip UUID is a database identity, so even simultaneous retries converge on one saved trip.
    addition, created = PantryAddition.objects.get_or_create(pk=submission_id, defaults={"name": name})
    if not created:
        return addition, False
    for row in lines:
        item_type = row.get("item_type") or resolve_item_type(row["new_type_name"])
        add_packages(item_type, row.get("expiration_date"), row["count"], addition=addition)
    return addition, True
