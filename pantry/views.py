"""Authenticated pantry, checkout, history, and label HTTP handlers."""
from datetime import timedelta
import uuid
from urllib.parse import urlencode
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, F, Max, Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from .forms import AddPackagesForm, ItemTypeForm, PantryItemForm, ScanForm, TypeCheckoutForm
from .labels import label_png
from .models import InventoryEvent, ItemType, PantryItem
from .services import InventoryError, checkout, checkout_by_type, save_addition, undo_checkout


@login_required
def inventory(request):
    """Show active packages with search, validated sorting, pagination, and household totals."""
    today = timezone.localdate()
    active = PantryItem.objects.filter(checked_out_at__isnull=True)
    items = active.select_related("item_type")
    query = request.GET.get("q", "").strip()[:100]
    if query:
        items = items.filter(Q(item_type__name__icontains=query) | Q(serial__icontains=query))
    sort = request.GET.get("sort", "expiration")
    if sort == "name":
        items = items.order_by("item_type__name", "serial")
    elif sort == "newest":
        items = items.order_by("-created_at", "-pk")
    else:
        sort = "expiration"
        items = items.order_by(F("expiration_date").asc(nulls_last=True), "item_type__name", "serial")
    page = Paginator(items, 30).get_page(request.GET.get("page"))
    return render(request, "pantry/inventory.html", {
        "page": page, "q": query, "sort": sort, "today": today, "soon": today + timedelta(days=7),
        "total": active.count(), "varieties": active.order_by().values("item_type").distinct().count(),
        "expiring": active.filter(expiration_date__lte=today + timedelta(days=7)).count(),
        "pagination_query": urlencode({"q": query, "sort": sort})})


@login_required
def add_items(request):
    """Handle quick entry for one variety and redirect to its saved trip labels.

    Unlike multi-row trip entry, each accepted quick-entry POST starts a fresh trip.
    """
    form = AddPackagesForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        addition, _ = save_addition(uuid.uuid4(), "", [form.cleaned_data])
        messages.success(request, f"Added {form.cleaned_data['count']} package(s). Each has a unique serial number.")
        return redirect("pantry:addition_labels", pk=addition.pk)
    return render(request, "pantry/form.html", {"form": form, "title": "Add packages", "description":
        "One entry for each bag, box, or package you bring home.", "show_type_link": True})


@login_required
def edit_item(request, pk):
    """Correct type/expiration fields while preserving serial, trip, and checkout state."""
    item = get_object_or_404(PantryItem, pk=pk)
    form = PantryItemForm(request.POST if request.method == "POST" else None, instance=item)
    if request.method == "POST" and form.is_valid():
        # Never overwrite checkout state read before a simultaneous scan.
        PantryItem.objects.filter(pk=item.pk).update(item_type=form.cleaned_data["item_type"],
            expiration_date=form.cleaned_data["expiration_date"])
        messages.success(request, "Package updated. Its serial number is unchanged.")
        return redirect("pantry:inventory")
    return render(request, "pantry/form.html", {"form": form, "title": "Edit package", "description": item.serial})


@login_required
def item_types(request):
    """List the reusable catalog with counts of currently available packages."""
    types = ItemType.objects.annotate(available=Count("packages", filter=Q(packages__checked_out_at__isnull=True)))
    return render(request, "pantry/types.html", {"types": types})


@login_required
def edit_type(request, pk=None):
    """Create or rename a variety, including a duplicate-name race fallback."""
    item_type = get_object_or_404(ItemType, pk=pk) if pk else None
    form = ItemTypeForm(request.POST if request.method == "POST" else None, instance=item_type)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                form.save()
        except IntegrityError:
            form.add_error("name", "This item type already exists.")
        else:
            messages.success(request, "Item type saved.")
            return redirect("pantry:item_types")
    return render(request, "pantry/form.html", {"form": form, "title": "Edit item type" if pk else "New item type",
        "description": "Use varieties like brown rice or white rice. No brands needed."})


@login_required
def scan(request):
    """Render both checkout options or process a serial scan using post/redirect/get."""
    form = ScanForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            item = checkout(form.cleaned_data["serial"])
        except InventoryError as error:
            messages.error(request, str(error))
        else:
            messages.success(request, f"Checked out {item.item_type.name} · {item.serial}. Undo is available in History.")
        return redirect("pantry:scan")
    return render(request, "pantry/scan.html", {"form": form, "type_form": TypeCheckoutForm()})


@login_required
@require_POST
def type_checkout(request):
    """Process a manual type checkout and report the exact package selected.

    Check request replay even when consuming the last package has made the type
    invalid in the current dropdown; a retry must not consume another package.
    """
    form = TypeCheckoutForm(request.POST)
    valid = form.is_valid()
    # A replay may arrive after the final package disappeared from the choices.
    request_id = form.cleaned_data.get("request_id")
    if request_id and InventoryEvent.objects.filter(request_id=request_id).exists():
        messages.info(request, "This checkout was already processed. No additional package was checked out.")
        return redirect("pantry:scan")
    if valid:
        try:
            item, created = checkout_by_type(form.cleaned_data["item_type"].pk, form.cleaned_data["request_id"])
        except InventoryError as error:
            messages.error(request, str(error))
        else:
            if created:
                expiration = item.expiration_date.isoformat() if item.expiration_date else "unknown"
                messages.success(request, f"Checked out {item.item_type.name} · expiration: {expiration} · {item.serial}. Undo is available in History.")
            else:
                messages.info(request, "This checkout was already processed. No additional package was checked out.")
        return redirect("pantry:scan")
    return render(request, "pantry/scan.html", {"form": ScanForm(), "type_form": form})


@login_required
def history(request):
    """Paginate audit events and offer undo only for a package's latest current checkout."""
    events = InventoryEvent.objects.select_related("item__item_type")
    page = Paginator(events, 30).get_page(request.GET.get("page"))
    # Compare against the latest event in all history, not just the displayed page.
    current = dict(InventoryEvent.objects.filter(item_id__in=[e.item_id for e in page])
        .values("item_id").annotate(latest=Max("pk")).values_list("item_id", "latest"))
    for event in page:
        event.can_undo = event.action == "checkout" and event.item.checked_out_at is not None and current[event.item_id] == event.pk
    return render(request, "pantry/history.html", {"page": page})


@login_required
@require_POST
def undo(request, pk):
    """Accept a CSRF-protected POST and delegate stale-event checks to the inventory service."""
    try:
        item = undo_checkout(pk)
    except InventoryError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, f"Restored {item.item_type.name} to your pantry.")
    return redirect("pantry:history")


@login_required
def label_image(request, pk):
    """Return one authenticated PNG label with private, uncached delivery."""
    item = get_object_or_404(PantryItem.objects.select_related("item_type"), pk=pk)
    response = HttpResponse(label_png(item), content_type="image/png")
    response["Content-Disposition"] = f'inline; filename="{item.serial}.png"'
    response["Cache-Control"] = "private, no-store"
    return response


@login_required
def print_labels(request):
    """Validate a small explicit package-ID selection and render its print preview.

    Trip-wide printing uses addition_labels instead, so its IDs need not fit in a URL.
    """
    try:
        ids = list(dict.fromkeys(int(v) for v in request.GET.getlist("id")))
    except ValueError:
        return HttpResponseBadRequest("Invalid label selection.")
    if not ids or len(ids) > 100:
        return HttpResponseBadRequest("Select between 1 and 100 packages.")
    items = PantryItem.objects.select_related("item_type").filter(pk__in=ids).order_by("pk")
    if items.count() != len(ids):
        return HttpResponseBadRequest("Some selected packages do not exist.")
    return render(request, "pantry/labels.html", {"items": items})

