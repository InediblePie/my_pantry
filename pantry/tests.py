"""Core inventory integrity, labels, checkout/undo, and PostgreSQL locking regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from io import BytesIO
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.db.models.deletion import ProtectedError
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from .forms import ItemTypeForm
from .labels import label_png
from .models import InventoryEvent, ItemType, PantryItem
from .services import InventoryError, add_packages, checkout, undo_checkout


class InventoryTests(TestCase):
    """Exercise inventory rules and the household HTTP workflows against isolated fixtures."""
    def setUp(self):
        """Create isolated household and catalog fixtures shared by this test case."""
        self.rice = ItemType.objects.create(name='Brown rice')
        self.user = get_user_model().objects.create_user('household', password='test-password')
        self.client.force_login(self.user)

    def test_bulk_add_creates_distinct_packages_with_unknown_dates(self):
        """Verify bulk add creates distinct packages with unknown dates."""
        items = add_packages(self.rice, None, 2)
        self.assertEqual(len({item.serial for item in items}), 2)
        self.assertEqual(PantryItem.objects.filter(expiration_date=None).count(), 2)
        self.assertFalse(InventoryEvent.objects.exists())

    def test_bulk_add_rejects_invalid_count(self):
        """Verify bulk add rejects invalid count."""
        for count in (0, 101):
            with self.assertRaises(InventoryError):
                add_packages(self.rice, None, count)
        self.assertFalse(PantryItem.objects.exists())

    def test_duplicate_type_names_are_rejected_and_whitespace_normalized(self):
        """Verify duplicate type names are rejected and whitespace normalized."""
        form = ItemTypeForm(data={'name': ' brown    rice '})
        self.assertFalse(form.is_valid())
        form = ItemTypeForm(data={'name': ' White    rice '})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.save().name, 'White rice')
        with self.assertRaises(IntegrityError), transaction.atomic():
            ItemType.objects.create(name='BROWN RICE')

    def test_referenced_types_cannot_be_deleted(self):
        """Verify referenced types cannot be deleted."""
        add_packages(self.rice, None, 1)
        with self.assertRaises(ProtectedError):
            self.rice.delete()

    def test_serial_is_unique_and_immutable(self):
        """Verify serial is unique and immutable."""
        first, second = add_packages(self.rice, None, 2)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PantryItem.objects.create(item_type=self.rice, serial=first.serial)
        second.serial = first.serial
        with self.assertRaises(ValidationError):
            second.save()

    def test_checkout_is_specific_and_duplicate_safe(self):
        """Verify checkout is specific and duplicate safe."""
        first, second = add_packages(self.rice, None, 2)
        checkout(f' {first.serial.lower()}\r\n')
        first.refresh_from_db()
        second.refresh_from_db()
        self.assertIsNotNone(first.checked_out_at)
        self.assertIsNone(second.checked_out_at)
        with self.assertRaises(InventoryError):
            checkout(first.serial)
        self.assertEqual(InventoryEvent.objects.count(), 1)

    def test_unknown_scan_changes_nothing(self):
        """Verify unknown scan changes nothing."""
        item = add_packages(self.rice, None, 1)[0]
        with self.assertRaises(InventoryError):
            checkout('unknown')
        item.refresh_from_db()
        self.assertIsNone(item.checked_out_at)
        self.assertFalse(InventoryEvent.objects.exists())

    def test_undo_and_stale_undo(self):
        """Verify undo and stale undo."""
        item = add_packages(self.rice, None, 1)[0]
        checkout(item.serial)
        original = item.events.first()
        undo_checkout(original.pk)
        item.refresh_from_db()
        self.assertIsNone(item.checked_out_at)
        with self.assertRaises(InventoryError):
            undo_checkout(original.pk)
        checkout(item.serial)
        with self.assertRaises(InventoryError):
            undo_checkout(original.pk)
        item.refresh_from_db()
        self.assertIsNotNone(item.checked_out_at)
        self.assertEqual(list(item.events.values_list('action', flat=True)), ['checkout', 'restore', 'checkout'])

    def test_checkout_rolls_back_when_history_fails(self):
        """Verify checkout rolls back when history fails."""
        item = add_packages(self.rice, None, 1)[0]
        with patch('pantry.services.InventoryEvent.objects.create', side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):
                checkout(item.serial)
        item.refresh_from_db()
        self.assertIsNone(item.checked_out_at)

    def test_undo_rolls_back_when_history_fails(self):
        """Verify undo rolls back when history fails."""
        item = add_packages(self.rice, None, 1)[0]
        checkout(item.serial)
        event = item.events.first()
        with patch('pantry.services.InventoryEvent.objects.create', side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):
                undo_checkout(event.pk)
        item.refresh_from_db()
        self.assertIsNotNone(item.checked_out_at)
        self.assertEqual(item.events.count(), 1)

    def test_inventory_sort_and_search_only_show_active_items(self):
        """Verify inventory sort and search only show active items."""
        unknown, later, sooner, gone = add_packages(self.rice, None, 4)
        later.expiration_date = timezone.localdate() + timedelta(days=30)
        later.save()
        sooner.expiration_date = timezone.localdate() + timedelta(days=2)
        sooner.save()
        checkout(gone.serial)
        response = self.client.get(reverse('pantry:inventory'))
        self.assertEqual(list(response.context['page']), [sooner, later, unknown])
        self.assertEqual(response.context['total'], 3)
        self.assertEqual(response.context['varieties'], 1)
        self.assertEqual(response.context['expiring'], 1)
        response = self.client.get(reverse('pantry:inventory'), {'q': later.serial})
        self.assertEqual(list(response.context['page']), [later])

    def test_add_edit_and_reprint_workflow(self):
        """Verify add edit and reprint workflow."""
        response = self.client.post(reverse('pantry:add_items'), {'item_type': self.rice.pk, 'expiration_date': '', 'count': 2})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PantryItem.objects.count(), 2)
        self.assertContains(self.client.get(response.url), 'Print labels')
        item = PantryItem.objects.first()
        serial = item.serial
        checkout(serial)
        self.client.post(reverse('pantry:edit_item', args=[item.pk]), {'item_type': self.rice.pk, 'expiration_date': '2027-01-01'})
        item.refresh_from_db()
        self.assertEqual(item.serial, serial)
        self.assertEqual(item.expiration_date, date(2027, 1, 1))
        self.assertIsNotNone(item.checked_out_at)
        label = self.client.get(reverse('pantry:label_image', args=[item.pk]))
        self.assertEqual(label['Content-Type'], 'image/png')
        self.assertEqual(Image.open(BytesIO(label.content)).size, (812, 1218))

    def test_label_handles_long_names_and_unknown_date(self):
        """Verify label handles long names and unknown date."""
        self.rice.name = 'W' * 100
        self.rice.save()
        item = add_packages(self.rice, None, 1)[0]
        result = Image.open(BytesIO(label_png(item)))
        self.assertEqual(result.size, (812, 1218))
        self.assertAlmostEqual(result.info['dpi'][0], 203, places=0)

    def test_invalid_label_selections_are_rejected(self):
        """Verify invalid label selections are rejected."""
        for selection in ('', '?id=invalid', '?id=999'):
            self.assertEqual(self.client.get(reverse('pantry:print_labels') + selection).status_code, 400)

    def test_history_offers_only_current_undo(self):
        """Verify history offers only current undo."""
        item = add_packages(self.rice, None, 1)[0]
        checkout(item.serial)
        original = item.events.first()
        undo_checkout(original.pk)
        checkout(item.serial)
        response = self.client.get(reverse('pantry:history'))
        self.assertEqual(sum(event.can_undo for event in response.context['page']), 1)
        self.assertTrue(response.context['page'][0].can_undo)
        response = self.client.post(reverse('pantry:undo', args=[original.pk]))
        self.assertEqual(response.status_code, 302)
        item.refresh_from_db()
        self.assertIsNotNone(item.checked_out_at)

    def test_checkout_view_redirects_to_fresh_scan_input(self):
        """Verify checkout view redirects to fresh scan input."""
        item = add_packages(self.rice, None, 1)[0]
        response = self.client.post(reverse('pantry:scan'), {'serial': item.serial}, follow=True)
        self.assertContains(response, 'Checked out Brown rice')
        self.assertIsNone(response.context['form']['serial'].value())

    def test_get_requests_cannot_mutate_checkout_or_undo(self):
        """Verify get requests cannot mutate checkout or undo."""
        item = add_packages(self.rice, None, 1)[0]
        self.client.get(reverse('pantry:scan'), {'serial': item.serial})
        item.refresh_from_db()
        self.assertIsNone(item.checked_out_at)
        checkout(item.serial)
        self.assertEqual(self.client.get(reverse('pantry:undo', args=[item.events.first().pk])).status_code, 405)

    def test_all_household_pages_require_login(self):
        """Verify all household pages require login."""
        item = add_packages(self.rice, None, 1)[0]
        self.client.logout()
        for name, args in [('inventory', []), ('item_types', []), ('add_type', []), ('add_items', []),
                           ('scan', []), ('history', []), ('recipes', []), ('meal_plan', []),
                           ('label_image', [item.pk]), ('print_labels', [])]:
            self.assertEqual(self.client.get(reverse(f'pantry:{name}', args=args)).status_code, 302)

    def test_mutations_require_csrf(self):
        """Verify mutations require csrf."""
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('pantry:add_type'), {'name': 'Crackers'}).status_code, 403)
        self.assertEqual(client.post(reverse('pantry:scan'), {'serial': 'anything'}).status_code, 403)


class ConcurrencyTests(TransactionTestCase):
    """Use real transactions to verify serial checkout locking on PostgreSQL."""
    @skipUnlessDBFeature('has_select_for_update')
    def test_simultaneous_scans_checkout_only_once(self):
        """Verify simultaneous scans checkout only once."""
        rice = ItemType.objects.create(name='Rice')
        item = add_packages(rice, None, 1)[0]
        barrier = Barrier(2)

        def scan():
            """Race a serial checkout after the barrier and distinguish success from duplicate rejection."""
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    checkout(item.serial)
                    return 'checked_out'
                except InventoryError:
                    return 'already_out'
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [executor.submit(scan) for _ in range(2)]
            self.assertCountEqual([future.result(timeout=20) for future in futures], ['checked_out', 'already_out'])
        self.assertEqual(InventoryEvent.objects.count(), 1)
        self.assertIsNotNone(PantryItem.objects.get(pk=item.pk).checked_out_at)
