# Bringing leads in from another app (MCP)

For scripts and agents that bring in leads (an audit, a web form, a scraper). They use the same MCP endpoint and tools as every other agent; there is no separate REST API (`POST /api/leads/import` existed in 0.50–0.52.0 and was removed in 0.52.1).

## Connect once

The app connects like any MCP agent: OAuth 2.1 with PKCE, dynamic client registration, resource `https://crm-v2.webftl.com/mcp`. On the Allow page, tick only **Leads**. Access token 1 hour, refresh token 30 days (rotated on every refresh). The connection is listed, and can be removed, under Security.

## Calling a tool

`POST https://crm-v2.webftl.com/mcp`, Streamable HTTP, stateless: one JSON-RPC message per POST, JSON answer. Headers: `Authorization: Bearer <access token>`, `Content-Type: application/json`, `Accept: application/json, text/event-stream`. No session or `initialize` handshake is needed for `tools/call`.

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "create_lead", "arguments": {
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
}}}
```

The answer's `result.structuredContent` holds the outcome, and `result.isError` is true when the tool refused (the reason is in `result.content[0].text`):

```json
{"lead_id": 123, "created": true, "status": "New", "skipped": null, "draft_id": 456, "url": "https://crm-v2.webftl.com/leads/123/"}
```

HTTP errors: 401 without a valid token (refresh it), 403 when the person's preset does not allow connected apps, 429 over 120 requests a minute (wait for `Retry-After`). A token without the Leads scope does not see the lead tools at all (`tools/list`).

## `create_lead` rules

- Only `name` is required. App-specific data goes into `about` as text.
- One lead per company: an existing lead with the same website domain (`www.` ignored) or the same email is updated, never duplicated. Email domains of free providers (gmail.com, outlook.com…) never count as the company.
- On an existing lead: empty fields are filled in, labels are added, the status never changes, and About is never overwritten: a different `about` is added as a note (once).
- `skipped` is set and nothing changes when the address or domain is on Settings > Do not contact (`"blocked"`), the lead is marked Do not contact (`"do_not_contact"`), or the company is already a client (`"existing_client"`). Treat it as final.
- New leads start in the status chosen under Settings > Lead statuses > Automatically, else the first Open status. Unknown labels and sources are created.
- **First email, from a template:** `template` is the key of an email template from Settings > Email templates, with `variables` (an object of texts) for the template's own variables, like `finding` and `review_ps`. `company` (the lead's name without Ltd/Limited), `first_name`, `contact_name` and `website` come from the lead. The CRM writes the draft; the team reviews it on the lead page and queues it. An agent sends only with `send_lead_draft`, which needs the separate `leads:send` permission (ticked by default on the consent page; connections made before 0.55.0 have it). When a variable used outside a `{{#name}}…{{/name}}` block has no value, no draft is made: the answer has `missing_variables` and the lead gets a note. An unknown or inactive key is refused with the list of active keys.
- **Or a ready text:** `draft_subject` + `draft_body` (plain text, no signature). Send either a template or a ready text, not both.
- A draft is made only when the lead has an email and nothing was written to it before (no draft, queued, sent or skipped email); otherwise `draft_id` is null.

## All lead tools (scope)

| Tool | Scope | Arguments |
|---|---|---|
| `list_leads` | leads:read | `text`, `status`, `source`, `label`, `include_closed` (bool), `limit` (≤100), `queued` (bool: only leads with a queued email; rows then carry `send_after`) → `{leads: [...], more}` |
| `get_lead` | leads:read | `lead` (id) → contact fields, `about`, `labels`, `status`, `source`, `do_not_contact`, `is_client`, last 10 `notes`, `draft`, last 10 `emails` (direction out/in, state, reply text), `url` |
| `create_lead` | leads:write | the fields above → `{lead_id, created, status, skipped, draft_id, url}` (+ `missing_variables`) |
| `update_lead` | leads:write | `lead` + any of `name`, `contact_name`, `email`, `phone`, `website`, `address`, `next_follow_up` (YYYY-MM-DD), `labels` (replaces all). About cannot be changed: use `add_lead_note` |
| `move_lead` | leads:write | `lead`, `status` (name, case-insensitive). Won is refused: only "Convert to client" in the app |
| `add_lead_note` | leads:write | `lead`, `text` |
| `mark_do_not_contact` | leads:write | `lead`, `reason` → flags the lead and puts its email on the do-not-contact list |
| `save_lead_draft` | leads:write | `lead` + `template` and `variables`, or `subject` and `body` → writes or replaces the lead's draft. Never sends |
| `send_lead_draft` | leads:write + leads:send | `lead`, `when` (`queue`: into the send queue, goes out in the sending window one by one; `first`: at the front of the queue; `now`: at once, also when already queued; `unqueue`: out of the queue, a draft again; `skip`: dropped), `send_after` (YYYY-MM-DD: waits until that day; with `queue` on a queued email it changes the day, null clears) → `{lead, state, result, subject, to, from_mailbox, send_after, url}`. Refused for Do not contact |
| `pause_sending` | leads:send | `until` (YYYY-MM-DD, or null to send again) → nothing from the queue goes out before that day, the queue keeps its order. Admins only |
| `list_email_templates` | leads:read | → active templates: `key`, `name`, `subject`, `body`, `variables` |

Not available: deletes, estimated value/estimates, sending email.

## Suggested audit-side flow

1. For each target company with a usable email, call `create_lead` with `source: "Social audit"`, `labels` for what the team filters by (`"Tier 1"`, `"Email from list"`), the audit details as readable text in `about`, and `template` + `variables` for the first email.
2. Fill `contact_name` only when it is certain (a clear first name); without it the greeting falls back to the template's version without a name.
3. Treat `skipped` as final: do not retry or email those companies.
4. On a later re-audit, send the same company again: the CRM adds the new `about` as a note only if it changed, and adds no second draft.
