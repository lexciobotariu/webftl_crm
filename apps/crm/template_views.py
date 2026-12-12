"""Settings > Email templates: the lead emails written once, with variables, blocks and spin. Admins only."""
import random

from django.contrib.auth.decorators import login_required
from django.db.models import Count, Exists, OuterRef, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from apps.accounts.decorators import require_admin
from apps.clients.models import ClientMessage

from . import outbox, templating
from .forms import EmailTemplateForm
from .models import EmailTemplate
from .views import _render, _saved


def template_stats(templates):
    """Drafts waiting, emails sent, and how many of those got a real answer, per template."""
    answered = ClientMessage.objects.filter(
        gmail_thread_id=OuterRef('gmail_thread_id'), state=ClientMessage.RECEIVED,
        is_auto_reply=False, is_bounce=False,
    )
    replied = dict(
        ClientMessage.objects.filter(template__in=templates, state=ClientMessage.SENT)
        .exclude(gmail_thread_id='').filter(Exists(answered))
        .values_list('template').annotate(n=Count('pk')).values_list('template', 'n')
    )
    for template in templates:
        template.replied = replied.get(template.pk, 0)
        template.reply_rate = round(100 * template.replied / template.sent) if template.sent else None
    return templates


@login_required
@require_admin
def settings_email_templates(request):
    templates = list(EmailTemplate.objects.annotate(
        drafts=Count('messages', filter=Q(messages__state=ClientMessage.DRAFT)),
        sent=Count('messages', filter=Q(messages__state=ClientMessage.SENT)),
    ))
    return _render(request, 'email_templates.html', 'settings_email_templates', {
        'templates': template_stats(templates),
    })


def _preview_lead(request):
    from apps.leads.models import Lead

    raw = request.GET.get('lead') or request.POST.get('preview_lead') or ''
    leads = Lead.objects.filter(client__isnull=True).order_by('-updated_at')
    lead = leads.filter(pk=raw).first() if raw.isdigit() else None
    return lead or leads.first(), leads[:50]


def _form_page(request, form, template=None, status=200):
    lead, leads = _preview_lead(request)
    return _render(request, 'email_template_form.html', 'settings_email_templates', {
        'form': form, 'template': template, 'preview_lead': lead, 'preview_leads': leads,
        'preview': _preview(form.instance if template else None, lead) if template else None,
    }, status=status)


def _preview(template, lead, seed=None):
    if template is None or lead is None:
        return None
    # The values an app sent for this lead (with this template, else any), so the preview is real.
    sent = lead.messages.exclude(variables={}).order_by('-pk')
    draft = (sent.filter(template_id=template.pk).first() if template.pk else None) or sent.first()
    variables = draft.variables if draft else {}
    try:
        subject, body = templating.render_for_lead(template, lead, variables, seed=seed)
        return {'subject': subject, 'body': body, 'missing': None}
    except templating.MissingVariables as error:
        return {'subject': '', 'body': '', 'missing': error.names}


@login_required
@require_admin
def email_template_add(request):
    form = EmailTemplateForm(request.POST or None, initial={'is_active': True})
    if request.method == 'POST':
        if form.is_valid():
            template = form.save(commit=False)
            template.position = EmailTemplate.objects.count()
            template.save()
            _saved(request, f'{template.name} added.')
            return redirect('email_template_edit', pk=template.pk)
        return _form_page(request, form, status=400)
    return _form_page(request, form)


@login_required
@require_admin
def email_template_edit(request, pk):
    template = get_object_or_404(EmailTemplate, pk=pk)
    form = EmailTemplateForm(request.POST or None, instance=template)
    if request.method == 'POST':
        if form.is_valid():
            form.save()
            changed = outbox.rerender_drafts(template)
            note = f'{template.name} saved.'
            if changed:
                note += f' {changed} draft{"s" if changed != 1 else ""} rewritten.'
            _saved(request, note)
            return redirect('email_template_edit', pk=template.pk)
        return _form_page(request, form, template, status=400)
    return _form_page(request, form, template)


@login_required
@require_admin
@require_POST
def email_template_preview(request):
    """The preview card, from what is in the form now (not saved). "Spin again" sends a new seed."""
    lead, _leads = _preview_lead(request)
    template = EmailTemplate(subject=request.POST.get('subject', ''), body=request.POST.get('body', ''))
    saved = EmailTemplate.objects.filter(pk=request.POST.get('template_pk') or 0).first()
    if saved is not None:
        template.pk = saved.pk
    seed = random.randint(1, 10**9) if request.POST.get('spin') else None
    return render(request, 'crm/settings/partials/email_template_preview.html', {
        'preview': _preview(template, lead, seed), 'preview_lead': lead,
    })


@login_required
@require_admin
@require_POST
def email_template_delete(request, pk):
    template = get_object_or_404(EmailTemplate, pk=pk)
    if template.messages.exists():
        template.is_active = False
        template.save(update_fields=['is_active', 'updated_at'])
        _saved(request, f'{template.name} was used for emails, so it is kept as inactive.')
        return redirect('settings_email_templates')
    template.delete()
    _saved(request, f'{template.name} deleted.')
    return redirect('settings_email_templates')

