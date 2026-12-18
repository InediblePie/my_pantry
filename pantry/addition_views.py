"""Shopping-trip entry, history, and bulk-label pages."""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from .forms import AdditionForm, AdditionLineFormSet
from .models import PantryAddition
from .services import save_addition


@login_required
def addition_create(request):
    """Validate the trip header and rows, then redirect to existing or newly saved labels."""
    data = request.POST if request.method == "POST" else None
    form = AdditionForm(data)
    lines = AdditionLineFormSet(data, prefix="items")
    if request.method == "POST":
        form_valid = form.is_valid()
        lines_valid = lines.is_valid()
        if form_valid and lines_valid:
            addition, created = save_addition(form.cleaned_data["submission_id"], form.cleaned_data["name"], lines.cleaned_data)
            messages.success(request, "Shopping trip saved. All package labels are ready." if created else
                             "This shopping trip was already saved. Here are its existing labels.")
            return redirect("pantry:addition_labels", pk=addition.pk)
    return render(request, "pantry/addition_form.html", {"form": form, "lines": lines})


@login_required
def addition_list(request):
    """Show a stable, paginated shopping-trip history with total package counts."""
    additions = PantryAddition.objects.annotate(package_count=Count("items")).order_by("-created_at", "-pk")
    page = Paginator(additions, 20).get_page(request.GET.get("page"))
    return render(request, "pantry/additions.html", {"page": page})


@login_required
def addition_labels(request, pk):
    """Render every package label from one saved trip, including checked-out packages."""
    addition = get_object_or_404(PantryAddition, pk=pk)
    items = addition.items.select_related("item_type").order_by("pk")
    return render(request, "pantry/labels.html", {"items": items, "addition": addition})
