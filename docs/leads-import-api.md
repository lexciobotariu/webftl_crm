# Importing leads from another app

For scripts and agents that bring in leads (an audit, a web form, a scraper). Since 0.50.0.

## Connect once

The app connects like any MCP agent (OAuth 2.1 with PKCE, dynamic client registration, `https://crm-v2.webftl.com/mcp` as the resource). On the Allow page, tick only **Leads**. The access token (1 hour) and refresh token (30 days, rotated on every refresh) work both on `/mcp` and on the endpoint below. A connection can be removed under Security.

## `POST /api/leads/import`

`Authorization: Bearer <access token>` with the `leads:write` scope, `Content-Type: application/json`, one lead per call. The MCP tool `create_lead` takes the same fields and follows the same rules.

```json
{
  "name": "Roof Ltd",
  "contact_name": "",
  "email": "info@roof.co.uk",
  "phone": "01482123456",
  "website": "https://roof.co.uk/",
  "address": "Hull HU1 1AA",
  "source": "Social audit",
  "labels": ["Tier 3"],
  "about": "Facebook gets the occasional post; no Instagram, TikTok or X. Last Google review four months ago.",
  "template": "inactive",
  "variables": {"finding": "Your Facebook only gets the occasional post and I couldn't find you on Instagram, TikTok or X.", "review_ps": ""}
}
```

Only `name` is required. Any other field is refused (400), so app-specific data goes into `about` as text.

Answer (201 when created, 200 otherwise):

```json
{"lead_id": 123, "created": true, "status": "New", "skipped": null, "draft_id": 456, "url": "https://crm-v2.webftl.com/leads/123/"}
```

Rules:
- One lead per company: an existing lead with the same website domain (`www.` ignored) or the same email is updated, never duplicated. Email domains of free providers (gmail.com, outlook.com…) never count as the company.
- On an existing lead: empty fields are filled in, labels are added, the status never changes, and About is never overwritten: a different `about` is added as a note (once).
- `skipped` is set and nothing changes when the address or domain is on Settings > Do not contact (`"blocked"`), the lead is marked Do not contact (`"do_not_contact"`), or the company is already a client (`"existing_client"`).
- New leads start in the status chosen under Settings > Lead statuses > Automatically, else the first Open status. Unknown labels and sources are created.
- `draft` (optional, `{subject, body}`, plain text, no signature) becomes the lead's first email, as a draft that the team reviews on the lead page and then queues. It is never sent by the import. It is kept only when the lead has an email and nothing was written to it before (no draft, queued, sent or skipped email); otherwise `draft_id` is null. MCP: `create_lead` takes `draft_subject` and `draft_body`, and `save_lead_draft` writes or replaces the draft later.
- `template` (0.52.0, optional) is the key of an email template from Settings > Email templates, with `variables` (an object of texts) for the template's own variables, like `{"finding": "...", "review_ps": "..."}`. `company` (the lead's name without Ltd/Limited), `first_name`, `contact_name` and `website` come from the lead. The CRM writes the draft from the template; the variables stay on the draft, so switching template later keeps them. When a variable used outside a `{{#name}}…{{/name}}` block has no value, no draft is made: the answer has `missing_variables` and the lead gets a note. Send either `template` or `draft`, not both. An unknown or inactive key is refused (400) with the list of active keys. MCP: `create_lead` takes `template` and `variables`, `save_lead_draft` takes them too, and `list_email_templates` lists the active templates with the variables each uses.
- Errors: 400 `{"error": "..."}` for bad data, 401 without a valid token, 403 without the Leads scope or the Leads module, 429 over 120 requests a minute (wait for `Retry-After`).
