import uuid

from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from journaluser.models import BulletJournalUser

from .storage import PrivateStorage

# Create your models here.

class Assignments(models.Model):
    TYPE = (
      ('New', 'New'),
      ('Lesson', 'Lesson'),
      ('Activity', 'Activity'),
      ('Quiz', 'Quiz'),
      ('Assessment', 'Assessment'),
      ('Completed', 'Completed'),
    )

    title = models.CharField(max_length=200)
    description = models.TextField(blank=True, null=True, default=None)
    date_filed = models.DateTimeField(default=timezone.now)
    assignment_type = models.CharField(max_length=200, choices=TYPE)
    user_created = models.ForeignKey(BulletJournalUser, on_delete=models.CASCADE,
                                     related_name="created_by_bulletjournaluser", blank=True, null=True, default=None)
    
    def __str__(self):
        return f"{self.title}"


class Bullet(models.Model):
    """One rapid-logged line in the journal (Bullet Journal Method).

    A bullet lives on exactly one page:
      * a Daily Log      -> log_date is set
      * a Monthly / Future Log task list -> log_month is set (always the 1st of the month)
    Migrating a task rewrites it onto a new page (a new Bullet) and marks the
    original as migrated ('>') or scheduled ('<'), just like on paper.
    """
    TASK, EVENT, NOTE = 'task', 'event', 'note'
    KIND_CHOICES = ((TASK, 'Task'), (EVENT, 'Event'), (NOTE, 'Note'))

    OPEN, DONE, MIGRATED, SCHEDULED, CANCELLED = 'open', 'done', 'migrated', 'scheduled', 'cancelled'
    STATUS_CHOICES = (
        (OPEN, 'Open'), (DONE, 'Done'), (MIGRATED, 'Migrated'),
        (SCHEDULED, 'Scheduled'), (CANCELLED, 'Cancelled'),
    )

    NONE, PRIORITY, INSPIRATION = '', 'priority', 'inspiration'
    SIGNIFIER_CHOICES = ((NONE, 'None'), (PRIORITY, 'Priority'), (INSPIRATION, 'Inspiration'))

    user = models.ForeignKey(BulletJournalUser, on_delete=models.CASCADE, related_name='bullets')
    text = models.CharField(max_length=300)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=TASK)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=OPEN)
    signifier = models.CharField(max_length=12, choices=SIGNIFIER_CHOICES, default=NONE, blank=True)
    log_date = models.DateField(null=True, blank=True, db_index=True)
    log_month = models.DateField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.glyph} {self.text}"

    @property
    def glyph(self):
        """The symbol you'd draw on paper for this bullet."""
        if self.kind == self.NOTE:
            return '–'
        if self.kind == self.EVENT:
            return '○'
        return {self.DONE: '×', self.MIGRATED: '>', self.SCHEDULED: '<'}.get(self.status, '•')

    @property
    def is_open_task(self):
        return self.kind == self.TASK and self.status == self.OPEN

    @property
    def is_closed(self):
        return self.status in (self.MIGRATED, self.SCHEDULED, self.CANCELLED) or (
            self.kind == self.TASK and self.status == self.DONE)

    PREFIXES = (
        # (typed prefix, field, value)
        ('* ', 'signifier', PRIORITY),
        ('! ', 'signifier', INSPIRATION),
        ('- ', 'kind', NOTE), ('– ', 'kind', NOTE),
        ('o ', 'kind', EVENT), ('O ', 'kind', EVENT), ('○ ', 'kind', EVENT),
        ('. ', 'kind', TASK), ('• ', 'kind', TASK),
    )

    @classmethod
    def parse(cls, raw, kind=None, signifier=None):
        """Parse rapid-log shorthand, e.g. '* - Call mum' -> priority note 'Call mum'.

        Typed prefixes win over the kind/signifier passed in from the form.
        Returns (text, kind, signifier).
        """
        text = (raw or '').strip()
        values = {'kind': kind if kind in dict(cls.KIND_CHOICES) else cls.TASK,
                  'signifier': signifier if signifier in dict(cls.SIGNIFIER_CHOICES) else cls.NONE}
        seen = set()
        changed = True
        while changed:
            changed = False
            for prefix, field, value in cls.PREFIXES:
                if field not in seen and text.startswith(prefix):
                    values[field] = value
                    seen.add(field)
                    text = text[len(prefix):].lstrip()
                    changed = True
                    break
        return text, values['kind'], values['signifier']


def journal_image_path(instance, filename):
    """Random file name, so nothing about the photo leaks through its path."""
    ext = (filename.rsplit('.', 1)[-1] if '.' in filename else 'png').lower()[:5]
    return f"journal/{instance.user_id}/{uuid.uuid4().hex}.{ext}"


class PageImage(models.Model):
    """A photo taped into the journal, or a drawing made on the sketch pad."""
    PHOTO, SKETCH = 'photo', 'sketch'
    KIND_CHOICES = ((PHOTO, 'Photo'), (SKETCH, 'Drawing'))

    user = models.ForeignKey(BulletJournalUser, on_delete=models.CASCADE, related_name='page_images')
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=PHOTO)
    image = models.ImageField(upload_to=journal_image_path, storage=PrivateStorage())
    caption = models.CharField(max_length=200, blank=True)
    log_date = models.DateField(db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.get_kind_display()} on {self.log_date}"



@receiver(post_delete, sender=PageImage)
def remove_image_file(sender, instance, **kwargs):
    """Erase the file from disk whenever a PageImage row goes, including bulk and
    cascade deletes (e.g. when an account is deleted), which skip Model.delete()."""
    if instance.image.name:
        instance.image.storage.delete(instance.image.name)


class Habit(models.Model):
    """One row of a monthly habit tracker. Trackers are set up fresh each month, as on paper."""
    user = models.ForeignKey(BulletJournalUser, on_delete=models.CASCADE, related_name='habits')
    name = models.CharField(max_length=60)
    month = models.DateField(db_index=True)  # always the 1st of the month
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at', 'id']

    def __str__(self):
        return f"{self.name} ({self.month:%b %Y})"


class HabitCheck(models.Model):
    habit = models.ForeignKey(Habit, on_delete=models.CASCADE, related_name='checks')
    day = models.DateField()

    class Meta:
        unique_together = ('habit', 'day')


class ReflectionPost(models.Model):
    name_choices = ((True, 'Morning Reflection'), (False, 'Evening Reflection'))
    title = models.CharField(max_length=200)
    content = models.TextField(blank=True, null=True, default=None)
    submission_time = models.DateTimeField(default=timezone.now)
    name_post = models.BooleanField(choices=name_choices)
    reflection_user_created = models.ForeignKey(BulletJournalUser, on_delete=models.CASCADE,
                                     related_name="reflection_created_by_bulletjournaluser", blank=True, null=True, default=None)

    def __str__(self):
      return f"{self.title}"
