from django import forms
from django.contrib.auth import get_user_model
from django.core.validators import validate_email
from django.db.models import Q

from apps.clients.models import active_clients, visible_clients
from apps.crm.models import Currency

from .models import BlockedContact, Lead, LeadLabel, LeadNote, LeadSource, LeadStatus

INPUT_CLASSES = (
    'w-full bg-elevated border border-border-subtle rounded-control px-3 py-2 text-sm text-zinc-100 '
    'placeholder-zinc-500 focus:border-border-strong focus:ring-1 focus:ring-border-strong focus:outline-none'
)


class DateInput(forms.DateInput):
    input_type = 'date'

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('format', '%Y-%m-%d')
        super().__init__(*args, **kwargs)


class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = [
            'name', 'contact_name', 'email', 'phone', 'website', 'address', 'tax_id', 'currency',
            'status', 'source', 'assignee', 'value', 'next_follow_up', 'labels', 'description', 'lost_reason',
            'do_not_contact', 'do_not_contact_reason', 'send_from',
        ]
        labels = {
            'name': 'Company or name',
            'contact_name': 'Contact person',
            'tax_id': 'Tax ID',
            'value': 'Estimated value',
            'next_follow_up': 'Next follow-up',
            'description': 'About',
            'lost_reason': 'Why it was lost',
            'do_not_contact': 'Do not contact',
            'do_not_contact_reason': 'Why not',
            'send_from': 'Send from',
        }
        help_texts = {
            'do_not_contact': 'Their email also goes on the do-not-contact list, so apps cannot import it again.',
        }
        widgets = {
            'address': forms.Textarea(attrs={'rows': 2}),
            'description': forms.Textarea(attrs={'rows': 4}),
            'lost_reason': forms.Textarea(attrs={'rows': 2}),
            'next_follow_up': DateInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['currency'].queryset = Currency.objects.order_by('code')
        self.fields['currency'].empty_label = 'No currency yet'
        self.fields['currency'].help_text = 'Estimates for this lead are in this currency.'
        if not self.instance.pk:
            # A new lead: whether it was lost, or must not be contacted, comes later.
            for name in ('lost_reason', 'do_not_contact', 'do_not_contact_reason'):
                del self.fields[name]
        # Won is reached by converting the lead, and a converted lead stays won.
        if self.instance.is_converted:
            self.fields['status'].queryset = LeadStatus.objects.filter(kind=LeadStatus.WON)
        else:
            self.fields['status'].queryset = LeadStatus.objects.exclude(kind=LeadStatus.WON)
        self.fields['status'].empty_label = None
        self.fields['source'].queryset = LeadSource.objects.all()
        self.fields['source'].empty_label = 'Unknown'
        users = get_user_model().objects.filter(is_active=True)
        if self.instance.assignee_id:
            users = get_user_model().objects.filter(Q(is_active=True) | Q(pk=self.instance.assignee_id))
        self.fields['assignee'].queryset = users.order_by('name')
        self.fields['assignee'].empty_label = 'Nobody'
        self.fields['assignee'].label_from_instance = lambda user: user.name or user.email
        self.fields['value'].widget.attrs.update(min='0', step='0.01')
        from apps.crm.models import Mailbox

        self.fields['send_from'].queryset = Mailbox.objects.all()
        self.fields['send_from'].empty_label = 'Any outreach mailbox'
        self.fields['labels'].queryset = LeadLabel.objects.all()
        self.fields['labels'].help_text = '' if LeadLabel.objects.exists() else 'Add labels in Settings > Lead labels.'
        if not self.instance.pk and not self.is_bound:
            self.initial.setdefault('status', LeadStatus.first_of(LeadStatus.OPEN))
        for name, field in self.fields.items():
            if name not in ('labels', 'do_not_contact'):
                field.widget.attrs.setdefault('class', INPUT_CLASSES)

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get('status')
        if status and status.kind == LeadStatus.WON and not self.instance.is_converted:
            self.add_error('status', 'A lead is won when it becomes a client: use "Convert to client".')
        if self.instance.is_converted and status and status.kind != LeadStatus.WON:
            self.add_error('status', 'This lead is a client now, so it stays won.')
        return cleaned


class LeadNoteForm(forms.ModelForm):
    class Meta:
        model = LeadNote
        fields = ['body']
        widgets = {'body': forms.Textarea(attrs={'rows': 3, 'placeholder': 'Call notes, what they need, next steps…'})}


class ConvertForm(forms.Form):
    """Make the lead a client: a new one from the lead's details, or one that exists."""

    NEW = 'new'
    EXISTING = 'existing'

    target = forms.ChoiceField(choices=[(NEW, 'New client'), (EXISTING, 'Existing client')], initial=NEW)
    client = forms.ModelChoiceField(queryset=None, required=False)
    create_project = forms.BooleanField(required=False)
    project_name = forms.CharField(max_length=255, required=False)

    def __init__(self, *args, user, lead, **kwargs):
        super().__init__(*args, **kwargs)
        self.lead = lead
        self.fields['client'].queryset = active_clients(visible_clients(user)).order_by('name')
        self.fields['client'].empty_label = 'Select a client'
        if not self.is_bound:
            self.initial.setdefault('project_name', lead.name)

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('target') == self.EXISTING and not cleaned.get('client'):
            self.add_error('client', 'Choose the client.')
        if cleaned.get('target') == self.NEW and self.lead.currency_id is None:
            self.add_error(None, 'Choose a currency for the lead first: the new client is invoiced in it.')
        if cleaned.get('create_project') and not cleaned.get('project_name', '').strip():
            self.add_error('project_name', 'Name the project.')
        return cleaned


COLOR_INPUT = 'w-16 h-9 bg-panel border border-border-subtle rounded-control cursor-pointer p-0.5'


class LeadStatusForm(forms.ModelForm):
    class Meta:
        model = LeadStatus
        fields = ['name', 'kind', 'color', 'position', 'trigger']
        labels = {'trigger': 'Automatically', 'color': 'Colour'}
        widgets = {'color': forms.TextInput(attrs={'type': 'color', 'class': COLOR_INPUT})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', INPUT_CLASSES)

    def clean(self):
        cleaned = super().clean()
        trigger = cleaned.get('trigger')
        if trigger:
            if cleaned.get('kind') != LeadStatus.OPEN:
                self.add_error('trigger', 'Only an Open status can receive leads automatically.')
            other = LeadStatus.objects.filter(trigger=trigger).exclude(pk=self.instance.pk).first()
            if other is not None:
                self.add_error('trigger', f'{other.name} does that already. Set it to Nothing first.')
        return cleaned

    def clean_kind(self):
        kind = self.cleaned_data['kind']
        status = self.instance
        if status.pk and status.kind != kind and status.kind != LeadStatus.OPEN:
            if not LeadStatus.objects.filter(kind=status.kind).exclude(pk=status.pk).exists():
                raise forms.ValidationError(f'Keep one {status.get_kind_display()} status.')
        if status.pk and status.kind != kind and kind == LeadStatus.WON and status.leads.filter(
            client__isnull=True,
        ).exists():
            raise forms.ValidationError('Leads that are not clients are in this status.')
        return kind


class LeadSourceForm(forms.ModelForm):
    class Meta:
        model = LeadSource
        fields = ['name', 'position']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', INPUT_CLASSES)


class _SettingsForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', INPUT_CLASSES)


class LeadLabelForm(_SettingsForm):
    class Meta:
        model = LeadLabel
        fields = ['name', 'color', 'position']
        labels = {'color': 'Colour'}
        widgets = {'color': forms.TextInput(attrs={'type': 'color', 'class': COLOR_INPUT})}

    def clean_name(self):
        name = self.cleaned_data['name'].strip()
        if LeadLabel.objects.filter(name__iexact=name).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f'There is a label called {name} already.')
        return name


class BlockedContactForm(_SettingsForm):
    class Meta:
        model = BlockedContact
        fields = ['value', 'reason']
        labels = {'value': 'Email or domain'}
        widgets = {
            'value': forms.TextInput(attrs={'placeholder': 'name@example.com or example.com'}),
            'reason': forms.TextInput(attrs={'placeholder': 'Unsubscribed, bounced, asked by phone…'}),
        }

    def clean_value(self):
        from .imports import website_domain

        value = self.cleaned_data['value'].strip().lower()
        if '@' in value:
            try:
                validate_email(value)
            except forms.ValidationError:
                raise forms.ValidationError('That is not an email address.') from None
        else:
            value = website_domain(value)
            if '.' not in value:
                raise forms.ValidationError('Write an email address or a domain like example.com.')
        if BlockedContact.objects.filter(value=value).exists():
            raise forms.ValidationError(f'{value} is on the list already.')
        return value
