"""Email templates: ``{{variable}}``, optional ``{{#variable}}…{{/variable}}`` blocks and ``{a|b|c}`` spin.

Order: spin first (on the template text, so a value with braces in it is never
spun), then blocks (kept only when their variable has a value), then
variables. A variable used outside a block must have a value, or rendering
stops with ``MissingVariables``: no email ever goes out with a gap in it.

The spin choices come from a seed (the lead's id), so the same lead always
gets the same wording, and a changed template keeps the same picks.
"""
import random
import re

SPIN = re.compile(r'(?<!\{)\{([^{}]*\|[^{}]*)\}(?!\})')
BLOCK = re.compile(r'\{\{#\s*(\w+)\s*\}\}(.*?)\{\{/\s*\1\s*\}\}', re.DOTALL)
VARIABLE = re.compile(r'\{\{\s*(\w+)\s*\}\}')
COMPANY_ENDINGS = re.compile(
    r'[\s,]+(ltd\.?|limited|llc|inc\.?|plc|llp|srl|s\.r\.l\.?|gmbh|co\.?)$', re.IGNORECASE,
)
# The variables every lead has; anything else comes from the app that imported it.
LEAD_VARIABLES = ('company', 'first_name', 'contact_name', 'website')
# Filled when the email goes out, from the mailbox it goes from (Settings > Mailboxes).
SENDER_VARIABLES = ('signature',)


class MissingVariables(ValueError):
    def __init__(self, names):
        self.names = sorted(set(names))
        super().__init__('Missing: ' + ', '.join(self.names))


def company_name(name):
    """ "Roof Ltd" -> "Roof", as people write it in an email."""
    name = (name or '').strip()
    while True:
        shorter = COMPANY_ENDINGS.sub('', name).strip()
        if shorter == name or not shorter:
            return name
        name = shorter


def lead_variables(lead):
    contact = (lead.contact_name or '').strip()
    website = (lead.website or '').strip()
    website = re.sub(r'^https?://(www\.)?', '', website).rstrip('/')
    return {
        'company': company_name(lead.name),
        'first_name': contact.split()[0] if contact else '',
        'contact_name': contact,
        'website': website,
    }


def clean_variables(raw):
    """What an app sends: a flat object of short texts. Raises ValueError."""
    if raw in (None, ''):
        return {}
    if not isinstance(raw, dict):
        raise ValueError('variables must be an object of texts.')
    cleaned = {}
    for name, value in raw.items():
        if not re.fullmatch(r'\w{1,50}', str(name)):
            raise ValueError(f'Variable names are letters, digits and _: {name!r}.')
        if value is None:
            value = ''
        if not isinstance(value, (str, int, float)):
            raise ValueError(f'Variable {name} must be text.')
        value = str(value).strip()
        if len(value) > 2000:
            raise ValueError(f'Variable {name} is longer than 2000 characters.')
        cleaned[str(name)] = value
    if len(cleaned) > 30:
        raise ValueError('At most 30 variables.')
    return cleaned


def spin(text, seed):
    rng = random.Random(f'{seed}')

    def pick(match):
        return rng.choice(match.group(1).split('|'))

    return SPIN.sub(pick, text)


def fill(text, values):
    """Blocks then variables. Returns ``(text, missing names)``."""
    def block(match):
        return match.group(2) if (values.get(match.group(1)) or '').strip() else ''

    text = BLOCK.sub(block, text)
    missing = []

    def variable(match):
        if match.group(1) in SENDER_VARIABLES and match.group(1) not in values:
            return match.group(0)  # left for sign(), when the mailbox is known
        value = (values.get(match.group(1)) or '').strip()
        if not value:
            missing.append(match.group(1))
        return value

    text = VARIABLE.sub(variable, text)
    return text, missing


def tidy(text):
    """No runs of blank lines or trailing spaces left where a block was dropped."""
    lines = [line.rstrip() for line in text.replace('\r\n', '\n').split('\n')]
    text = re.sub(r'\n{3,}', '\n\n', '\n'.join(lines))
    return text.strip()


def render(template, values, seed):
    """``(subject, body)`` for ``template`` with ``values``. Raises MissingVariables."""
    subject, missing_subject = fill(spin(template.subject, f'{seed}:s'), values)
    body, missing_body = fill(spin(template.body, f'{seed}:b'), values)
    if missing_subject or missing_body:
        raise MissingVariables(missing_subject + missing_body)
    return ' '.join(subject.split()), tidy(body)


def render_for_lead(template, lead, variables=None, seed=None):
    values = {**lead_variables(lead), **(variables or {})}
    return render(template, values, lead.pk if seed is None else seed)


def sign(body, signature):
    """``{{signature}}`` in ``body`` becomes the sending mailbox's signature (or nothing)."""
    pattern = re.compile(r'\{\{\s*signature\s*\}\}')
    if not pattern.search(body):
        return body
    return tidy(pattern.sub(lambda _match: (signature or '').strip(), body))


def used_variables(template):
    """The variable names a template uses, lead ones first."""
    names = []
    for text in (template.subject, template.body):
        for match in re.finditer(r'\{\{\s*[#/]?\s*(\w+)\s*\}\}', text):
            if match.group(1) not in names:
                names.append(match.group(1))
    names = [name for name in names if name not in SENDER_VARIABLES]
    return [name for name in LEAD_VARIABLES if name in names] + [n for n in names if n not in LEAD_VARIABLES]
