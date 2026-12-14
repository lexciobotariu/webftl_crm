from pathlib import Path


def version(request):
    """Make app version available to all templates."""
    from django.conf import settings

    version_file = Path(__file__).resolve().parent.parent / 'VERSION'
    try:
        app_version = version_file.read_text().strip()
    except FileNotFoundError:
        app_version = 'dev'
    return {'app_version': app_version, 'require_admin_2fa': settings.REQUIRE_ADMIN_2FA}


def theme(request):
    """The company theme, dark or light, for every page including login."""
    from apps.crm.models import Company

    value = Company.load().theme
    if value not in (Company.THEME_DARK, Company.THEME_LIGHT):
        value = Company.THEME_DARK
    return {'theme': value}


def permissions(request):
    """Make user's permission map and running timer available to all templates.

    Authenticated page renders also close timers that have been open for
    12 hours. There is no job queue; this is one of the two places that
    update runs (the other is the time views, plus a management command).
    """
    if not hasattr(request, 'user') or not request.user.is_authenticated:
        return {'perms_map': {}}

    from apps.accounts.permissions import PERMISSION_KEYS
    from apps.tasks.models import TimeEntry
    from apps.tasks.services import close_expired_timers_for

    close_expired_timers_for(request)
    running_timer = (
        TimeEntry.objects.filter(user=request.user, ended_at__isnull=True)
        .select_related('task', 'task__project')
        .first()
    )
    user = request.user

    def inbox_unread():
        # Called by the template only when the sidebar renders, so HTMX fragments
        # that never show the badge do not pay for the count.
        from apps.notifications.services import unread_count

        return unread_count(user) if user.has_app_permission('access_tasks') else 0

    def todo_open_count():
        # Same lazy pattern as the inbox badge: only the sidebar asks for it.
        from apps.todos.models import Todo

        if not user.has_app_permission('access_todos'):
            return 0
        return Todo.objects.filter(owner=user, is_completed=False).count()

    def lead_replies_unread():
        # Replies to lead emails nobody has opened yet (not bounces or auto replies); only the sidebar asks.
        from apps.clients.models import ClientMessage

        if not user.has_app_permission('access_leads'):
            return 0
        return ClientMessage.objects.filter(
            lead__isnull=False, state=ClientMessage.RECEIVED, read_at__isnull=True, is_auto_reply=False, is_bounce=False,
        ).values('lead').distinct().count()

    return {
        'perms_map': {
            key: request.user.has_app_permission(key)
            for key in PERMISSION_KEYS
        },
        'running_timer': running_timer,
        'inbox_unread': inbox_unread,
        'todo_open_count': todo_open_count,
        'lead_replies_unread': lead_replies_unread,
    }
