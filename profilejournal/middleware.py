from urllib.parse import unquote

import pytz
from django.utils import timezone


class UserTimezoneMiddleware:
    """Use the browser's time zone (sent in the 'tz' cookie by the journal pages)
    so "today" in the Daily Log matches the user's own calendar, not UTC."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        # The browser stores e.g. 'America%2FNew_York'; Django does not percent-decode cookies.
        name = unquote(request.COOKIES.get('tz', ''))
        try:
            timezone.activate(pytz.timezone(name)) if name else timezone.deactivate()
        except pytz.UnknownTimeZoneError:
            timezone.deactivate()
        return self.get_response(request)
