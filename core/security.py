import logging
from functools import wraps

from django.shortcuts import redirect, render
from django.utils.http import urlencode
from pymongo.errors import PyMongoError

log = logging.getLogger(__name__)


def admin_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if not request.session.get("admin_authenticated"):
            return redirect(f"/login/?{urlencode({'next': request.get_full_path()})}")
        return view_func(request, *args, **kwargs)
    return wrapper


class MongoUnavailableMiddleware:
    """Show a friendly page instead of a crash when MongoDB is down."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, PyMongoError):
            log.exception("MongoDB error")
            return render(request, "db_error.html", {"error": str(exception)[:300]}, status=503)
        return None
