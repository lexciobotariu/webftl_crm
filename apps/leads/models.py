"""Leads: people or companies we are talking to, before they become clients.

A lead never shows in Clients. It can get estimates (``Estimate.lead``) and
emails (``ClientMessage.lead``); converting it creates or picks a client and
moves those over, and the lead stays behind as Converted with a link to it.
"""
from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone

HEX_COLOR = RegexValidator(r'^#[0-9a-fA-F]{6}$', 'Pick a colour (#rrggbb).')

class LeadStatus(models.Model):
    """A column of the leads board. Admins edit them in Settings > Leads.

    ``kind`` tells the app what a column means: Won is where a converted lead
    goes, Lost asks for a reason. There is always at least one of each.
    """

    OPEN = 'open'
    WON = 'won'
    LOST = 'lost'
    KIND_CHOICES = [(OPEN, 'Open'), (WON, 'Won'), (LOST, 'Lost')]
    # Any colour, picked like project labels (hex). The six named colours of 0.45–0.52 map to these.
    NAMED_COLORS = {
        'zinc': '#a1a1aa', 'blue': '#38bdf8', 'violet': '#a78bfa', 'amber': '#fbbf24',
        'green': '#34d399', 'red': '#fb7185',
    }
    DEFAULT_COLOR = '#a1a1aa'

    # Something that moves a lead here by itself. Each happens in one status at most.
    IMPORTED = 'imported'
    SENT = 'sent'
    REPLIED = 'replied'
    TRIGGER_CHOICES = [
        ('', 'Nothing'),
        (IMPORTED, 'New leads from apps start here'),
        (SENT, 'Moves here when the first email is sent'),
        (REPLIED, 'Moves here when they reply'),
    ]

    name = models.CharField(max_length=50)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES, default=OPEN)
    color = models.CharField(max_length=7, default=DEFAULT_COLOR, validators=[HEX_COLOR])
    position = models.PositiveIntegerField(default=0)
    trigger = models.CharField(max_length=20, choices=TRIGGER_CHOICES, blank=True, default='', db_default='')

    class Meta:
        ordering = ['position', 'pk']
        verbose_name_plural = 'lead statuses'
        constraints = [
            models.UniqueConstraint(
                fields=['trigger'], condition=~models.Q(trigger=''), name='lead_status_unique_trigger',
            ),
        ]

    def __str__(self):
        return self.name

    @property
    def is_open(self):
        return self.kind == self.OPEN

    @classmethod
    def first_of(cls, kind):
        return cls.objects.filter(kind=kind).first()

    @classmethod
    def for_trigger(cls, trigger):
        return cls.objects.filter(trigger=trigger, kind=cls.OPEN).first()

    @classmethod
    def for_imports(cls):
        """Where a lead created by an app (API or MCP) starts: the chosen status, else the first open one."""
        return cls.objects.filter(trigger=cls.IMPORTED, kind=cls.OPEN).first() or cls.first_of(cls.OPEN)


class LeadSource(models.Model):
    """Where a lead came from (Website, Referral, ...). Edited in Settings > Leads."""

    name = models.CharField(max_length=50, unique=True)
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'name']

    def __str__(self):
        return self.name


class LeadLabel(models.Model):
    """A tag on leads (Hot, Tier 1, ...). Edited in Settings > Leads; apps may add new ones when importing."""

    name = models.CharField(max_length=50, unique=True)
    color = models.CharField(max_length=7, default=LeadStatus.DEFAULT_COLOR, validators=[HEX_COLOR])
    position = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ['position', 'name']

    def __str__(self):
        return self.name


class BlockedContact(models.Model):
    """An email address or a whole domain nobody may contact. Checked when leads are imported.

    Kept apart from the lead, so it still holds after the lead is deleted.
    """

    value = models.CharField(max_length=255, unique=True, help_text='An email address, or a domain like example.com.')
    reason = models.CharField(max_length=255, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['value']

    def __str__(self):
        return self.value

    def save(self, *args, **kwargs):
        self.value = self.value.strip().lower()
        super().save(*args, **kwargs)

    @property
    def is_domain(self):
        return '@' not in self.value


class Lead(models.Model):
    name = models.CharField(max_length=255, help_text='Company, or the person when there is no company.')
    contact_name = models.CharField(max_length=255, blank=True)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=50, blank=True)
    website = models.CharField(max_length=255, blank=True)
    address = models.TextField(blank=True)
    tax_id = models.CharField(max_length=64, blank=True)
    currency = models.ForeignKey(
        'crm.Currency', on_delete=models.PROTECT, null=True, blank=True, related_name='leads',
    )
    status = models.ForeignKey(LeadStatus, on_delete=models.PROTECT, related_name='leads')
    source = models.ForeignKey(LeadSource, on_delete=models.SET_NULL, null=True, blank=True, related_name='leads')
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='assigned_leads',
    )
    # What the work could be worth, in the lead's currency. Never added up across currencies.
    value = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    next_follow_up = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    lost_reason = models.TextField(blank=True)
    labels = models.ManyToManyField(LeadLabel, blank=True, related_name='leads')
    do_not_contact = models.BooleanField(default=False, db_default=False)
    do_not_contact_reason = models.CharField(max_length=255, blank=True)
    do_not_contact_at = models.DateTimeField(null=True, blank=True)
    # The mailbox its emails go out from; empty means the default one.
    send_from = models.ForeignKey(
        'crm.Mailbox', on_delete=models.SET_NULL, null=True, blank=True, related_name='leads',
    )
    # Set by "Convert to client". The lead stays, so the history of the sale does too.
    client = models.ForeignKey(
        'clients.Client', on_delete=models.SET_NULL, null=True, blank=True, related_name='leads',
    )
    converted_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='created_leads',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [
            models.CheckConstraint(
                condition=models.Q(value__isnull=True) | models.Q(value__gte=0),
                name='lead_value_non_negative',
            ),
        ]

    def __str__(self):
        return self.name

    # The names estimates read when they copy the recipient (invoices.services).
    @property
    def bill_to_name(self):
        return self.name

    @property
    def bill_to_email(self):
        return self.email

    @property
    def is_converted(self):
        return self.client_id is not None

    def move_on(self, trigger):
        """Move to the status set for ``trigger`` (sent, replied), only forward and only while open."""
        target = LeadStatus.for_trigger(trigger)
        if target is None or self.is_converted or not self.status.is_open or target.pk == self.status_id:
            return False
        if (target.position, target.pk) < (self.status.position, self.status.pk):
            return False
        self.status = target
        self.save(update_fields=['status', 'updated_at'])
        return True

    @property
    def open_draft(self):
        return self.messages.filter(state='draft').order_by('-pk').first()

    @property
    def follow_up_state(self):
        """'overdue', 'today' or '' for the badge next to the follow-up date."""
        if not self.next_follow_up or self.is_converted:
            return ''
        today = timezone.localdate()
        if self.next_follow_up < today:
            return 'overdue'
        if self.next_follow_up == today:
            return 'today'
        return ''


class LeadNote(models.Model):
    """A note the team writes on a lead. Converting the lead copies them to the client's notes."""

    lead = models.ForeignKey(Lead, on_delete=models.CASCADE, related_name='lead_notes')
    body = models.TextField()
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='lead_notes',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']

    def __str__(self):
        return self.body[:50]
