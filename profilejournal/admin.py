from django.contrib import admin
from .models import Assignments, ReflectionPost, Bullet

admin.site.register(Assignments)
admin.site.register(ReflectionPost)


@admin.register(Bullet)
class BulletAdmin(admin.ModelAdmin):
    list_display = ('glyph', 'text', 'kind', 'status', 'signifier', 'log_date', 'log_month', 'user')
    list_filter = ('kind', 'status', 'signifier')
    search_fields = ('text',)
