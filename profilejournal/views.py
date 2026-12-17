import base64
import binascii
import calendar
import datetime
import io
import warnings

from PIL import Image, ImageOps

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.files.base import ContentFile
from django.http import FileResponse, Http404, JsonResponse
from django.shortcuts import render, reverse, HttpResponseRedirect, redirect, get_object_or_404
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.generic import View

from .models import Assignments, ReflectionPost, Bullet, PageImage, Habit, HabitCheck
from .forms import AddAssignment, AddReflection

FUTURE_LOG_MONTHS = 6


# ── Helpers ────────────────────────────────────────────────────────────────

def first_of_month(day):
    return day.replace(day=1)


def add_months(month, n):
    """Return the 1st of the month n months after `month` (which is a 1st)."""
    index = month.year * 12 + month.month - 1 + n
    return datetime.date(index // 12, index % 12 + 1, 1)


def parse_month(value):
    """'2026-12' -> date(2026, 12, 1), or None if malformed."""
    try:
        year, month = (int(part) for part in value.split('-')[:2])
        return datetime.date(year, month, 1)
    except (AttributeError, ValueError, TypeError):
        return None


def parse_day(value):
    try:
        return datetime.date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def safe_next(request, fallback):
    """Where to go after a form post: the page it came from, if it is on this site."""
    target = request.POST.get('next') or request.GET.get('next')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                   require_https=request.is_secure()):
        return target
    return fallback


def month_choices(today):
    """Months offered when scheduling a task: this month plus the Future Log months."""
    start = first_of_month(today)
    return [add_months(start, i) for i in range(FUTURE_LOG_MONTHS + 1)]


def open_tasks_before_day(user, day):
    """Open tasks left on earlier Daily Logs: these need migrating."""
    return Bullet.objects.filter(user=user, kind=Bullet.TASK, status=Bullet.OPEN,
                                 log_date__lt=day)


def open_tasks_before_month(user, month):
    """Open tasks left on earlier Monthly task lists."""
    return Bullet.objects.filter(user=user, kind=Bullet.TASK, status=Bullet.OPEN,
                                 log_month__lt=month)


def journal_context(request, **extra):
    today = timezone.localdate()
    context = {
        'today': today,
        'this_month': first_of_month(today),
        'month_choices': month_choices(today),
        'Bullet': Bullet,
    }
    context.update(extra)
    return context


# ── Daily / Monthly / Future logs ──────────────────────────────────────────

class DailyLogView(LoginRequiredMixin, View):
    def get(self, request, year=None, month=None, day=None):
        today = timezone.localdate()
        try:
            date = datetime.date(year, month, day) if year else today
        except ValueError:
            raise Http404('No such date')

        bullets = Bullet.objects.filter(user=request.user, log_date=date)
        reflections = ReflectionPost.objects.filter(
            reflection_user_created=request.user,
            submission_time__date=date).order_by('submission_time')
        to_migrate = open_tasks_before_day(request.user, date) if date == today else Bullet.objects.none()
        habits = [{'habit': r['habit'], 'on': date in r['ticked']}
                  for r in tracker_rows(request.user, first_of_month(date))]

        return render(request, 'journal/daily.html', journal_context(
            request,
            page='daily',
            date=date,
            bullets=bullets,
            images=PageImage.objects.filter(user=request.user, log_date=date),
            habits=habits,
            morning=[r for r in reflections if r.name_post],
            evening=[r for r in reflections if not r.name_post],
            to_migrate=to_migrate,
            prev_day=date - datetime.timedelta(days=1),
            next_day=date + datetime.timedelta(days=1),
        ))


class MonthlyLogView(LoginRequiredMixin, View):
    def get(self, request, year=None, month=None):
        today = timezone.localdate()
        try:
            start = datetime.date(year, month, 1) if year else first_of_month(today)
        except ValueError:
            raise Http404('No such month')
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        end = start.replace(day=days_in_month)

        # Calendar page: one line per day, showing that day's events.
        events = Bullet.objects.filter(user=request.user, kind=Bullet.EVENT,
                                       log_date__range=(start, end))
        busy = Bullet.objects.filter(user=request.user, log_date__range=(start, end)) \
            .values_list('log_date', flat=True)
        busy_days = set(busy)
        events_by_day = {}
        for event in events:
            events_by_day.setdefault(event.log_date, []).append(event)
        days = []
        for n in range(1, days_in_month + 1):
            d = start.replace(day=n)
            days.append({'date': d, 'events': events_by_day.get(d, []),
                         'has_entries': d in busy_days, 'is_today': d == today,
                         'is_weekend': d.weekday() >= 5})

        tasks = Bullet.objects.filter(user=request.user, log_month=start)
        to_migrate = open_tasks_before_month(request.user, start) \
            if start == first_of_month(today) else Bullet.objects.none()

        return render(request, 'journal/monthly.html', journal_context(
            request,
            page='monthly',
            month=start,
            days=days,
            tasks=tasks,
            to_migrate=to_migrate,
            prev_month=add_months(start, -1),
            next_month=add_months(start, 1),
        ))


class FutureLogView(LoginRequiredMixin, View):
    def get(self, request):
        this_month = first_of_month(timezone.localdate())
        months = [add_months(this_month, i) for i in range(1, FUTURE_LOG_MONTHS + 1)]
        bullets = Bullet.objects.filter(user=request.user, log_month__in=months)
        by_month = {m: [] for m in months}
        for bullet in bullets:
            by_month[bullet.log_month].append(bullet)
        later = Bullet.objects.filter(user=request.user, log_month__gt=months[-1])
        return render(request, 'journal/future.html', journal_context(
            request,
            page='future',
            months=[{'month': m, 'bullets': by_month[m]} for m in months],
            later=later,
        ))


class IndexView(LoginRequiredMixin, View):
    """The Index: a table of contents for the whole journal."""
    def get(self, request):
        today = timezone.localdate()
        bullets = Bullet.objects.filter(user=request.user)
        logged_months = set(bullets.exclude(log_date=None).dates('log_date', 'month'))
        logged_months |= set(m for m in bullets.exclude(log_month=None)
                             .values_list('log_month', flat=True) if m <= first_of_month(today))
        logged_months.add(first_of_month(today))
        return render(request, 'journal/index.html', journal_context(
            request,
            page='index',
            months=sorted(logged_months, reverse=True),
            open_tasks=bullets.filter(kind=Bullet.TASK, status=Bullet.OPEN).count(),
            needs_migration=open_tasks_before_day(request.user, today).count(),
            assignment_count=Assignments.objects.filter(user_created=request.user).count(),
            reflection_count=ReflectionPost.objects.filter(reflection_user_created=request.user).count(),
        ))


# ── Bullets: rapid logging and migration ───────────────────────────────────

class AddBulletView(LoginRequiredMixin, View):
    def post(self, request):
        text, kind, signifier = Bullet.parse(request.POST.get('text'), request.POST.get('kind'),
                                             request.POST.get('signifier'))
        log_date = parse_day(request.POST.get('log_date'))
        log_month = parse_month(request.POST.get('log_month')) if not log_date else None
        fallback = reverse('journal')
        if text and (log_date or log_month):
            Bullet.objects.create(user=request.user, text=text[:300], kind=kind,
                                  signifier=signifier, log_date=log_date, log_month=log_month)
        return HttpResponseRedirect(safe_next(request, fallback))


class BulletActionView(LoginRequiredMixin, View):
    """Everything you can do to a bullet, as on paper:
    done (×), reopen, cancel (strike out), migrate (>) to today's Daily Log,
    schedule (<) to a month's log, cycle the priority/inspiration signifier, or delete."""

    def post(self, request, bullet_id, action):
        bullet = get_object_or_404(Bullet, id=bullet_id, user=request.user)
        today = timezone.localdate()

        if action == 'done' and bullet.kind == Bullet.TASK:
            bullet.status = Bullet.OPEN if bullet.status == Bullet.DONE else Bullet.DONE
        elif action == 'cancel':
            bullet.status = Bullet.OPEN if bullet.status == Bullet.CANCELLED else Bullet.CANCELLED
        elif action == 'priority':
            bullet.signifier = Bullet.NONE if bullet.signifier == Bullet.PRIORITY else Bullet.PRIORITY
        elif action == 'inspiration':
            bullet.signifier = Bullet.NONE if bullet.signifier == Bullet.INSPIRATION else Bullet.INSPIRATION
        elif action == 'delete':
            bullet.delete()
            return HttpResponseRedirect(safe_next(request, reverse('journal')))
        elif action == 'migrate' and bullet.is_open_task:
            self.rewrite(bullet, Bullet.MIGRATED, log_date=today)
        elif action == 'schedule' and bullet.is_open_task:
            month = parse_month(request.POST.get('month'))
            if month:
                status = Bullet.MIGRATED if month == first_of_month(today) else Bullet.SCHEDULED
                self.rewrite(bullet, status, log_month=month)
        else:
            raise Http404('Unknown action')

        bullet.save()
        return HttpResponseRedirect(safe_next(request, reverse('journal')))

    @staticmethod
    def rewrite(bullet, new_status, log_date=None, log_month=None):
        """Copy the task onto its new page and mark the original '>' or '<'."""
        Bullet.objects.create(user=bullet.user, text=bullet.text, kind=bullet.kind,
                              signifier=bullet.signifier, log_date=log_date, log_month=log_month)
        bullet.status = new_status


# ── Collections ─────────────────────────────────────────────────────────────

class AssignmentsView(LoginRequiredMixin, View):
    def get(self, request):
        assignments = Assignments.objects.filter(user_created=request.user).order_by('-date_filed')
        return render(request, 'journal/assignments.html', journal_context(
            request,
            page='assignments',
            assignments=assignments,
            types=[t for t, _ in Assignments.TYPE],
        ))


class ReflectionsView(LoginRequiredMixin, View):
    def get(self, request):
        reflections = ReflectionPost.objects.filter(
            reflection_user_created=request.user).order_by('-submission_time')
        return render(request, 'journal/reflections.html', journal_context(
            request, page='reflections', reflections=reflections))


class AddAssignmentView(LoginRequiredMixin, View):
    def get(self, request):
        return render(request, 'journal/form.html', journal_context(
            request, page='assignments', form=AddAssignment(), heading='New assignment',
            submit='Add to collection', back=reverse('assignments')))

    def post(self, request):
        form = AddAssignment(request.POST)
        if not form.is_valid():
            return render(request, 'journal/form.html', journal_context(
                request, page='assignments', form=form, heading='New assignment',
                submit='Add to collection', back=reverse('assignments')))
        data = form.cleaned_data
        Assignments.objects.create(
            title=data['title'],
            description=data['description'],
            assignment_type='New',
            user_created=request.user,
        )
        return HttpResponseRedirect(reverse('assignments'))


class AddReflectionView(LoginRequiredMixin, View):
    def context(self, request, form):
        return journal_context(request, page='daily', form=form, heading='Reflection',
                               intro='Slow down for a minute. What went well? What matters next?',
                               submit='Save reflection', back=reverse('journal'))

    def get(self, request):
        is_morning = request.GET.get('type') != 'evening'
        if 'type' not in request.GET:
            is_morning = timezone.localtime().hour < 12
        form = AddReflection(initial={'name_post': is_morning})
        return render(request, 'journal/form.html', self.context(request, form))

    def post(self, request):
        form = AddReflection(request.POST)
        if not form.is_valid():
            return render(request, 'journal/form.html', self.context(request, form))
        data = form.cleaned_data
        is_morning = data['name_post'] in (True, 'True')
        ReflectionPost.objects.create(
            title=data['title'] or ('Morning reflection' if is_morning else 'Evening reflection'),
            content=data['content'],
            name_post=is_morning,
            reflection_user_created=request.user,
        )
        return HttpResponseRedirect(reverse('journal'))


def get_own_assignment(request, assignment_id):
    """Fetch an assignment owned by the current user, or 404."""
    return get_object_or_404(Assignments, id=assignment_id, user_created=request.user)


class AssignmentDetailView(LoginRequiredMixin, View):
    def get(self, request, assignment_id):
        assignment = get_own_assignment(request, assignment_id)
        return render(request, 'assignment_detail.html', journal_context(
            request, page='assignments', assignment=assignment,
            types=[t for t, _ in Assignments.TYPE]))


class SetAssignmentTypeView(LoginRequiredMixin, View):
    """Change an assignment's type. The subclasses below fix which type."""
    assignment_type = None

    def post(self, request, assignment_id):
        assignment = get_own_assignment(request, assignment_id)
        assignment.assignment_type = self.assignment_type
        assignment.save()
        return redirect('assignment_detail', assignment_id=assignment_id)


class NewAssignmentView(SetAssignmentTypeView):
    assignment_type = 'New'


class LessonAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Lesson'


class ActivityAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Activity'


class QuizAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Quiz'


class AssessmentAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Assessment'


class CompletedAssignmentView(SetAssignmentTypeView):
    assignment_type = 'Completed'


class DeleteAssignmentView(LoginRequiredMixin, View):
    def post(self, request, assignment_id):
        get_own_assignment(request, assignment_id).delete()
        return HttpResponseRedirect(reverse('assignments'))


class DeleteReflectionView(LoginRequiredMixin, View):
    def post(self, request, reflection_id):
        ReflectionPost.objects.filter(id=reflection_id, reflection_user_created=request.user).delete()
        return HttpResponseRedirect(safe_next(request, reverse('reflections')))


# ── Photos and drawings ─────────────────────────────────────────────────────

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_IMAGE_SIDE = 2000
MAX_IMAGE_PIXELS = 50_000_000   # ~ a 50-megapixel phone photo


def prepare_image(source, kind):
    """Open an uploaded image with Pillow, turn phone photos the right way up,
    shrink very large ones, and return (ContentFile, extension). Raises ValueError if it isn't an image."""
    unreadable = 'That file is not an image we can read.'
    try:
        img = Image.open(source)  # reads only the header, not the pixels
        if img.format == 'JPEG':
            # Let the JPEG decoder skip detail we would throw away anyway (cheap, big photos).
            img.draft('RGB', (MAX_IMAGE_SIDE * 2, MAX_IMAGE_SIDE * 2))
        if img.width * img.height > MAX_IMAGE_PIXELS:
            # A tiny compressed file can still decode to gigabytes of pixels; refuse before decoding.
            raise ValueError('That image is too large (too many pixels).')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            img.load()
            img = ImageOps.exif_transpose(img)
            if img.mode not in ('RGB', 'RGBA', 'L', 'LA', 'P'):
                img = img.convert('RGBA')  # e.g. 16-bit scans, CMYK
            img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
            out = io.BytesIO()
            if kind == PageImage.SKETCH or img.mode in ('RGBA', 'LA', 'P'):
                img.save(out, format='PNG', optimize=True)
                ext = 'png'
            else:
                img.convert('RGB').save(out, format='JPEG', quality=86, optimize=True)
                ext = 'jpg'
    except ValueError as e:
        raise ValueError(str(e) if 'too large' in str(e) else unreadable)
    except Exception:
        raise ValueError(unreadable)
    return ContentFile(out.getvalue()), ext


class AddPhotoView(LoginRequiredMixin, View):
    def post(self, request):
        day = parse_day(request.POST.get('log_date')) or timezone.localdate()
        back = safe_next(request, reverse('daily_log', args=[day.year, day.month, day.day]))
        upload = request.FILES.get('image')
        if not upload:
            messages.error(request, 'Choose a photo first.')
            return HttpResponseRedirect(back)
        if upload.size > MAX_IMAGE_BYTES:
            messages.error(request, 'That photo is too big (over 10 MB).')
            return HttpResponseRedirect(back)
        try:
            content, ext = prepare_image(upload, PageImage.PHOTO)
        except ValueError as e:
            messages.error(request, str(e))
            return HttpResponseRedirect(back)
        photo = PageImage(user=request.user, kind=PageImage.PHOTO, log_date=day,
                          caption=(request.POST.get('caption') or '').strip()[:200])
        photo.image.save(f'photo.{ext}', content, save=True)
        return HttpResponseRedirect(back)


class AddSketchView(LoginRequiredMixin, View):
    """The sketch pad posts its canvas as a PNG data URL."""
    def post(self, request):
        day = parse_day(request.POST.get('log_date')) or timezone.localdate()
        back = safe_next(request, reverse('daily_log', args=[day.year, day.month, day.day]))
        data = request.POST.get('drawing', '')
        prefix = 'data:image/png;base64,'
        if not data.startswith(prefix):
            messages.error(request, 'The drawing could not be saved.')
            return HttpResponseRedirect(back)
        try:
            raw = base64.b64decode(data[len(prefix):], validate=True)
        except (binascii.Error, ValueError):
            messages.error(request, 'The drawing could not be saved.')
            return HttpResponseRedirect(back)
        if len(raw) > MAX_IMAGE_BYTES:
            messages.error(request, 'That drawing is too big to save.')
            return HttpResponseRedirect(back)
        try:
            content, ext = prepare_image(io.BytesIO(raw), PageImage.SKETCH)
        except ValueError:
            messages.error(request, 'The drawing could not be saved.')
            return HttpResponseRedirect(back)
        sketch = PageImage(user=request.user, kind=PageImage.SKETCH, log_date=day,
                           caption=(request.POST.get('caption') or '').strip()[:200])
        sketch.image.save(f'sketch.{ext}', content, save=True)
        return HttpResponseRedirect(back)


class ImageFileView(LoginRequiredMixin, View):
    """Serve a journal image to its owner only."""
    def get(self, request, image_id):
        page_image = get_object_or_404(PageImage, id=image_id, user=request.user)
        try:
            handle = page_image.image.open('rb')
        except FileNotFoundError:
            raise Http404('Image file missing')
        content_type = 'image/png' if page_image.image.name.endswith('.png') else 'image/jpeg'
        response = FileResponse(handle, content_type=content_type)
        response['Cache-Control'] = 'private, max-age=86400'
        response['X-Content-Type-Options'] = 'nosniff'
        return response


class DeleteImageView(LoginRequiredMixin, View):
    def post(self, request, image_id):
        page_image = get_object_or_404(PageImage, id=image_id, user=request.user)
        day = page_image.log_date
        page_image.delete()
        return HttpResponseRedirect(safe_next(request, reverse('daily_log', args=[day.year, day.month, day.day])))


# ── Trackers (habit tracker charts) ────────────────────────────────────────

def tracker_rows(user, month):
    """Habits for a month with the set of ticked days, for the tracker grid and charts."""
    days_in_month = calendar.monthrange(month.year, month.month)[1]
    habits = list(Habit.objects.filter(user=user, month=month).prefetch_related('checks'))
    rows = []
    for habit in habits:
        ticked = {c.day for c in habit.checks.all()}
        rows.append({'habit': habit, 'ticked': ticked, 'count': len(ticked),
                     'percent': round(100 * len(ticked) / days_in_month)})
    return rows


class TrackerView(LoginRequiredMixin, View):
    def get(self, request, year=None, month=None):
        today = timezone.localdate()
        try:
            start = datetime.date(year, month, 1) if year else first_of_month(today)
        except ValueError:
            raise Http404('No such month')
        days_in_month = calendar.monthrange(start.year, start.month)[1]
        days = [start.replace(day=n) for n in range(1, days_in_month + 1)]
        rows = tracker_rows(request.user, start)
        for row in rows:
            row['cells'] = [{'date': d, 'on': d in row['ticked']} for d in days]
        per_day = [{'date': d, 'count': sum(1 for r in rows if d in r['ticked'])} for d in days]
        previous = add_months(start, -1)
        can_copy = not rows and Habit.objects.filter(user=request.user, month=previous).exists()
        return render(request, 'journal/trackers.html', journal_context(
            request, page='trackers', month=start, days=days, rows=rows, per_day=per_day,
            habit_total=len(rows), can_copy=can_copy, previous=previous,
            prev_month=previous, next_month=add_months(start, 1)))


class AddHabitView(LoginRequiredMixin, View):
    def post(self, request):
        month = parse_month(request.POST.get('month')) or first_of_month(timezone.localdate())
        name = (request.POST.get('name') or '').strip()[:60]
        if name:
            Habit.objects.create(user=request.user, name=name, month=month)
        return HttpResponseRedirect(safe_next(request, reverse('trackers', args=[month.year, month.month])))


class CopyHabitsView(LoginRequiredMixin, View):
    """Set up this month's tracker with last month's habits (ticks are not copied)."""
    def post(self, request):
        month = parse_month(request.POST.get('month')) or first_of_month(timezone.localdate())
        if not Habit.objects.filter(user=request.user, month=month).exists():
            for habit in Habit.objects.filter(user=request.user, month=add_months(month, -1)):
                Habit.objects.create(user=request.user, name=habit.name, month=month)
        return HttpResponseRedirect(reverse('trackers', args=[month.year, month.month]))


class DeleteHabitView(LoginRequiredMixin, View):
    def post(self, request, habit_id):
        habit = get_object_or_404(Habit, id=habit_id, user=request.user)
        month = habit.month
        habit.delete()
        return HttpResponseRedirect(safe_next(request, reverse('trackers', args=[month.year, month.month])))


class ToggleHabitView(LoginRequiredMixin, View):
    """Tick or untick one day. Answers JSON for the in-page grid, or redirects for plain forms."""
    def post(self, request, habit_id):
        habit = get_object_or_404(Habit, id=habit_id, user=request.user)
        day = parse_day(request.POST.get('day'))
        if not day or first_of_month(day) != habit.month:
            raise Http404('Day not in this tracker')
        check, created = HabitCheck.objects.get_or_create(habit=habit, day=day)
        if not created:
            check.delete()
        if request.headers.get('x-requested-with') == 'fetch':
            return JsonResponse({'on': created, 'count': habit.checks.count()})
        return HttpResponseRedirect(safe_next(request, reverse('trackers', args=[habit.month.year, habit.month.month])))
