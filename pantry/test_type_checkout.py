"""Expiration-priority checkout, request replay, and mixed serial/type concurrency tests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import patch
import uuid

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import Client, TestCase, TransactionTestCase, skipUnlessDBFeature
from django.urls import reverse
from django.utils import timezone

from .forms import TypeCheckoutForm
from .models import InventoryEvent, ItemType, PantryItem
from .services import InventoryError, add_packages, checkout, checkout_by_type, undo_checkout


class TypeCheckoutTests(TestCase):
    """Cover expiration-priority selection, undo, stock choices, and replay handling."""
    def setUp(self):
        """Create isolated household and catalog fixtures shared by this test case."""
        self.rice = ItemType.objects.create(name='Brown rice')
        self.other = ItemType.objects.create(name='White rice')
        user = get_user_model().objects.create_user('type-test', password='test-password')
        self.client.force_login(user)
        self.user = user

    def take(self, token=None):
        """Run one manual checkout with a supplied or fresh request ID."""
        return checkout_by_type(self.rice.pk, token or uuid.uuid4())

    def test_earliest_known_date_wins_with_unknown_dates_last(self):
        """Verify earliest known date wins with unknown dates last."""
        unknown, later, earlier = add_packages(self.rice, None, 3)
        later.expiration_date = date(2027, 6, 1)
        later.save()
        earlier.expiration_date = date(2027, 1, 1)
        earlier.save()
        other = add_packages(self.other, date(2000, 1, 1), 1)[0]
        first, _ = self.take()
        second, _ = self.take()
        third, _ = self.take()
        self.assertEqual([first.pk, second.pk, third.pk], [earlier.pk, later.pk, unknown.pk])
        other.refresh_from_db()
        self.assertIsNone(other.checked_out_at)
        self.assertEqual(InventoryEvent.objects.count(), 3)

    def test_overdue_items_are_selected_before_future_items(self):
        """Verify overdue items are selected before future items."""
        add_packages(self.rice, timezone.localdate() + timedelta(days=30), 1)
        overdue = add_packages(self.rice, timezone.localdate() - timedelta(days=2), 1)[0]
        self.assertEqual(self.take()[0].pk, overdue.pk)

    def test_equal_dates_and_unknown_dates_use_oldest_entry_then_pk(self):
        """Verify equal dates and unknown dates use oldest entry then pk."""
        now = timezone.now()
        for expiration in (date(2027, 1, 1), None):
            first, second, third = add_packages(self.rice, expiration, 3)
            PantryItem.objects.filter(pk__in=[first.pk, second.pk]).update(created_at=now)
            PantryItem.objects.filter(pk=third.pk).update(created_at=now - timedelta(days=1))
            self.assertEqual([self.take()[0].pk for _ in range(3)], [third.pk, first.pk, second.pk])

    def test_checked_out_packages_are_excluded_and_out_of_stock_is_safe(self):
        """Verify checked out packages are excluded and out of stock is safe."""
        gone = add_packages(self.rice, date(2000, 1, 1), 1)[0]
        checkout(gone.serial)
        available = add_packages(self.rice, None, 1)[0]
        self.assertEqual(self.take()[0].pk, available.pk)
        with self.assertRaises(InventoryError):
            self.take()
        self.assertEqual(InventoryEvent.objects.count(), 2)

    def test_history_undo_and_replayed_request_after_undo(self):
        """Verify history undo and replayed request after undo."""
        item = add_packages(self.rice, None, 1)[0]
        token = uuid.uuid4()
        self.take(token)
        event = InventoryEvent.objects.get()
        self.assertEqual(event.request_id, token)
        undo_checkout(event.pk)
        restored, created = self.take(token)
        self.assertFalse(created)
        restored.refresh_from_db()
        self.assertIsNone(restored.checked_out_at)
        self.assertEqual(restored.pk, item.pk)
        self.assertEqual(InventoryEvent.objects.count(), 2)

    def test_repeated_request_does_not_take_second_package(self):
        """Verify repeated request does not take second package."""
        add_packages(self.rice, None, 2)
        token = uuid.uuid4()
        first, first_created = self.take(token)
        second, second_created = self.take(token)
        self.assertEqual(first.pk, second.pk)
        self.assertTrue(first_created)
        self.assertFalse(second_created)
        self.assertEqual(PantryItem.objects.filter(checked_out_at=None).count(), 1)
        self.assertEqual(InventoryEvent.objects.count(), 1)

    def test_history_failure_rolls_back_selected_package(self):
        """Verify history failure rolls back selected package."""
        item = add_packages(self.rice, None, 1)[0]
        with patch('pantry.services.InventoryEvent.objects.create', side_effect=RuntimeError('failure')):
            with self.assertRaises(RuntimeError):
                self.take()
        item.refresh_from_db()
        self.assertIsNone(item.checked_out_at)
        self.assertFalse(InventoryEvent.objects.exists())

    def test_form_choices_show_only_types_in_stock_with_package_counts(self):
        """Verify form choices show only types in stock with package counts."""
        add_packages(self.rice, None, 2)
        gone = add_packages(self.other, None, 1)[0]
        checkout(gone.serial)
        form = TypeCheckoutForm()
        self.assertEqual(list(form.fields['item_type'].queryset.values_list('pk', flat=True)), [self.rice.pk])
        response = self.client.get(reverse('pantry:scan'))
        self.assertContains(response, 'Brown rice (2 available)')
        self.assertContains(response, 'No label? Choose a type')
        self.assertContains(response, 'Check out package')
        self.assertNotContains(response, 'White rice (')

    def test_type_checkout_view_and_last_package_retry(self):
        """Verify type checkout view and last package retry."""
        item = add_packages(self.rice, date(2027, 1, 2), 1)[0]
        data = {'item_type': self.rice.pk, 'request_id': str(uuid.uuid4())}
        response = self.client.post(reverse('pantry:type_checkout'), data, follow=True)
        self.assertContains(response, 'expiration: 2027-01-02')
        item.refresh_from_db()
        self.assertIsNotNone(item.checked_out_at)
        retry = self.client.post(reverse('pantry:type_checkout'), data, follow=True)
        self.assertContains(retry, 'already processed')
        self.assertEqual(InventoryEvent.objects.count(), 1)

    def test_invalid_or_stale_type_and_missing_token_make_no_changes(self):
        """Verify invalid or stale type and missing token make no changes."""
        add_packages(self.rice, None, 1)
        for data in ({'item_type': self.other.pk, 'request_id': str(uuid.uuid4())},
                     {'item_type': self.rice.pk},
                     {'item_type': 99999, 'request_id': str(uuid.uuid4())}):
            response = self.client.post(reverse('pantry:type_checkout'), data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['type_form'].errors)
        self.assertFalse(InventoryEvent.objects.exists())
        self.assertEqual(PantryItem.objects.filter(checked_out_at=None).count(), 1)

    def test_type_checkout_requires_post_login_and_csrf(self):
        """Verify type checkout requires post login and csrf."""
        url = reverse('pantry:type_checkout')
        self.assertEqual(self.client.get(url).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        self.assertEqual(client.post(url, {}).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.post(url, {}).status_code, 302)


class TypeCheckoutConcurrencyTests(TransactionTestCase):
    """Verify manual and serial requests cannot corrupt package state or history."""
    def run_together(self, actions):
        """Start each action at a barrier on its own database connection and collect results."""
        barrier = Barrier(len(actions))

        def run(action):
            """Execute a racing checkout on a thread-local connection and always close that connection."""
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    return action()
                except InventoryError:
                    return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(actions)) as pool:
            futures = [pool.submit(run, action) for action in actions]
            return [future.result(timeout=20) for future in futures]

    @skipUnlessDBFeature('has_select_for_update')
    def test_two_requests_take_distinct_earliest_packages(self):
        """Verify two requests take distinct earliest packages."""
        rice = ItemType.objects.create(name='Rice')
        earliest = add_packages(rice, date(2027, 1, 1), 1)[0]
        next_item = add_packages(rice, date(2027, 2, 1), 1)[0]
        last = add_packages(rice, None, 1)[0]
        results = self.run_together([lambda: checkout_by_type(rice.pk, uuid.uuid4()) for _ in range(2)])
        self.assertCountEqual([result[0].pk for result in results], [earliest.pk, next_item.pk])
        last.refresh_from_db()
        self.assertIsNone(last.checked_out_at)
        self.assertEqual(InventoryEvent.objects.count(), 2)

    @skipUnlessDBFeature('has_select_for_update')
    def test_simultaneous_retries_take_one_package(self):
        """Verify simultaneous retries take one package."""
        rice = ItemType.objects.create(name='Rice')
        add_packages(rice, None, 2)
        token = uuid.uuid4()
        results = self.run_together([lambda: checkout_by_type(rice.pk, token) for _ in range(2)])
        self.assertCountEqual([result[1] for result in results], [True, False])
        self.assertEqual(InventoryEvent.objects.count(), 1)
        self.assertEqual(PantryItem.objects.filter(checked_out_at=None).count(), 1)

    @skipUnlessDBFeature('has_select_for_update')
    def test_type_and_serial_checkout_of_last_package_cannot_both_succeed(self):
        """Verify type and serial checkout of last package cannot both succeed."""
        rice = ItemType.objects.create(name='Rice')
        item = add_packages(rice, None, 1)[0]
        results = self.run_together([lambda: checkout_by_type(rice.pk, uuid.uuid4()), lambda: checkout(item.serial)])
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(InventoryEvent.objects.count(), 1)
