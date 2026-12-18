"""Shopping-trip atomicity, retry protection, historical labels, and concurrent submission tests."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse

from .models import InventoryEvent, ItemType, PantryAddition, PantryItem
from .services import checkout, save_addition


class AdditionTests(TestCase):
    """Cover trip validation, atomic saving, replay protection, and bulk label selection."""
    def setUp(self):
        """Create isolated household and catalog fixtures shared by this test case."""
        self.user = get_user_model().objects.create_user('trip-test', password='test-password')
        self.client.force_login(self.user)
        self.rice = ItemType.objects.create(name='Brown rice')

    def data(self, rows, token=None):
        """Build a shopping-trip POST including its hidden key and formset management fields."""
        result = {'submission_id': str(token or uuid.uuid4()), 'name': 'Weekly groceries',
                  'items-TOTAL_FORMS': str(len(rows)), 'items-INITIAL_FORMS': '0',
                  'items-MIN_NUM_FORMS': '1', 'items-MAX_NUM_FORMS': '50'}
        for index, row in enumerate(rows):
            for key, value in row.items():
                result[f'items-{index}-{key}'] = value
        return result

    def test_mixed_trip_creates_packages_and_one_bulk_label_page(self):
        """Verify mixed trip creates packages and one bulk label page."""
        response = self.client.post(reverse('pantry:addition_create'), self.data([
            {'item_type': self.rice.pk, 'expiration_date': '2027-01-01', 'count': 2},
            {'new_type_name': ' Whole wheat   crackers ', 'count': 3},
            {'count': 1},
        ]))
        trip = PantryAddition.objects.get()
        self.assertRedirects(response, reverse('pantry:addition_labels', args=[trip.pk]))
        self.assertEqual(trip.items.count(), 5)
        self.assertEqual(len(set(trip.items.values_list('serial', flat=True))), 5)
        self.assertEqual(trip.items.filter(item_type=self.rice, expiration_date=date(2027, 1, 1)).count(), 2)
        self.assertEqual(trip.items.filter(item_type__name='Whole wheat crackers', expiration_date=None).count(), 3)
        self.assertContains(self.client.get(response.url), 'Print labels')
        self.assertContains(self.client.get(response.url), '5 packages')
        self.assertFalse(InventoryEvent.objects.exists())

    def test_same_type_can_have_separate_expiration_dates(self):
        """Verify same type can have separate expiration dates."""
        self.client.post(reverse('pantry:addition_create'), self.data([
            {'item_type': self.rice.pk, 'count': 1, 'expiration_date': '2027-01-01'},
            {'new_type_name': 'BROWN RICE', 'count': 1, 'expiration_date': '2027-02-01'},
        ]))
        self.assertEqual(ItemType.objects.count(), 1)
        self.assertEqual(PantryItem.objects.count(), 2)
        self.assertEqual(PantryItem.objects.values('expiration_date').distinct().count(), 2)

    def test_invalid_row_does_not_partially_save_anything(self):
        """Verify invalid row does not partially save anything."""
        cases = [
            [{'new_type_name': 'Crackers', 'count': 2}, {'item_type': self.rice.pk, 'count': 0}],
            [{'new_type_name': 'Crackers', 'count': 2}, {'item_type': self.rice.pk, 'count': 1, 'expiration_date': 'invalid'}],
            [{'new_type_name': 'Crackers', 'count': 2}, {'item_type': 999999, 'count': 1}],
            [{'new_type_name': 'Crackers', 'item_type': self.rice.pk, 'count': 1}],
            [],
        ]
        for rows in cases:
            response = self.client.post(reverse('pantry:addition_create'), self.data(rows))
            self.assertEqual(response.status_code, 200)
            self.assertFalse(PantryAddition.objects.exists())
            self.assertFalse(PantryItem.objects.exists())
            self.assertFalse(ItemType.objects.filter(name='Crackers').exists())

    def test_limits_and_missing_submission_token(self):
        """Verify limits and missing submission token."""
        rows = [{'item_type': self.rice.pk, 'count': 100} for _ in range(3)]
        self.assertEqual(self.client.post(reverse('pantry:addition_create'), self.data(rows)).status_code, 200)
        data = self.data([{'item_type': self.rice.pk, 'count': 1}])
        del data['submission_id']
        self.assertEqual(self.client.post(reverse('pantry:addition_create'), data).status_code, 200)
        data = self.data([{'item_type': self.rice.pk, 'count': 1}])
        data['items-TOTAL_FORMS'] = '100000'
        self.assertEqual(self.client.post(reverse('pantry:addition_create'), data).status_code, 200)
        self.assertFalse(PantryAddition.objects.exists())

    def test_duplicate_submission_does_not_duplicate_packages(self):
        """Verify duplicate submission does not duplicate packages."""
        data = self.data([{'item_type': self.rice.pk, 'count': 2}], token=uuid.uuid4())
        first = self.client.post(reverse('pantry:addition_create'), data)
        second = self.client.post(reverse('pantry:addition_create'), data)
        self.assertEqual(first.url, second.url)
        self.assertEqual(PantryAddition.objects.count(), 1)
        self.assertEqual(PantryItem.objects.count(), 2)

    def test_deleted_and_unused_rows_are_skipped(self):
        """Verify deleted and unused rows are skipped."""
        rows = [{'item_type': self.rice.pk, 'count': 2}, {'new_type_name': 'Deleted', 'count': 1, 'DELETE': 'on'}, {'count': 1}]
        response = self.client.post(reverse('pantry:addition_create'), self.data(rows))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(PantryItem.objects.count(), 2)
        self.assertFalse(ItemType.objects.filter(name='Deleted').exists())

    def test_failed_later_row_rolls_back_trip_types_and_packages(self):
        """Verify failed later row rolls back trip types and packages."""
        from .services import add_packages
        calls = 0

        def fail_second(*args, **kwargs):
            """Simulate failure on a later trip row to prove earlier writes also roll back."""
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError('Simulated failure')
            return add_packages(*args, **kwargs)

        with patch('pantry.services.add_packages', side_effect=fail_second):
            with self.assertRaises(RuntimeError):
                save_addition(uuid.uuid4(), 'Failure test', [
                    {'new_type_name': 'Crackers', 'count': 1}, {'new_type_name': 'Oats', 'count': 1}])
        self.assertFalse(PantryAddition.objects.exists())
        self.assertFalse(PantryItem.objects.exists())
        self.assertEqual(ItemType.objects.count(), 1)

    def test_old_single_add_is_recorded_and_historical_labels_remain_after_checkout(self):
        """Verify old single add is recorded and historical labels remain after checkout."""
        response = self.client.post(reverse('pantry:add_items'), {'item_type': self.rice.pk, 'expiration_date': '', 'count': 2})
        trip = PantryAddition.objects.get()
        self.assertEqual(trip.items.count(), 2)
        checkout(trip.items.first().serial)
        response = self.client.get(reverse('pantry:addition_labels', args=[trip.pk]))
        self.assertEqual(len(response.context['items']), 2)
        self.assertContains(self.client.get(reverse('pantry:additions')), 'View / print all labels')
        self.assertEqual(PantryAddition.objects.count(), 1)
        self.assertFalse(self.client.get(reverse('pantry:addition_create')).context['form'].is_bound)

    def test_labels_support_full_200_package_trip_without_url_length_limit(self):
        """Verify labels support full 200 package trip without url length limit."""
        trip, _ = save_addition(uuid.uuid4(), 'Large trip', [
            {'item_type': self.rice, 'count': 100}, {'item_type': self.rice, 'count': 100}])
        response = self.client.get(reverse('pantry:addition_labels', args=[trip.pk]))
        self.assertEqual(len(response.context['items']), 200)
        self.assertEqual(PantryAddition.objects.count(), 1)

    def test_addition_routes_require_login_and_csrf(self):
        """Verify addition routes require login and csrf."""
        trip, _ = save_addition(uuid.uuid4(), '', [{'item_type': self.rice, 'count': 1}])
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('pantry:addition_create'), {}).status_code, 403)
        self.client.logout()
        for url in (reverse('pantry:addition_create'), reverse('pantry:additions'), reverse('pantry:addition_labels', args=[trip.pk])):
            self.assertEqual(self.client.get(url).status_code, 302)


class AdditionConcurrencyTests(TransactionTestCase):
    """Verify repeated trip submissions commit only one set of packages."""
    @skipUnlessDBFeature('has_select_for_update')
    def test_simultaneous_retries_commit_one_trip(self):
        """Verify simultaneous retries commit one trip."""
        rice = ItemType.objects.create(name='Rice')
        token = uuid.uuid4()
        barrier = Barrier(2)

        def save():
            """Race one trip save using the shared submission ID, closing its thread-local connection."""
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                _, created = save_addition(token, 'Groceries', [{'item_type': rice, 'count': 2}])
                return created
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(save) for _ in range(2)]
            self.assertCountEqual([future.result(timeout=20) for future in futures], [True, False])
        self.assertEqual(PantryAddition.objects.count(), 1)
        self.assertEqual(PantryItem.objects.count(), 2)
