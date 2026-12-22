import pytest

from apps.crm import templating
from apps.crm.models import EmailTemplate

pytestmark = pytest.mark.django_db


def test_signature_waits_for_the_mailbox():
    template = EmailTemplate(subject='Hi', body='Hello {{website}}\n\n{{signature}}')
    subject, body = templating.render(template, {'website': 'roof.co.uk'}, seed=1)
    assert body == 'Hello roof.co.uk\n\n{{signature}}'
    assert templating.used_variables(template) == ['website']
    assert templating.sign(body, 'Lex\nWeb FTL') == 'Hello roof.co.uk\n\nLex\nWeb FTL'
    assert templating.sign(body, '') == 'Hello roof.co.uk'
    assert templating.sign('No signature', 'Lex') == 'No signature'
