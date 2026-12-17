import base64
import datetime
import io
import shutil
import tempfile

from PIL import Image
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from journaluser.models import BulletJournalUser
from .models import Assignments, Bullet, Habit, HabitCheck, PageImage, ReflectionPost
from .views import add_months, first_of_month

TEMP_MEDIA = tempfile.mkdtemp(prefix='bujo-test-')


def png_bytes(size=(40, 30), color=(200, 30, 30)):
    buf = io.BytesIO()
    Image.new('RGB', size, color).save(buf, format='PNG')
    return buf.getvalue()


class ParseTests(TestCase):
    def test_default_is_task(self):
        self.assertEqual(Bullet.parse('Buy milk'), ('Buy milk', 'task', ''))

    def test_prefixes(self):
        self.assertEqual(Bullet.parse('- felt tired'), ('felt tired', 'note', ''))
        self.assertEqual(Bullet.parse('o Dentist 3pm'), ('Dentist 3pm', 'event', ''))
        self.assertEqual(Bullet.parse('* Essay draft'), ('Essay draft', 'task', 'priority'))
        self.assertEqual(Bullet.parse('! - App idea'), ('App idea', 'note', 'inspiration'))
        self.assertEqual(Bullet.parse('* o Exam'), ('Exam', 'event', 'priority'))

    def test_form_choice_used_without_prefix_and_bad_values_ignored(self):
        self.assertEqual(Bullet.parse('Party', kind='event'), ('Party', 'event', ''))
        self.assertEqual(Bullet.parse('x', kind='bogus', signifier='bogus'), ('x', 'task', ''))

    def test_words_starting_with_o_are_not_events(self):
        self.assertEqual(Bullet.parse('order pizza')[1], 'task')

    def test_glyphs(self):
        self.assertEqual(Bullet(kind='task', status='open').glyph, '•')
        self.assertEqual(Bullet(kind='task', status='done').glyph, '×')
        self.assertEqual(Bullet(kind='task', status='migrated').glyph, '>')
        self.assertEqual(Bullet(kind='task', status='scheduled').glyph, '<')
        self.assertEqual(Bullet(kind='event').glyph, '○')
        self.assertEqual(Bullet(kind='note').glyph, '–')


class JournalTestCase(TestCase):
    def setUp(self):
        self.user = BulletJournalUser.objects.create_user('ana', password='pw-123456!')
        self.other = BulletJournalUser.objects.create_user('ben', password='pw-123456!')
        self.client.login(username='ana', password='pw-123456!')
        self.today = timezone.localdate()
        self.month = first_of_month(self.today)

    def add(self, text, **where):
        data = {'text': text}
        if 'log_date' in where:
            data['log_date'] = where['log_date'].isoformat()
        if 'log_month' in where:
            data['log_month'] = where['log_month'].strftime('%Y-%m')
        return self.client.post(reverse('bullet_add'), data)

    def act(self, bullet, action, **data):
        return self.client.post(reverse('bullet_action', args=[bullet.id, action]), data)


class PageTests(JournalTestCase):
    def test_every_journal_page_renders(self):
        Bullet.objects.create(user=self.user, text='hello', log_date=self.today)
        Habit.objects.create(user=self.user, name='Read', month=self.month)
        a = Assignments.objects.create(title='Essay', assignment_type='New', user_created=self.user)
        urls = [reverse('journal'), reverse('journal_index'), reverse('future_log'), reverse('this_month'),
                reverse('monthly_log', args=[2026, 2]), reverse('daily_log', args=[2024, 2, 29]),
                reverse('assignments'), reverse('reflections'), reverse('this_trackers'),
                reverse('add_assignment'), reverse('add_reflection'), reverse('assignment_detail', args=[a.id])]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 200)

    def test_impossible_dates_404(self):
        self.assertEqual(self.client.get('/journal/day/2023/2/30/').status_code, 404)
        self.assertEqual(self.client.get('/journal/month/2023/13/').status_code, 404)

    def test_time_zone_cookie_sets_today(self):
        # The browser stores the zone percent-encoded, e.g. 'Pacific%2FKiritimati' (UTC+14).
        from unittest import mock
        late_utc = datetime.datetime(2026, 12, 17, 13, 0, tzinfo=datetime.timezone.utc)  # already the 18th there
        self.client.cookies['tz'] = 'Pacific%2FKiritimati'
        with mock.patch('django.utils.timezone.now', return_value=late_utc):
            self.assertContains(self.client.get(reverse('journal')), '18 December 2026')
        self.client.cookies['tz'] = 'Not%2FAZone'
        with mock.patch('django.utils.timezone.now', return_value=late_utc):
            self.assertContains(self.client.get(reverse('journal')), '17 December 2026')  # falls back to UTC

    def test_login_required(self):
        self.client.logout()
        response = self.client.get(reverse('journal'))
        self.assertRedirects(response, '/login/?next=/journal/', fetch_redirect_response=False)


class RapidLogTests(JournalTestCase):
    def test_add_to_daily_log_and_show(self):
        self.add('* o Exam at 9', log_date=self.today)
        b = Bullet.objects.get()
        self.assertEqual((b.text, b.kind, b.signifier, b.log_date), ('Exam at 9', 'event', 'priority', self.today))
        self.assertContains(self.client.get(reverse('journal')), 'Exam at 9')

    def test_empty_or_pageless_entries_ignored(self):
        self.add('   ', log_date=self.today)
        self.add('no page')
        self.assertFalse(Bullet.objects.exists())

    def test_next_must_be_local(self):
        r = self.client.post(reverse('bullet_add'), {'text': 'x', 'log_date': self.today.isoformat(),
                                                     'next': 'https://evil.example/'})
        self.assertEqual(r['Location'], reverse('journal'))
        r = self.client.post(reverse('bullet_add'), {'text': 'y', 'log_date': self.today.isoformat(),
                                                     'next': '/journal/future/'})
        self.assertEqual(r['Location'], '/journal/future/')


class BulletActionTests(JournalTestCase):
    def test_done_toggles(self):
        b = Bullet.objects.create(user=self.user, text='t', log_date=self.today)
        self.act(b, 'done'); b.refresh_from_db(); self.assertEqual(b.status, 'done')
        self.act(b, 'done'); b.refresh_from_db(); self.assertEqual(b.status, 'open')

    def test_notes_cannot_be_done(self):
        b = Bullet.objects.create(user=self.user, text='n', kind='note', log_date=self.today)
        self.act(b, 'done'); b.refresh_from_db()
        self.assertEqual(b.status, 'open')

    def test_migrate_rewrites_onto_today(self):
        yesterday = self.today - datetime.timedelta(days=1)
        b = Bullet.objects.create(user=self.user, text='carry me', signifier='priority', log_date=yesterday)
        page = self.client.get(reverse('journal'))
        self.assertContains(page, 'Migration')
        self.act(b, 'migrate')
        b.refresh_from_db()
        self.assertEqual(b.status, 'migrated')
        new = Bullet.objects.exclude(id=b.id).get()
        self.assertEqual((new.text, new.log_date, new.status, new.signifier), ('carry me', self.today, 'open', 'priority'))
        self.assertNotContains(self.client.get(reverse('journal')), 'Migration ·')

    def test_schedule_to_future_month(self):
        b = Bullet.objects.create(user=self.user, text='book flights', log_date=self.today)
        target = add_months(self.month, 2)
        self.act(b, 'schedule', month=target.strftime('%Y-%m'))
        b.refresh_from_db()
        self.assertEqual(b.status, 'scheduled')
        self.assertEqual(Bullet.objects.get(log_month=target).text, 'book flights')
        self.assertContains(self.client.get(reverse('future_log')), 'book flights')

    def test_schedule_to_this_month_counts_as_migrated(self):
        b = Bullet.objects.create(user=self.user, text='x', log_date=self.today - datetime.timedelta(days=3))
        self.act(b, 'schedule', month=self.month.strftime('%Y-%m'))
        b.refresh_from_db()
        self.assertEqual(b.status, 'migrated')

    def test_closed_tasks_cannot_be_migrated_twice(self):
        b = Bullet.objects.create(user=self.user, text='x', status='done', log_date=self.today)
        self.act(b, 'migrate')
        self.assertEqual(Bullet.objects.count(), 1)

    def test_cancel_priority_delete(self):
        b = Bullet.objects.create(user=self.user, text='x', log_date=self.today)
        self.act(b, 'cancel'); b.refresh_from_db(); self.assertEqual(b.status, 'cancelled')
        self.act(b, 'priority'); b.refresh_from_db(); self.assertEqual(b.signifier, 'priority')
        self.act(b, 'inspiration'); b.refresh_from_db(); self.assertEqual(b.signifier, 'inspiration')
        self.act(b, 'delete'); self.assertFalse(Bullet.objects.exists())

    def test_unknown_action_404(self):
        b = Bullet.objects.create(user=self.user, text='x', log_date=self.today)
        self.assertEqual(self.act(b, 'explode').status_code, 404)

    def test_cannot_touch_other_users_bullets(self):
        b = Bullet.objects.create(user=self.other, text='private', log_date=self.today)
        for action in ('done', 'delete', 'migrate', 'cancel'):
            self.assertEqual(self.act(b, action).status_code, 404)
        self.assertNotContains(self.client.get(reverse('journal')), 'private')

    def test_monthly_migration_panel(self):
        last = add_months(self.month, -1)
        Bullet.objects.create(user=self.user, text='old monthly', log_month=last)
        self.assertContains(self.client.get(reverse('this_month')), 'Monthly migration')

    def test_events_show_on_monthly_calendar(self):
        Bullet.objects.create(user=self.user, text='Concert', kind='event', log_date=self.today)
        self.assertContains(self.client.get(reverse('this_month')), 'Concert')


@override_settings(PRIVATE_MEDIA_ROOT=TEMP_MEDIA)
class ImageTests(JournalTestCase):
    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TEMP_MEDIA, ignore_errors=True)

    def upload(self, data, name='p.png'):
        return self.client.post(reverse('photo_add'), {
            'image': SimpleUploadedFile(name, data, content_type='image/png'),
            'log_date': self.today.isoformat(), 'caption': 'Beach'})

    def test_upload_photo_and_only_owner_can_view(self):
        self.upload(png_bytes())
        img = PageImage.objects.get()
        self.assertEqual((img.kind, img.caption, img.log_date), ('photo', 'Beach', self.today))
        self.assertFalse(img.image.name.endswith('p.png'))  # random name
        r = self.client.get(reverse('image_file', args=[img.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'image/jpeg')
        self.client.logout(); self.client.login(username='ben', password='pw-123456!')
        self.assertEqual(self.client.get(reverse('image_file', args=[img.id])).status_code, 404)
        self.assertEqual(self.client.post(reverse('image_delete', args=[img.id])).status_code, 404)

    def test_big_photos_are_shrunk(self):
        self.upload(png_bytes(size=(3000, 1500)))
        img = PageImage.objects.get()
        with Image.open(img.image.path) as im:
            self.assertEqual(max(im.size), 2000)

    def test_non_image_rejected(self):
        r = self.upload(b'not an image at all', name='evil.png')
        self.assertEqual(r.status_code, 302)
        self.assertFalse(PageImage.objects.exists())

    def test_delete_removes_file(self):
        self.upload(png_bytes())
        img = PageImage.objects.get()
        path = img.image.path
        self.client.post(reverse('image_delete', args=[img.id]))
        self.assertFalse(PageImage.objects.exists())
        import os
        self.assertFalse(os.path.exists(path))

    def test_decompression_bomb_refused_before_decoding(self):
        buf = io.BytesIO()
        Image.new('1', (9000, 9000)).save(buf, format='PNG')  # ~10 KB file, 81 megapixels
        r = self.upload(buf.getvalue())
        self.assertEqual(r.status_code, 302)
        self.assertFalse(PageImage.objects.exists())

    def test_unusual_image_modes_are_accepted(self):
        buf = io.BytesIO()
        Image.new('I;16', (50, 40)).save(buf, format='PNG')  # 16-bit greyscale, like some scanners
        self.upload(buf.getvalue())
        self.assertEqual(PageImage.objects.count(), 1)

    def test_files_removed_when_account_deleted(self):
        import os
        self.upload(png_bytes())
        path = PageImage.objects.get().image.path
        self.user.delete()  # cascade delete skips Model.delete(); the signal must still clean up
        self.assertFalse(os.path.exists(path))

    def test_sketch_saved_from_data_url(self):
        data = 'data:image/png;base64,' + base64.b64encode(png_bytes()).decode()
        self.client.post(reverse('sketch_add'), {'drawing': data, 'log_date': self.today.isoformat()})
        img = PageImage.objects.get()
        self.assertEqual(img.kind, 'sketch')
        self.assertEqual(self.client.get(reverse('image_file', args=[img.id]))['Content-Type'], 'image/png')
        self.assertContains(self.client.get(reverse('journal')), reverse('image_file', args=[img.id]))

    def test_bad_sketch_rejected(self):
        for bad in ('', 'data:image/png;base64,%%%', 'data:image/png;base64,' + base64.b64encode(b'nope').decode(),
                    'data:text/html;base64,PGgxPg=='):
            self.client.post(reverse('sketch_add'), {'drawing': bad, 'log_date': self.today.isoformat()})
        self.assertFalse(PageImage.objects.exists())


class TrackerTests(JournalTestCase):
    def test_add_tick_untick(self):
        self.client.post(reverse('habit_add'), {'name': 'Read', 'month': self.month.strftime('%Y-%m')})
        habit = Habit.objects.get()
        url = reverse('habit_toggle', args=[habit.id])
        r = self.client.post(url, {'day': self.today.isoformat()}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(r.json(), {'on': True, 'count': 1})
        r = self.client.post(url, {'day': self.today.isoformat()}, HTTP_X_REQUESTED_WITH='fetch')
        self.assertEqual(r.json(), {'on': False, 'count': 0})

    def test_day_outside_month_rejected(self):
        habit = Habit.objects.create(user=self.user, name='Run', month=self.month)
        other_month = add_months(self.month, 1)
        r = self.client.post(reverse('habit_toggle', args=[habit.id]), {'day': other_month.isoformat()})
        self.assertEqual(r.status_code, 404)

    def test_other_users_habit_404(self):
        habit = Habit.objects.create(user=self.other, name='Run', month=self.month)
        self.assertEqual(self.client.post(reverse('habit_toggle', args=[habit.id]),
                                          {'day': self.today.isoformat()}).status_code, 404)
        self.assertEqual(self.client.post(reverse('habit_delete', args=[habit.id])).status_code, 404)

    def test_copy_last_months_habits(self):
        last = add_months(self.month, -1)
        old = Habit.objects.create(user=self.user, name='Water', month=last)
        HabitCheck.objects.create(habit=old, day=last)
        self.assertContains(self.client.get(reverse('this_trackers')), "habits</button>")
        self.client.post(reverse('habit_copy'), {'month': self.month.strftime('%Y-%m')})
        self.client.post(reverse('habit_copy'), {'month': self.month.strftime('%Y-%m')})  # no duplicates
        copied = Habit.objects.filter(month=self.month)
        self.assertEqual([h.name for h in copied], ['Water'])
        self.assertFalse(copied[0].checks.exists())

    def test_daily_log_shows_habits(self):
        habit = Habit.objects.create(user=self.user, name='Stretch', month=self.month)
        HabitCheck.objects.create(habit=habit, day=self.today)
        page = self.client.get(reverse('journal'))
        self.assertContains(page, 'Stretch')
        self.assertContains(page, 'aria-pressed="true" aria-label="Stretch"')


class CollectionTests(JournalTestCase):
    def test_reflection_morning_and_evening(self):
        self.client.post(reverse('add_reflection'), {'name_post': 'True', 'content': 'Plan the day'})
        self.client.post(reverse('add_reflection'), {'name_post': 'False', 'content': 'Went well'})
        morning, evening = ReflectionPost.objects.order_by('id')
        self.assertEqual((morning.name_post, morning.title), (True, 'Morning reflection'))
        self.assertEqual((evening.name_post, evening.title), (False, 'Evening reflection'))
        page = self.client.get(reverse('journal'))
        self.assertContains(page, 'Plan the day')
        self.assertContains(page, 'Went well')

    def test_add_assignment_goes_to_collection(self):
        r = self.client.post(reverse('add_assignment'), {'title': 'Lab', 'description': ''})
        self.assertRedirects(r, reverse('assignments'))
        self.assertContains(self.client.get(reverse('assignments')), 'Lab')

    def test_assignment_changes_need_post(self):
        a = Assignments.objects.create(title='Lab', assignment_type='New', user_created=self.user)
        # A link or <img src> to these URLs must not change anything.
        self.assertEqual(self.client.get(reverse('delete_assignment', args=[a.id])).status_code, 405)
        self.assertEqual(self.client.get(reverse('quiz_assignment', args=[a.id])).status_code, 405)
        self.client.post(reverse('quiz_assignment', args=[a.id]))
        a.refresh_from_db(); self.assertEqual(a.assignment_type, 'Quiz')
        self.client.post(reverse('delete_assignment', args=[a.id]))
        self.assertFalse(Assignments.objects.exists())

    def test_invalid_assignment_form_shows_errors(self):
        r = self.client.post(reverse('add_assignment'), {'title': ''})
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Assignments.objects.exists())
