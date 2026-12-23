# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.59.0] - 2026-12-23

Two migrations (`crm.0010_send_pause`: Company.send_paused_until; `clients.0013_clientmessage_send_after`: ClientMessage.send_after), both nullable fields, nothing to backfill. No new dependencies, nothing to set in Dokploy.

### Added
- Settings > Sending > **Pause until**: for holidays. Nothing from the queue goes out before that day, for every mailbox; the queue keeps its order and sending starts again on that day. Replies you write still go out. The lead page and Settings say "Paused until …".
- **Send after** on one email: a day field next to Queue on the draft, and on a queued email ("Send after" next to Back to draft). The email waits until that day (follow-ups, someone out of office); empty clears it. Queued emails show "Queued, from 5 Jan". Back to draft clears the day.
- MCP `send_lead_draft`: `when="unqueue"` (out of the queue, a draft again), `when="skip"`, and `send_after` (YYYY-MM-DD; on a queued email with `when="queue"` it changes the day, null clears it). New tool `pause_sending(until)` (admins, scope leads:send). `list_leads(queued=true)` lists leads with a queued email and their `send_after`; `get_lead` emails carry `send_after`.

## [0.58.1] - 2026-12-22

No migrations, no new dependencies, nothing to set in Dokploy.

### Fixed
- A reply whose text is just "unsubscribe" (in a lead's thread, any subject) now marks the lead Unsubscribed, like an email with the subject "unsubscribe" already did. Only a short reply counts, so a question that mentions unsubscribing stays a normal reply.
- Settings > Mailboxes: the card is wider (up to 72rem instead of 48rem), so the Today and Status columns fit without scrolling sideways and the rows are no longer stretched tall.

## [0.58.0] - 2026-12-22

One migration (`crm.0009_mailbox_pool`), no new dependencies, nothing to set in Dokploy. After deploy: in Settings > Mailboxes turn Outreach on for contact@videoftl.com and give it its own Per day (20–30 to start), and add a signature to each mailbox.

### Added
- **Outreach pool**: lead emails go out from several mailboxes. Every mailbox with **Outreach** on (Settings > Mailboxes) takes the next email from one shared queue, at its own pace. A lead stays on the mailbox of its first email, so follow-ups and replies keep the thread and the address. A mailbox with Outreach off sends only for the leads already on it.
- Per mailbox: **Per day** limit and **Gap** in minutes (empty uses Settings > Sending), and how many went out today.
- Per mailbox **Signature**, put in an email by `{{signature}}` (templates or your own text) when it goes out from that mailbox.
- MCP `get_lead`: `mailbox` (our address the conversation is on; null before the first email), `mailbox` on each email and `from_mailbox` on the draft. `save_lead_draft` keeps the draft on the conversation's mailbox and takes `from_mailbox` for a lead's first email (refused if the conversation is on another mailbox). `send_lead_draft` returns `from_mailbox`.

### Changed
- The **Default** mailbox is gone: the old default becomes the first mailbox in the pool. Drafts of leads with no email yet are no longer tied to it, so the queue already waiting is shared too. Leads that already have emails stay on that mailbox.
- A lead's **Send from** reads "Any outreach mailbox" until its first email; the draft's From has the same choice.

## [0.57.1] - 2026-12-17

No migrations, no new dependencies, nothing to set in Dokploy.

### Fixed
- MCP `get_lead`: emails we sent or queued (`direction: "out"`) now carry `text` (the body, up to 2,000 characters) and `from` (the mailbox they go out from). Before, both were null for outgoing emails.

## [0.57.0] - 2026-12-17

No migrations, no new dependencies, nothing to set in Dokploy. Once after deploy, to bring in older emails: `python manage.py import_lead_emails` (90 days; `--days 30` for less).

### Added
- A lead's Emails tab shows every email with the lead's address, not only the CRM's own threads: a new email they send, and emails written to them in Gmail itself (in any thread). Matched by the lead's exact email address in From, To or Cc; other mail in the mailbox, drafts, spam and trash are left out. Replies move the lead like before; an email written to them in Gmail moves it as "first email sent".
- `import_lead_emails` command: brings in the emails with each lead's address from the last 90 days (replies stored as read). Safe to run again.

## [0.56.0] - 2026-12-14

No migrations, no new dependencies, nothing to set in Dokploy.

### Added
- **Queue first** on a lead's draft, next to Queue and Send now: the email goes to the front of the queue and leaves first in the next sending window (for an answer someone is waiting for, without sending outside the window). A queued email has **Move to front**.
- MCP `send_lead_draft` takes `when="first"` too.

## [0.55.3] - 2026-12-14

One data migration (leads 0010: leads with an unsubscribe email that was taken for an auto reply get Do not contact, the label and Lost). No new dependencies, nothing to set in Dokploy.

### Fixed
- Apple Mail's unsubscribe email (subject "unsubscribe", sent with `Auto-Submitted`) was stored as an auto reply, so the lead was not marked. An unsubscribe is never an auto reply now.

## [0.55.2] - 2026-12-14

One data migration (leads 0009: leads that already unsubscribed get the label and move to Lost). No new dependencies, nothing to set in Dokploy.

### Changed
- An unsubscribe (the email Gmail's or Apple Mail's "Unsubscribe" sends, subject "unsubscribe") now closes the lead like a bounce: label **Unsubscribed** (orange, created when missing), Do not contact, Lost with the reason "Unsubscribed" while it is open, and its draft or queued email skipped. Before, it was only marked Do not contact.

## [0.55.1] - 2026-12-14

One data migration (leads 0008: leads whose email already bounced get the treatment below). No new dependencies, nothing to set in Dokploy.

### Changed
- A bounce now closes the lead: it gets the label **Bounced** (red, created when missing), is marked Do not contact ("Email bounced"), moves to Lost with the reason "Email bounced" while it is open, and its draft or queued email is skipped. Before, only the address was blocked.

### Fixed
- Bounces no longer count as unread replies: not in the Leads badge in the sidebar, the "Unread replies" filter, the "n new" badge on a lead or the bold rows of its emails. Auto replies were already left out of the sidebar and now are everywhere.
- Bounces from mail security gateways (subject like "** Message blocked **", "Undeliverable", "Mail delivery failed") are recognised as bounces even when they do not come from mailer-daemon or postmaster: the email is marked Not sent and the address blocked.

## [0.55.0] - 2026-12-14

One data migration (leads 0007: connected agents that may change leads also get the new `leads:send` permission, so nothing has to be reconnected). No new dependencies, nothing to set in Dokploy.

### Changed
- "Send first" on a lead's draft is now **Send now**: the email goes out at once through Gmail, outside the queue, the sending window and the pause between emails. It counts towards the mailbox's daily limit (the queue sends fewer that day) but goes out even when the limit is reached. Do not contact and the blocked list still apply. A queued email also has Send now, next to Back to draft.

### Added
- MCP tool `send_lead_draft` (`when`: `queue` or `now`) so an agent can put a lead's draft in the queue or send it at once. It needs a new permission, "Send emails to leads" (`leads:send`): ticked by default on the consent page and given to existing connections, but it can be unticked when connecting an app that should only write drafts.

## [0.54.2] - 2026-12-13

### Changed
- Queue, Send first, Skip and Do not contact on a draft keep you on the lead: the email shows read-only with its new state (and Back to draft). J, or the arrow in the review bar, goes on to the next draft. Before, the page jumped to the next lead to review without saying so.

## [0.54.1] - 2026-12-13

### Fixed
- "Write email" and changing a draft's template showed the loader but not the draft until a refresh: they sent the browser to the same page with only a #fragment, which does not reload it. They now open the draft's own page.

## [0.54.0] - 2026-12-13

No migrations, no new dependencies, nothing to set in Dokploy.

### Changed
- **Lead page, new layout.** A fixed column on the left (own scroll) with the review bar (← K · Draft n of N · J →) as wide as the column, then Contact, About (shortened, "Show all"), Lead, Why it was lost (when lost) and Notes; the Do not contact and Became a client notices sit at its top. On the right, two tabs with their own links: **Emails** and **Estimates**. The page no longer scrolls as a whole, so the app sidebar and header stay put.
- **Emails as an inbox.** One line per email (kind icon, subject with the start of the text, status, date), filters All / Sent / Replies / Drafts. A click opens the email in the same card (From, To, Date, text, the rest of its thread, newer/older, Reply, Back to draft for a queued one). A lead with a draft to review opens on the draft. Replies count as read when opened, not when the page loads; the tab shows "n new".
- **New lead drawer:** no "Why it was lost" or "Do not contact" when creating; Labels are a dropdown with several choices, like task labels.

### Added
- Gmail's own "Unsubscribe" (our List-Unsubscribe header sends a mail with the subject "unsubscribe") now marks the lead Do not contact and keeps the request on the lead. Only senders that are leads are acted on.

## [0.53.1] - 2026-12-12

One migration in `crm` (adds `Company.email_footer`, empty). No new dependencies, nothing to set in Dokploy.

### Changed
- Lead emails no longer get the Settings > Company legal name and address added at the end. The footer is now its own field, **Email footer** in Settings > Sending (for example "WebFTL · contact@webftl.com · webftl.com"). It is added after "--" unless the message already contains it; empty adds nothing. Invoices are untouched.
- The note under the draft shows the footer that will be added, instead of the old unclear sentence.

## [0.53.0] - 2026-12-12

One migration in `leads` (lead status and label colours become hex; the six named colours are converted to the same shades, so nothing looks different). No new dependencies, nothing to set in Dokploy.

### Changed
- **Any colour for lead statuses and lead labels**, picked like project labels (the colour picker), in Settings > Lead statuses and Settings > Lead labels
- Settings > Lead statuses: the Name field no longer shrinks to nothing; the table fits without scrolling sideways

### Removed
- `POST /api/leads/import`. Apps bring leads in through the MCP tool `create_lead`, with the same token, fields and rules, like every other agent: one way in instead of two. (The endpoint also refused tokens issued for `/mcp` with 401 `invalid_token`.) `docs/leads-import-api.md` now describes the MCP calls

## [0.52.0] - 2026-12-12

Email templates for lead emails: written once in the CRM, filled in per lead. Two migrations (crm: the EmailTemplate table; clients: template, variables and "edited" on client messages). No new dependencies, nothing to set in Dokploy.

### Added
- **Settings > Email templates**: name, key (what apps send), subject and message, Active. Each shows drafts waiting, emails sent, real replies (not out-of-office or bounces) and the reply rate. A template already used is kept as inactive instead of deleted
- Template syntax: `{{company}}` (the lead's name without Ltd/Limited), `{{first_name}}`, `{{contact_name}}`, `{{website}}`, any variable an app sends (`{{finding}}`); `{{#review_ps}}…{{/review_ps}}` shows a part only when the variable has a value; `{Hi|Hello|Hi there}` picks one wording, always the same for a given lead. A variable outside a block with no value means no draft (the lead gets a "Missing: …" note), so no email goes out with a gap
- **Preview** on the template page with a real lead and the values its app sent, and "Spin again" for another combination
- **Template dropdown on the draft**: rewrites the draft from the chosen template, keeping the variables. Saving a template rewrites its drafts nobody has edited; drafts changed by hand stay as they are (marked "edited")
- Import and MCP: `template` + `variables` on `POST /api/leads/import` and `create_lead`, the same on `save_lead_draft`, and the new tool `list_email_templates`

### Fixed
- The next sending time on the lead page, the draft and Settings > Sending is shown in the sending time zone it is labelled with (it was shown in the server's time zone)

## [0.51.0] - 2026-12-12

Emails to leads from a Google Workspace mailbox: drafts to review, a send queue inside a sending window, replies back on the lead. Three migrations (crm: sending settings on the company and the new Mailbox table; clients: email states and Gmail ids on client messages; leads: "Send from" on leads and two more Automatically triggers). No new dependencies (Gmail is called with httpx, already installed).

**Dokploy:** set `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` (the Google Cloud OAuth web client, redirect `https://crm-v2.webftl.com/settings/mailboxes/callback/`), and add a schedule every two minutes (`*/2 * * * *`) running `python manage.py run_mailboxes`.

### Added
- **Settings > Mailboxes**: Connect Google signs in a Workspace mailbox (scope `gmail.modify`) and stores its refresh token encrypted. Several mailboxes; one is the default; a display name for the From line; Disconnect forgets the token and puts its queued emails back to draft. Each email the CRM sends or reads gets the **CRM** label in Gmail, so CRM emails stand apart from the rest
- **Settings > Sending**: days, hours and time zone when queued emails may go out, a daily limit per mailbox (default 20) and a random gap between two emails (default 1–3 minutes)
- **Email card on the lead page**: a draft (from an app or Write email) with To, Send from, subject and text, saved as you type. **Queue** puts it at the back of the queue, **Send first** at the front, **Skip** drops it, **Do not contact** flags the lead and blocks its address. After each one the next lead with a draft opens, and J/K walk the drafts; the leads list has an Email filter (Drafts, Unread replies)
- **Send from** on a lead picks the mailbox for it (else the default)
- **Replies come back**: every two minutes the CRM reads new mail in the threads it started, stores replies on the lead (quoted text cut off), marks out-of-office answers, and turns a bounce into a failed email plus a do-not-contact entry. An answer you write in Gmail itself is logged too. Unread replies show as a number next to Leads in the sidebar; **Reply** on the lead page answers at once in the same thread
- **Lead statuses > Automatically** gains "Moves here when the first email is sent" and "Moves here when they reply": the lead moves there by itself, only forward and only while open
- Sent emails carry the company's legal name and address under the text and a `List-Unsubscribe` header
- Import and MCP: `draft` on `POST /api/leads/import`, `draft_subject`/`draft_body` on `create_lead`, new tool `save_lead_draft`; `get_lead` shows the draft, the emails and the replies. Agents only write drafts; nothing is sent without a person pressing Queue

## [0.50.0] - 2026-12-12

Leads from other apps: an import API, labels, do-not-contact, and Leads permissions for connected agents. Two migrations in `leads`: new tables for lead labels and the do-not-contact list, new fields on leads (labels, Do not contact) and lead statuses (Automatically); the second adds the Leads scopes to apps already connected, so they keep access to everything. Nothing to set in Dokploy, no new dependencies.

### Added
- **Import leads from apps.** `POST /api/leads/import` (JSON, one lead) and the MCP tool `create_lead` share one rule: a company we already have (same website domain, or same email; free mail like gmail.com never matches) is updated, never duplicated. Empty fields are filled in and labels added; About is written only when the lead is created, and a different About sent later arrives as a note on the lead. Nothing changes when the address or domain is on the do-not-contact list (`skipped: "blocked"`), the lead is marked Do not contact (`"do_not_contact"`) or the company is a client already (`"existing_client"`). Unknown labels and sources are created by name. Answers `{lead_id, created, status, skipped, url}` (201 when created)
- The API uses the same sign-in as any MCP agent: connect the app once (Security shows it), and its bearer token works on `/mcp` and on the import endpoint
- **Choose what each agent may do.** The Allow page now lists Leads next to Tasks and Time, all ticked; untick what the app does not need (an audit script needs only Leads). Reading tasks is no longer forced. Apps connected before keep access to everything
- **Lead tools on MCP:** `list_leads`, `get_lead`, `create_lead`, `update_lead`, `move_lead`, `add_lead_note`, `mark_do_not_contact`. No deletes, no money (estimated value and estimates stay out), nothing is sent to a lead. Agents do not rewrite About; they add notes
- **Lead labels** (Settings > Lead labels): name and colour, picked in the lead drawer, shown on board cards and in the list (three, then "+N"), and a Label filter on the leads page
- **Do not contact**: a tick (and why) in the lead drawer, shown on the lead, its card and in the list. Ticking it also puts the email on the new **Settings > Do not contact** list of addresses and whole domains, which stays after the lead is deleted
- **Lead statuses > Automatically**: pick the status where leads from apps start (one at most, Open only). Without one they start in the first Open status. Apps never move an existing lead

## [0.49.1] - 2026-12-10

Repeat fills the dates (CRM-8). No migrations, nothing to set in Dokploy, no new dependencies.

### Changed
- Setting **Repeat** on a task that has no due date (in the task drawer or on New task) now dates it: **Start date** and **Due date** become the series' first date (today when today is one of its dates, otherwise the next one, e.g. 1 Jan for "every month on day 1" set on 10 Dec). The task counts as that date's task, so the first copy comes on the date after it and never twice for the same date. A start date already set earlier is kept; a task that already has a due date keeps its dates as before. Changing Repeat on a task already in a series never moves its dates. The drawer shows the new dates at once and the toast says when the task is due
- A copy of a task without a due date is due on its own date (Start = Due), instead of having no due date. Copies of a task with a due date keep the same gap between start and due as before

## [0.49.0] - 2026-12-10

Any MCP agent can connect, not only Claude (CRM-7). One migration (adds `source_name` to task activity and time entries; no data changed). No new dependencies. Nothing required in Dokploy: `MCP_PUBLIC_REGISTRATION` defaults to True.

### Added
- **Open client registration for agents.** Grok, Cursor and other MCP clients register themselves (RFC 7591) and connect at `/mcp` like Claude. Accepted callback addresses: any https site, http on localhost, and desktop app schemes from `MCP_REDIRECT_SCHEMES` (default `cursor,vscode,vscode-insiders,windsurf`). Never `javascript:`, `data:`, `file:`, plain http outside localhost, wildcards, fragments or credentials in the address. Registering grants nothing: the person still signs in with two-factor, needs **Use from Claude** in their preset, and presses Allow
- **"via Grok Bot"** in task activity and the work log: each change made through MCP shows the connected app's own name. Older rows keep showing "via Claude"
- `MCP_PUBLIC_REGISTRATION=False` in Dokploy goes back to the previous rule (only Claude, loopback and `MCP_EXTRA_REDIRECT_URIS`)
- `manage.py cleanup_mcp_clients`

### Changed
- A refused registration now answers 400 `invalid_redirect_uri` (or 429 when over a limit) with the reason, instead of the generic 401 "Authentication required to register a client"
- Limits: 20 registrations an hour per IP (as before), and at most 200 registered clients nobody has allowed. Those are deleted after a day, on the next registration (or with the command above)
- Changing a client's registration (RFC 7592) follows the same address rules
- The Allow page says changes show "via" the connecting app's name

## [0.48.2] - 2026-11-30

Layout fix (CRM-6). No migrations, nothing to set in Dokploy, no new dependencies.

### Changed
- The **Properties** sidebar on the full task page is wider (384px on wide screens, 320px below 1280px, was 288px), so names, dates, Repeat and Time fit as they do in the task drawer instead of being cut off. It keeps the same Properties rows as the drawer

## [0.48.1] - 2026-11-19

Layout follow-up to 0.48.0. No migrations, nothing to set in Dokploy, no new dependencies.

### Changed
- **Repeat** shows as property rows like the others: Repeat, Every, On (weekdays) or On day, and Until, each with its label on the left. Until is a date in a dropdown, like Due date. In the task drawer every change saves at once
- The client **Vault** card looks like Projects and To-Dos (count next to the title) and has one accent **Add entry** button; Login or Note is chosen in the drawer
- **Add contact** on the client profile is an accent button, like Add Project

## [0.48.0] - 2026-11-19

**Services is removed**: a maintenance contract is now a normal project with start and end dates, a recurring invoice on that project (Invoices > Repeat, with the project in the header) and tasks that **repeat**. Clients get a **Vault** for logins and private notes. Six database migrations; projects, tasks, logged time and recurring invoices are kept:
- `accounts.0018_access_vault` adds the Vault permission (on for the Admin preset only) and drops the Services one.
- `vault.0001_initial` adds the vault tables. `vault.0002_from_sites` turns every site into a Note (address, who built it, platform, hosting, domain and SSL dates, admin and repository links, notes) and every site login into a Login called "site · label", in the site's client's Vault. Usernames, passwords and notes are copied still encrypted, never decrypted on the way.
- `tasks.0030_repeat_from_task`: a repeating series now copies its latest task. The latest task of each series loses the date in its title ("Checks November 2026" becomes "Checks"); a series that has no task yet gets its first task now, for its first date, from the old settings (sub-tasks, assignee, labels, ...); a paused series is ended (its tasks stay). `tasks.0031_repeat_schedule_only` then drops the old settings from the series.
- `maintenance.0005_remove_services` drops services, service types, overages, reports, sites and site logins, after the move above.

Nothing to set in Dokploy (the daily `create_recurring_invoices` schedule creates the repeating tasks), no new dependencies.

### Added
- **Repeat** in a task's Properties (drawer, full page and New task): never, or every N days, weeks (on chosen days), months (on day N or the last day) or years, until an optional date. On each date the daily job copies the latest task of the series: title, description, assignee, priority, estimate, billing, labels and sub-tasks (unticked), in the first column, due as many days after its start as the task it copies. It comes even if the previous one is still open; dates missed while the project is not Active are skipped. Changing Repeat on any task of the series changes the series; "Stop repeating" ends it and keeps the tasks
- **Vault** tab on the client page: Logins (address, username, password) and Notes, encrypted. Passwords and notes show only on "Show" or "Copy password", and each time is logged with who and when (also when the edit form is opened). Seen only with the new Vault permission (Admin by default). Never in search, Claude (MCP), the client portal or emails

### Removed
- **Services**: the Services page and sidebar link, the client Services and Sites tabs (sites and logins are in the Vault now), service types in Settings, the dashboard Services card, included hours and extra-hour billing, the monthly client report (and its portal section), renewal and domain/SSL reminders. Old `/services/` and `/maintenance/` links open Projects
- The separate recurring-task list and drawer (Tasks > Recurring, "Make recurring"): Repeat on the task replaces them

## [0.47.0] - 2026-11-19

**Maintenance becomes Services**, and **recurring tasks** on any project. Five database migrations, all keeping existing data:
- `accounts.0017_access_services` renames the Maintenance permission to Services; presets keep their choice.
- `maintenance.0002_services` renames the plan, overage and report tables and adds service types. Every service, site, login, overage and report keeps its row and id. The app keeps its `maintenance` label.
- `tasks.0029_recurring_tasks` adds recurring tasks.
- `maintenance.0003_checks_to_recurring_tasks` gives existing services the type "Maintenance" and turns each service's checks into a recurring task "Checks" on its project, continuing from the next period. The checks tasks already created are linked to it.
- `maintenance.0004_remove_checks` then drops the old checks tables.

Nothing to set in Dokploy (the daily `create_recurring_invoices` schedule also creates recurring tasks), no new dependencies.

### Added
- **Recurring tasks** on any project (Tasks > Recurring, and on a service's page): title, description, sub-tasks, status, assignee, priority, estimate, billing and labels for each new task. It repeats every N days, weeks (on chosen days), months (on day N or the last day) or years, from a start date to an optional end date, with a due date N days after each task is created. The daily job creates each task even if the previous one is still open; dates missed while paused or while the project was not Active are skipped. "Create now" makes the current period's task at once; pause, edit and delete from the list (deleting keeps the tasks it created)
- **Make recurring** in the task drawer opens a recurring task filled in from that task
- **Service types** in Settings > Services: name, description, billing, price, included hours, extra-hour price and a checklist. Picking a type in New service fills these in; the checklist becomes a monthly recurring task on the new service's project

### Changed
- **Maintenance is now Services** (`/services/`; old `/maintenance/` links redirect): the sidebar, client tab, dashboard card, permission, command palette, portal ("Service reports") and report emails all say Services. A service can be maintenance, social media, content or anything else billed regularly; sites stay optional
- The service page's **Checks** section is replaced by **Recurring tasks**, showing each rule with its schedule, next date and its latest tasks (Done, Overdue or their status). Pausing a service pauses its recurring tasks (its project goes On hold); ending it stops them
- The monthly report lists the month's recurring tasks that have sub-tasks (e.g. "Checks · November 2026") with each sub-task done or not

### Removed
- The checks list and its "Create this period's task" button on the service page (now a recurring task)

## [0.46.1] - 2026-11-19

Maintenance plan page follow-up. No migrations, nothing to set in Dokploy, no new dependencies.

### Changed
- The plan page's sections (details, hours, open tasks, checks, reports, invoices) now reload by themselves when the plan's tasks or time change: from another tab, a colleague, Claude (MCP), or the task drawer opened on the page. They use the same live connection as the task pages (`static/js/live.js`, new `data-live-section`), and wait while you are typing a check
- Adding or removing a check and "Create this period's task" update every section at once and confirm in a message ("Created WEBS-12: Checks November 2026", or that this period's task already exists)
- A plan's project now takes the plan's start date and its renewal or end date as its deadline, when the plan is created, edited or renewed automatically

### Fixed
- "Create this period's task" also created the due checks tasks of other plans; it now creates only this plan's task

## [0.46.0] - 2026-11-19

**Maintenance**: agreements to look after a client's sites, whether we built them or someone else did. Two database migrations (`maintenance.0001_initial`, `accounts.0016_access_maintenance`): they add the maintenance tables and a new preset permission; nothing existing changes. Only the Admin preset gets the new Maintenance permission. Nothing to set in Dokploy (the daily `create_recurring_invoices` schedule now also runs the maintenance work), no new dependencies.

### Added
- **Maintenance** in the sidebar (`/maintenance/`), for presets with the new **Maintenance** permission (on for Admin, off for the others and for new presets). The list shows each plan's client, sites, hours used this month, price, renewal and status (Active, Paused, Ended)
- **Sites** on a client (new **Sites** tab): address, built by us (with our project) or by someone else (with their name), platform, hosting, registrar, **domain expiry**, **SSL expiry**, admin address, repository and technical notes
- **Logins** on a site (hosting, admin, FTP, ...): username, password and notes are stored **encrypted** and the password is shown only when you click "Show password"
- **Maintenance plans** on a client (new **Maintenance** tab): sites covered, what it covers, start date, renewal or end date (renews automatically for N months, or ends), reminder days, price per billing period (monthly, every 3 months, yearly), **hours included each month** (0 = no limit) and the price of an extra hour. Unused hours do not move to the next month
- Each plan gets **its own project** (fixed price, so its time is never billed again by the hour). Its tasks, timer, notes and Claude (MCP) work as on any project; time logged there fills the plan's **hour bar** (amber from 80%, red past 100%). Pausing a plan puts the project On hold, ending it marks it Finished
- **Repeating invoice** from the plan: creates the first draft with the plan's price and repeats it like "Repeat". Drafts stop while the plan is paused or ended
- **Add extra hours to invoice**: puts the month's hours past the included ones on the plan's newest draft (or a new draft) at the extra-hour price, once per month
- **Checks**: a checklist per plan (e.g. update plugins, test backup). At the start of each month (or quarter, or year) the daily job creates one task "Checks November 2026" with a sub-task per check in the plan's project. "Create this period's task" makes it at once. This is the only place where tasks are created on a schedule
- **Monthly report** per plan: hours used against included, tasks worked on or closed in the month with their hours, the checks, and an introduction you write. Download it as a PDF or **email it** to the client (logged on the Messages tab); once emailed it also shows in the **client portal** under "Maintenance reports"
- Dashboard: **Maintenance** card with renewals within the reminder period, plans at 80% of their hours or more this month, and domains or certificates expiring within 30 days
- The daily job renews plans past their renewal date (by their term) and ends those that do not renew
- Command palette (Ctrl K): "Maintenance"

## [0.45.0] - 2026-11-19

**Leads** (CRM-4): keep prospects apart from clients, send them an estimate with an online Accept link, and turn them into a client when they say yes. Five database migrations (`leads.0001_initial`, `leads.0002_seed_statuses_and_sources`, `invoices.0011_estimate_lead_and_online_link`, `clients.0010_clientmessage_lead`, `accounts.0015_access_leads`): they add the leads tables with default statuses and sources, and empty columns on estimates and messages; existing estimates keep their client and are unchanged. Only the Admin preset gets the new Leads permission. Nothing to set in Dokploy, no new dependencies.

### Added
- **Leads** in the sidebar (`/leads/`), for presets with the new **Leads** permission (on for Admin, off for the others and for new presets). Leads are not clients: they do not show in Clients, client search or client pickers
- A lead has a company or person name, contact, email, phone, website, address, tax ID, currency, **status**, **source**, **assignee**, **estimated value**, **next follow-up** date and notes
- **Board** (one column per status, drag a card to move it, totals per currency) and **list** (filters for status, source, assignee, due follow-ups; 25 per page). The board shows open leads and those closed in the last 30 days
- Settings > Leads: **Lead statuses** (name, colour, Open/Won/Lost, order) and **Lead sources**. Defaults: New, Contacted, Proposal sent, Won, Lost; Website, Referral, LinkedIn, Email, Other. A Lost lead has a reason field, and its page offers "Add the reason" until one is set
- **Estimates for a lead**: "New estimate" on the lead page uses the same EST numbers, editor, PDF and email as a client's. The estimate list shows a Lead badge in the "For" column
- Estimates: optional **Introduction** (Markdown), printed above the lines in the PDF and shown on the online page and in the client portal
- **Online link** for each sent estimate (`/e/<id>/<secret>/`), included in the estimate email. The client reads the estimate, downloads the PDF and **accepts** (typing their full name and ticking a box) or **declines**. The name, date and IP are stored and a note plus an email go to the company. The link stops working after "Valid until"; "New link" on the estimate makes the old one stop working
- **Convert to client** on the lead page: creates a new client from the lead or adds it to an existing one (same currency), moves its estimates, notes and emails there, and can create a project. The lead stays as Won with a link to the client. An accepted lead estimate can be converted to an invoice in one step: convert the lead, then invoice
- Dashboard: **Follow-ups** card with your leads (and unassigned ones) due in the next 7 days, overdue first
- Command palette (Ctrl K): "Leads"

### Changed
- An estimate for a lead must be converted to a client before it can become an invoice
- A currency used by a lead cannot be deleted

## [0.44.0] - 2026-11-19

**My Tasks, To-Dos and My Time, simplified.** No database migrations, nothing to set in Dokploy, no new dependencies.

### Added
- My Tasks: **Due date** filter (Any, Overdue, Today, This week, Next week, No due date). Today and This week mean "due by then", so overdue tasks stay in them. It is remembered with the rest of the view and counts in the Filter badge. The project Tasks page has the same filter
- My Tasks: **Group by Due date** (Overdue, Today, This week, Next week, Later, No due date). Inside each group the earliest due comes first. Weeks run Monday to Sunday
- **To-Dos** has its own page and sidebar entry (`/todos/`), with the number of open to-dos next to it. It shows for everyone with the To-Dos permission

### Changed
- My Tasks is only the task list: the To-Dos tab is gone. Old `/tasks/my/todos/` links open the To-Dos page, and the dashboard's "View all" goes there too
- **My Week is now My Time**, a normal sidebar entry instead of a sub-item under My Tasks. It is the same timesheet (week or month, grouping, CSV) at the same address; the project's "Time Tracking" link still opens it
- Command palette (Ctrl K): "To-Dos" and "My Time" instead of "My Week"

## [0.43.1] - 2026-11-19

**Invoice PDF: nothing cut off any more.** No database migrations, nothing to set in Dokploy, no new dependencies.

### Fixed
- Bill to, Invoice details and Payment details: a long company name, address, email or project wraps onto more lines and the row grows, instead of ending in "…". The column line and the row lines run the full height of the taller row
- "Payment terms" ran past the column line in the PDF: the Invoice details label column is wider (36mm), so every label fits on one line also in DejaVu Sans, the font the server draws PDFs with. Bill to and Payment details keep 30mm labels, so their values have more room
- The Bill to email can wrap after the @ instead of breaking mid-word

## [0.43.0] - 2026-11-15

**Bank accounts on invoices** (CRM-3): save the company's bank accounts in Settings and choose on each invoice which one is printed. Two database migrations (`crm.0005_bank_accounts`, `invoices.0010_invoice_bank_account`), both only add a table and empty columns; existing invoices get no bank details and print as before. Nothing to set in Dokploy, no new dependencies.

### Added
- Settings > **Bank accounts**: several accounts, each **UK** (beneficiary, bank, sort code, account number) or **International** (beneficiary, bank, SWIFT/BIC, IBAN), with an optional currency. Light checks catch typing errors: sort code 6 digits (shown 12-34-56), account number 8 digits, SWIFT/BIC 8 or 11 characters, IBAN checksum. Spaces and dashes are accepted and stored compact
- **Default per currency**: one account per currency can be the default, and a default with no currency is the fallback. New invoices get the default for the client's currency; changing the invoice's client to another currency moves it to that currency's default
- Invoice editor: **Bank account** selector in the header ("No bank details" leaves the block out)
- Invoice print page and PDF (download, email attachment, client portal): **Payment details** box with "Reference: INV-xxxx" at the bottom left, next to the Summary. A sent invoice's page shows the same details
- Invoice and estimate PDFs: footer with "Page X of Y", 2cm from the bottom edge like the top margin
- Repeats: each new draft keeps the template's account; if that account was archived, it gets the currency default. "Convert to invoice" on an estimate uses the currency default. Estimates themselves carry no bank details

### Changed
- **Settings reorganized** (CRM-2): a menu on the left groups the sections (**Company**: Company details, Appearance · **Billing**: Bank accounts, Currencies · **Integrations**: File storage) and each section has its own page (`/settings/` opens Company details; old `/settings/#storage` and `#bank-accounts` links open their page). Cards now have their own surface, an icon and a one-line description, with Save in a footer; saving shows a short "saved" note. Below 768 px the menu becomes a scrolling row above the page
- **New invoice and estimate design** (CRM-1), the same on the print page and every PDF: company and a large "INVOICE"/"ESTIMATE" title at the top; bordered boxes on a two-column grid (Bill to + Invoice details, lines, Payment details/Notes + Summary) whose lines line up with the item table's columns; every detail row the same height; Invoice details adds **Payment terms** (days between issue and due date). Neutral colours, the platform accent only on the title and on what the client has to pay (Balance due, or the estimate's Total)
- An invoice copies the account's details. Drafts follow later edits to the account; a sent invoice keeps the details it was sent with (they are locked with the rest of the invoice)
- An account used on an invoice cannot be deleted, only archived (it then leaves the selector and stops being a default; Restore brings it back). A currency used by a bank account cannot be deleted

## [0.42.1] - 2026-11-13

**Claude can check the CRM connector again**: adding the connector in claude.ai stopped at "Couldn't determine how this server signs in". No database migrations. In Dokploy, `ALWAYS_HTTPS=True` and `USE_X_FORWARDED_PROTO=True` must be set (done on 2026-11-13) so the sign-in addresses Claude reads are `https://`.

### Fixed
- `/mcp` accepted only requests without an `Origin` or from the app itself, so a request from Claude's web app (`https://claude.ai`, `https://claude.com`) got a 403 instead of the 401 that points to the sign-in metadata. Those two origins are now allowed; the bearer token still decides who gets in
- `/mcp` answers the CORS preflight (`OPTIONS`) for those origins and lets them read `WWW-Authenticate`, so the connector check can also run from the browser

## [0.42.0] - 2026-10-31

**Finishes the move to htmx 4**: the app now uses htmx 4's own morph, partials and `HX-Trigger` timing, and the htmx 2 leftovers are gone. Nothing changes for people using the app. No database migrations, nothing to set in Dokploy.

### Changed
- Whole-view reloads (task list and board refresh, live drawer and task page) use htmx 4's built-in `outerMorph` with htmx's official `alpine-compat` extension (same htmx 4.0.0 package, pinned with SRI), which keeps Alpine state such as collapsed groups. Alpine's morph plugin and `static/js/morph.js` are removed: one dependency less
- `HX-Trigger` events now fire the htmx 4 way: after the swap has settled, from the element that sent the request. The work log edit sends `HX-Trigger` instead of `HX-Trigger-After-Settle`, which htmx 4 no longer knows; `static/js/htmx-events.js` no longer re-implements either
- Partials (`<hx-partial>`) where a response only fills in something whose markup lives elsewhere: the invoice line amount and error cells, the error line under "Add status", removing a deleted notification. Whole elements with an id (counters, totals, timer, notification rows) stay out of band. The rule is in `docs/ui-patterns.md` ("htmx 4: morph, out-of-band and partials")
- The sub-task counter is rendered by one template on the page and in out-of-band answers
- The Tasks toolbar is recognised by `HX-Source` only; the htmx 2 `HX-Trigger` fallback is removed
- `scripts/htmx_smoke.py`: five more checks (morph of the view, morph of the drawer, timer Start/Stop, Add status errors, inbox read/delete), and the autosave check also looks at the line amount cell; 29/29 pass

## [0.41.0] - 2026-10-31

**htmx 2 → htmx 4.** The app should work as before; the changes below are what htmx 4 needed. No database migrations, nothing to set in Dokploy. To go back to htmx 2, revert this release alone; the preparation in 0.40.1–0.40.3 stays.

### Changed
- htmx 2.0.11 → 4.0.0 (pinned with SRI). Its settings are in one `<meta name="htmx-config">` in `base.html`: error answers (4xx/5xx) are still shown only in the toast, never put into the page; Back loads the page again (as the task list already did); requests have no time limit, as before (htmx 4 would stop them after 60 seconds)
- htmx 4 passes attributes from a parent element only when they are marked `:inherited`. `<body>` marks the three that every request needs: the CSRF header, the global spinner and `hx-sync="queue last"`
- `hx-sync="queue last"`: a second change made while the first is still saving now waits for it and then saves the latest state. Without it htmx 4 would have kept the second change and dropped any later one, so in the invoice editor a line changed three times quickly would have been saved with its second value (caught by the new browser check)
- `static/js/htmx-events.js` listens to htmx 4's events. The rest of the app is unchanged: same `request:*` / `swap:*` events, and `HX-Trigger` events still fire before the swap, from the element that sent the request, as in htmx 2
- `static/js/morph.js` registered the htmx 4 way; it still uses Alpine's morph plugin, which keeps Alpine state
- Removed attributes htmx 4 dropped (`hx-ext`, `hx-disinherit`, `hx-history`); `hx-disabled-elt` is now `hx-disable` (the Send button in the invoice email drawer)
- The search field on the Tasks page updates the filter badge itself; it used to inherit that from the toolbar
- Two click filters (task row, description) no longer use a `]` inside the filter, which htmx 4 reads as the end of it
- `scripts/htmx_smoke.py`: three more checks (Create more, the CSRF and tab headers, invoice autosave); 24/24 pass on htmx 4

## [0.40.3] - 2026-10-31

Second step towards htmx 4. Nothing changes for people using the app.

### Changed
- New `static/js/htmx-events.js`: the only file that knows htmx's event names and details. It turns them into the app's own events (`request:start`, `request:end`, `swap:before`, `swap:after`, `swap:done`, `response:error`, `request:fail`, `request:config`), which the rest of the JavaScript listens to. htmx 4 renames these events, so the switch will change this one file
- The 55 `hx-on::after-request` / `hx-on::config-request` handlers in the templates are gone (htmx 4 never fires them). Opening the drawer, resetting or hiding a form, emptying a file field and removing an "empty" message after success are now declared with `data-after-success`, `data-after-success-remove` and `data-after-request`; Alpine forms listen to `@request:start` / `@request:end`
- `scripts/htmx_smoke.py` checks four more screens (Add to-do, project labels, Log time, inbox J/K): 21 checks, all passing on htmx 2

## [0.40.2] - 2026-10-31

### Changed
- **Django 5.1.4 → 5.2.18 (LTS, security fixes until April 2028).** Django 5.1 stopped receiving security fixes in December 2025. No database migrations; Django 5.2 needs PostgreSQL 14 or newer (production runs 18)
- `django-htmx` 1.27.0 → 1.29.0 (needs Django 5.2): reads htmx 4's `HX-Source` header as `request.htmx.source`, now used to recognize the task toolbar

## [0.40.1] - 2026-10-31

First step towards htmx 4. Nothing changes for people using the app.

### Changed
- htmx 2.0.4 → 2.0.11, the latest 2.x (bug fixes only)
- The task list recognizes its toolbar both by the header htmx 2 sends (`HX-Trigger`) and by the one htmx 4 sends (`HX-Source`), so saved views keep working through the switch
- Reordering sub-tasks also accepts the ids as one comma-separated value, which is how htmx 4 sends a list
- New `scripts/htmx_smoke.py` (see CONTRIBUTING): a browser check of the htmx screens, run before and after each step of the htmx 4 move. Playwright stays out of `requirements-dev.txt`, like for the screenshots
- The CSRF token is also in a `<meta name="csrf-token">` tag; the description Preview reads it from there instead of from `<body hx-headers>`, which htmx 4 changes

## [0.40.0] - 2026-10-30

### Changed
- **Editing in the task drawer updates only that row** of the list or board behind it, instead of reloading the whole view. The scroll position and the row selected with the keyboard stay put. When the edit moves the task (another group or place, or out of the view), the whole view reloads as before
- **Live updates touch only the rows that changed.** When a colleague or Claude (MCP) edits a task, other open tabs refresh just that row or card. A new task, a deleted task or a new status still reloads the list or board, since rows move and counts change
- **Reloads change only what differs** (Alpine's morph plugin, new script `@alpinejs/morph` 3.17.1): the list or board after an edit, the open drawer and the task page when someone else changes the task. Focus, scroll and open panes survive, and panels hidden by the page no longer reappear after a reload (the cause of the empty box fixed in 0.38.1)

## [0.39.0] - 2026-10-28

### Features
- **Billable when creating a task:** the New task drawer has a Billing switch in Properties, so a task can be created non-billable from the start. It starts on (billable), as before. The full-page edit form has the same switch

### Changed
- "Create more" keeps the Billing choice of the task just created, next to State, Priority and Assignee (kept as before)

## [0.38.1] - 2026-10-28

### Fixed
- **Empty box under the description:** after creating a task with "Create more" on, the fresh drawer showed an empty bordered box under the description (the Preview pane, shown while the Write tab was selected). htmx put the new pane's style back after Alpine had hidden it; the pane now starts hidden on its own. The same could happen to the comment box when a task drawer reloaded by itself

## [0.38.0] - 2026-10-25

### Features
- **Task pages update live.** The task list and board (project and My Tasks), the task page and the open task drawer update by themselves when someone else changes a task: a colleague, Claude through MCP, the GitHub webhook. No more refreshing. The rows and cards that changed light up for a moment. While you are typing, have a menu open, have an unsent comment or are dragging a card, the update waits until you are done, so nothing you type is lost. Your own changes do not reload the tab you made them in; your other tabs follow along

### Changed
- **Server:** the app now runs under ASGI (gunicorn with uvicorn workers) instead of plain WSGI gunicorn, so a page can keep a connection open without tying up a worker. Ordinary pages work as before. Database connections are no longer kept between requests (`conn_max_age` 0), as ASGI requires
- Live messages travel between server processes through Postgres `LISTEN/NOTIFY`: no new service. Setting `REDIS_URL` switches them to Redis pub/sub
- Under `runserver` there are no live updates; the README shows how to run the ASGI server locally

## [0.37.2] - 2026-10-25

### Changed
- **Claude (MCP): how Claude writes in the CRM.** The instructions the CRM gives every connected Claude now say: write tasks and comments in the first person, as the signed-in person (never "Lex asked…" or a retelling of the chat); when the scope changes, update the description and subtasks instead of commenting; comment only for a result, a blocker or a decision colleagues need, usually once when the work is done, without progress notes; write in the task's language. The `add_comment` tool description says the same

## [0.37.1] - 2026-10-25

### Fixed
- **Claude connector address:** Security → Connected apps showed `http://…/mcp`, and the sign-in addresses Claude reads (OAuth metadata), task links returned to Claude and portal emails were built with `http://` too, because the proxy in front of the app forwards the scheme as http. New `ALWAYS_HTTPS` setting (on by default in `docker-compose.dokploy.yml`) makes every link the app builds use `https://`

## [0.37.0] - 2026-10-25

### Features
- **Work on tasks from Claude (MCP).** Add `https://<your domain>/mcp` as a custom connector in claude.ai, the Claude apps or Claude Code. A window opens on the CRM: sign in with two-factor, choose what Claude may do (always read tasks; optionally change tasks and use the timer) and press **Allow**. Claude can then list projects, search and read tasks, create and update tasks (assignee, priority, dates, estimate, billable), move them between statuses, add, remove and create labels, comment, add and tick subtasks, start and stop the timer, log time, and **start work** (take the task, move it to In Progress, start the timer) or **finish work** (stop the timer, move it to Done). It cannot delete anything or see invoices and salaries
- Everything done through Claude uses the person's own permissions and shows **via Claude** in the task activity and work log
- **Security → Connected apps** lists what is connected, when it was last used and what it may do, with **Disconnect**. It also shows the connector address
- **Tasks → Use from Claude** in permission presets, off by default (on in the built-in Admin preset); admins always have it

### Fixed
- Signing in now returns to the page that asked for it (for example a link to a task opened while signed out) instead of always landing on the dashboard

### Security
- OAuth 2.1 authorization server (django-oauth-toolkit 3.4): authorization code with PKCE (S256), access tokens of one hour, refresh tokens rotated on every use with reuse detection, tokens stored hashed and bound to the `/mcp` address, codes valid one minute. Clients register themselves (RFC 7591), but only with Claude's callback addresses or a loopback address, at most 20 registrations per hour per IP. The `/mcp` endpoint refuses tokens in the URL and calls from other websites, and allows 120 calls per minute per connection

## [0.36.1] - 2026-10-25

### Fixed
- **Labels:** adding a label whose name the project already has (in any letter case) now says so instead of failing with a server error

### Changed
- Creating a task, changing several of its fields at once, adding or removing a label, creating a label, finding a task by its id (`CUST-12`) and "start / finish work" are now one service each in `apps/tasks/services.py`, with the same permission checks as the screens. The new-task drawer and the project label form use them. Groundwork for controlling tasks from Claude (MCP); nothing changes on screen

## [0.36.0] - 2026-10-25

### Features
- **Client portal** at `/portal/`. A client contact signs in without a password: they type their email and get a link that works once, for 15 minutes; after that they stay signed in for 30 days in that browser. They see their projects (not cancelled ones), the invoices and estimates that were sent to them with the PDFs and what is still to pay, and the emails you sent them. Internal notes, drafts and cancelled invoices never show
- **Accept or decline an estimate** from the portal. The answer is recorded on the estimate, logged as a note in the client's Messages and emailed to the company email from Settings
- **Portal access** per contact: tick it in the contact drawer (an email is required), then **Send portal invite** on the client's profile. The contact list shows who has access, when they were invited and when they last signed in. Unticking access, changing the contact's email or archiving the client ends their portal session at once

## [0.35.0] - 2026-10-25

### Features
- **Dashboard money row** for people with access to invoices: **To collect** (sent invoices not fully paid), **Overdue**, **Paid this month** (payments recorded since the 1st) and, for those who see everyone's time, **Not invoiced yet** (billable hours on hourly projects with their approximate value). Amounts stay per currency. The first two open the invoice list already filtered
- **Deadlines** on the dashboard: your open tasks that are late or due in the next 7 days, and open projects whose deadline is in the next 14 days or has passed
- **Overdue invoices** list on the dashboard, oldest due date first
- **Two-factor code in six boxes** at sign-in, re-authentication and setup: each digit has its own box, the cursor moves to the next box by itself, Backspace goes back, a pasted or autofilled code fills all boxes, and the form submits when the last digit is typed. "Lost your phone? Use a recovery code" switches to a single field for a recovery code

## [0.34.1] - 2026-10-25

### Fixed
- **Two-factor setup:** the key and QR code stay the same from the first load until setup succeeds. Before, every load of the page (a refresh, a second tab, a browser preload) made a new key, so a phone that scanned the earlier one got "Incorrect code" and a new QR code
- Codes from the 30 seconds before or after are accepted too, for a phone or server clock that is slightly off
- While an admin still has to set up two-factor sign-in, the sidebar shows only Security and Logout instead of links that all lead back to the setup

### Changed
- New task attachments are stored in one folder per task, `projects/<project id>/tasks/<task id>/`, with a short random prefix on the file name, so the bucket is easy to browse and two files with the same name never meet. Files uploaded before keep their place and still open
- Long file names are kept up to 255 characters of path instead of 100

## [0.34.0] - 2026-10-25

### Features
- **Two-factor sign-in:** under **Security** (bottom of the sidebar) anyone can turn on a code from an authenticator app (Google Authenticator, Microsoft Authenticator, 1Password, Authy). Signing in then asks for the 6-digit code after the password
- Turning it on also creates 10 one-time **recovery codes** to show or download, for signing in without the phone. New codes can be created at any time; the old ones then stop working
- **Admins must use it.** An admin without it is taken to the setup page before anything else, and cannot turn it off
- Lost both the phone and the recovery codes: `python manage.py reset_two_factor <email>` removes that person's two-factor sign-in so they can set it up again. As a last resort for admins, `REQUIRE_ADMIN_2FA=False` in the environment lifts the rule

## [0.33.0] - 2026-10-25

### Features
- **Settings > File storage:** keep uploaded files in an S3-compatible bucket (Amazon S3, Cloudflare R2, Backblaze B2, Hetzner, DigitalOcean, MinIO). Enter the endpoint, region, bucket, keys and an optional folder. Saving first writes, reads back and deletes a small test file, and nothing is saved if that fails. The secret key is stored encrypted and never shown again
- While files are still on the server disk in production, Settings warns that they are lost on every deploy
- **Task attachments** now open through the app, which checks that you may see the task. From a bucket you get a short-lived private link; the bucket itself stays private
- Whoever can edit a task can remove an attachment (× on hover). Deleting an attachment or its task also deletes the stored file

### Fixed
- Attachment links no longer 404 in production, and files can no longer be fetched by anyone who has the link
- Files saved on the server disk before a bucket was connected still open
- "No attachments yet" disappears after the first upload
- PDFs, images and text open in the browser; other files (Word, Excel, zip, CSV) download

## [0.32.1] - 2026-10-11

### Changed
- **New task:** the status moved from the header into Properties, as the first row ("State"), the same place it has on an existing task
- **New task:** the description has **Write / Preview** tabs and says "Markdown supported", like the other description fields
- **Time on a task:** Start/Stop and **Log time** are now side by side in the task header. The Time property keeps the logged time, the bar and the estimate, without its own buttons

- **Keyboard shortcuts:** press **?** on any page (outside a text field) for one list of every shortcut, grouped by where it works, with the ones for the page you are on first. It also opens from **Shortcuts** at the bottom of the sidebar, and the search box mentions it. Buttons with a key show it in their tooltip, for example "New task (C)" and "Search (/)"

### Fixed
- Ctrl/Cmd+Enter in a description field submitted the form twice where the form has its own shortcut too

## [0.32.0] - 2026-10-09

### Features
- **Add tasks** on a draft invoice lists the tasks with billable time not yet invoiced (only the invoice project's tasks when it has one, otherwise all of the client's hourly projects), all ticked. Choose **one line per task** (task title, hours, the project's hourly rate) or **one line per project** (hours added up). A project without an hourly rate gets a price of 0 to fill in
- Billed time is linked to its line, so it is never billed twice. Removing the line, deleting the draft or cancelling the invoice frees it again
- Tasks show **Invoiced INV-x** next to Billable, and each Work log entry shows the invoice it is on. Time on a sent invoice can no longer be changed or deleted
- **Invoice project** on the project Overview creates a draft for the project's client, with the project set and due in 30 days. Hourly projects: pick tasks as above. Fixed price: one line for what is left of the price (the fixed price less what is already on its invoices, drafts included)
- A new draft from a project starts with the tax rate of the client's latest invoice
- The project's Time and money card shows billable hours not invoiced yet

### Changed
- **Invoice and estimate editor:** the new line row is now at the top of the lines. Each line has an **Item** and an optional **Description** (longer text, printed under the item on the PDF). **Tax %** moved from the header to the totals, next to Subtotal and Tax

### Migrations
- `invoices.0008` adds the task to invoice lines; `tasks.0026` links time entries to the invoice line that bills them; `invoices.0009` adds the description text to invoice and estimate lines

## [0.31.0] - 2026-10-09

### Features
- **Inline invoice editor.** A draft invoice is edited on its own page, like Perfex: client, project, dates and tax at the top, and the lines as a table where description, quantity and price are typed in place. Every change is saved as it is made and the totals update straight away. A new line is typed in the last row and added with Enter or +; × removes a line. The Edit and Add line drawers are gone. Sent invoices stay read-only
- **Estimates use the same editor**, with Valid until and Notes in the header
- **Optional project on an invoice or estimate.** Pick a project of the client, or leave it empty. Changing the client clears it. It is printed under Bill to on the PDF and named in the email
- Lines no longer have a project select: a line is free text. Older project lines keep their project
- **Project filter** on the invoice list, and an **Invoices** card on the project Overview with its latest invoices, View all and New invoice (client and project filled in)
- Converting an estimate and recurring drafts keep the project

### Migrations
- `invoices.0007` adds the project to invoices and estimates; an existing document whose lines all belong to one project gets that project

## [0.30.0] - 2026-10-09

### Features
- **Estimates.** A new Estimates page (sidebar, under Invoices) with its own numbers, EST-0001 onwards. An estimate has a client, issue date, "valid until" date, tax rate, optional notes (scope, terms) and lines like an invoice: project lines or free text
- **Statuses:** Draft, Sent, Accepted, Declined, Expired (sent, unanswered and past its valid-until date) and Invoiced. Lines and dates can change only while it is a draft. The list filters by status
- **Accepted / Declined** buttons record the client's answer on a sent estimate; Clear answer undoes a mistake
- **Convert to invoice** on an accepted estimate creates a draft invoice with the same client, tax rate and lines, due in 30 days. It can be done once; the estimate and the invoice link to each other
- **Email estimate** sends it with the PDF attached, like invoices: replies go to the company email, emailing a draft marks it sent, and every email is logged on the client's Messages tab and on the estimate
- PDF download and a print page

### Migrations
- `invoices.0006` adds estimates and their lines; `clients.0008` links logged emails to an estimate

## [0.29.0] - 2026-10-09

### Features
- **Recurring invoices.** "Repeat" on an invoice turns it into a template: monthly, every 3 months or yearly, from a chosen date, optionally until an end date. On each date a new **draft** is created for the same client with the template's lines (copied as they are), tax rate and number of days to pay, and the client's current bill-to and currency. Drafts are never sent on their own: check them and use Email invoice
- The template shows when it repeats next, with Change and Stop; each draft links back to its template
- An archived client gets no new drafts. A missed day is caught up on the next run, and running twice never creates the same draft twice

### Configuration
- **Schedule `python manage.py create_recurring_invoices` once a day** (in Dokploy, the app's Schedules tab). Without it no drafts are created

### Migrations
- `invoices.0005` adds recurring invoices and links each draft to the one that created it

## [0.28.0] - 2026-10-09

### Features
- **Messages tab on each client.** One log per client with internal notes (Markdown, optionally tied to one of the client's projects) and every email sent to the client, logged automatically with its recipients and whether it went out. Notes are deleted only by their author or an admin; logged emails stay
- **Email invoice.** The invoice page has an "Email invoice" button that opens a drawer with To (prefilled from the bill-to email), Subject and Message (prefilled with a short summary: number, total, what is still to pay, due date). The invoice goes as a PDF attachment and replies go to the company email from Settings. Emailing a draft marks it sent; if the email fails, it stays a draft
- **Send reminder.** For a sent invoice that is still owed, a "Send reminder" button opens the same drawer with reminder wording ("was due on ... and is still open" once overdue)
- **Emails card on the invoice** lists every email and reminder sent for it, failed ones in red with the reason
- **PDF download** on the invoice page and the print page

### Configuration
- **Email goes through Resend** when `RESEND_API_KEY` is set; leave `EMAIL_BACKEND` unset. `DEFAULT_FROM_EMAIL` (for example `WebFTL <facturi@example.com>`) must be on a domain verified in Resend. Quotes around either value are optional
- `docker-compose.dokploy.yml` passes `RESEND_API_KEY` to the container; the Docker image installs Pango, HarfBuzz and DejaVu fonts for the PDFs
- New dependencies: `resend`, `weasyprint`

### Migrations
- `clients.0007` adds the client message log

## [0.27.0] - 2026-10-09

### Features
- **The invoice list has filters:** status (Draft, Outstanding, Overdue, Paid, Cancelled), client and issue date (this month, last month, this quarter, this year, last year). Outstanding means sent and still owed, overdue included
- **Totals above the list,** per currency, for everything that matches the filters: invoiced (sent and not cancelled, with tax), outstanding and overdue. Amounts in different currencies are never added together
- **The invoice list is paged,** 25 per page, and the filters carry over between pages

## [0.26.0] - 2026-10-08

### Features
- **Time and money on the project Overview.** A new card shows:
  - Hours logged, split into billable and not
  - Hours logged on tasks that have an estimate against the total estimate, in red when over
  - The billable amount: billable hours at the hourly rate, or the fixed price
  - What has been invoiced for the project so far, from lines on sent invoices that are not cancelled, before tax
  - Hours need the tasks module and follow the time page: people without "see all tasks" see only their own time, marked "your time only"
  - Money needs the invoices module. The billable amount of an hourly project is shown only to people who see everyone's time

## [0.25.0] - 2026-10-08

### Features
- **Client Overview tab.** A client page now opens on an Overview with:
  - What the client still owes, per currency, and how many drafts are not sent yet
  - Overdue invoices, with their total and a list linking to each one
  - Open projects with their deadlines (red when late) and task counts
  - Hours logged this month and how many of them are billable. People who see only their own time get "Your hours this month"
  - The contacts, the recently updated tasks and when the client last had activity
  - Money needs the invoices module and hours and tasks need the tasks module; a section the person cannot see is left out
- **Search on the client list.** Searching by name, or by a contact's name or email, filters the list as you type. It works with the archived toggle too, and the archived count follows the search

### Changes
- The profile (contacts, company details, billing, notes) moved to its own Profile tab at `/clients/<id>/profile/`

## [0.24.0] - 2026-10-08

### Features
- **Contacts per client.** The client profile has a Contacts card listing the people at the client, each with a name, role, email and phone. Anyone who can edit clients adds, edits and removes them in a drawer. One contact can be marked Primary and one Billing; marking another moves the mark. The first contact added starts as Primary
- The billing contact's email is used on new invoices when the client has no billing email of its own, before falling back to the client email
- The search palette finds a client by a contact's name or email

### Changes
- The client's own email, phone and address now sit under "Company details" on the profile

### Migrations
- `clients.0006` adds the client contacts table. Existing clients start with no contacts; their email and phone stay as company details

## [0.23.1] - 2026-10-08

### Changes
- Finished and cancelled projects are no longer offered on a new invoice line; a line that already names one keeps it
- The search palette leaves out finished and cancelled projects and archived clients, as the projects page and the client list do

## [0.23.0] - 2026-10-08

### Features
- **Projects have a start date and a deadline.** Both can be set in the New Project drawer and in project settings; a deadline before the start date is refused. The overview shows them, and the project lists show "Due <date>" under an open project's name, in red once it is overdue
- **Billing type per project: Hourly or Fixed price.** Hourly keeps the hourly rate. Fixed price takes the amount the client pays for the whole project, in the client's currency. Time on a fixed-price project is shown in hours only on the time page and in its CSV, without an amount. The overview shows how the project is billed

### Migrations
- `projects.0019` adds the start date, deadline, billing type (every existing project is Hourly) and fixed price

## [0.22.0] - 2026-10-08

### Features
- **Projects have a status:** Active, On hold, Finished or Cancelled, set in project settings and shown on the overview. The projects page lists open projects (Active and On hold); "Show finished and cancelled" lists the rest. The client page still lists every project, with its status when it is not Active, and the dashboard counts open projects
- **Project descriptions and notes use Markdown,** with the same Write/Preview editor as task descriptions, and are shown formatted on the project overview and in the note drawer

### Changes
- **One New Project drawer.** "Add Project" on the projects page opens the same drawer as on a client page, with a client picker; the separate create page is gone (an old link opens the projects page with the drawer open)
- **Task counts agree everywhere.** The project list, the client's projects tab and the project overview count the tasks the person can see, without archived ones, the same number the Tasks page starts from. The overview shows archived tasks as "+N archived"
- **New permission presets start without Salaries and Invoices.** They are ticked on purpose when a preset should see money. Existing presets keep what they have
- The client To-Dos tab says "Only you see these": client to-dos are personal
- The Markdown preview works for everyone signed in, not only people with the tasks module, since notes and projects use it too

### Fixes
- Deleting a person no longer deletes the time they logged. Someone with logged time (or salary records) cannot be deleted; the confirmation says so and offers no Delete button, and they are deactivated instead
- A project with logged time or on an invoice cannot be deleted; settings say to set it Finished or Cancelled instead. A client whose projects have logged time cannot be deleted either and is archived instead

### Migrations
- `projects.0018` adds the project status (every existing project is Active)
- `accounts.0013` makes Salaries and Invoices off by default for new presets (no existing row changes)
- `tasks.0025` protects logged time from a user delete

## [0.21.0] - 2026-10-08

### Features
- **Clients can be archived.** Archive (and Restore) sits next to Edit on the client page. An archived client leaves the client list, the dashboard count and the client pickers for new projects and invoices; its projects, invoices, notes and history stay, and "Show archived" on the client list finds it again
- **A sent invoice can be cancelled.** It keeps its number and lines, shows as Cancelled, owes nothing and takes no payments. An invoice with payments has to have them removed first, and cancelling cannot be undone
- **A payment recorded by mistake can be removed** from the invoice page (with the invoices edit permission)
- **GitHub sync can be switched on in project settings,** under the repository address, instead of only in the admin

### Fixes
- Deleting a client no longer deletes its invoices and payments with it: a client with invoices can only be archived. A client without invoices can still be deleted by an admin, and the confirmation now names everything that goes with it (projects, tasks, logged time, notes, to-dos)
- Creating a project only offers, and only accepts, active clients the person can see. The "Add project" drawer on a client page no longer works on a client that is hidden from that person
- A project's repository address must be a web address (http or https). An address saved earlier that is not one is no longer shown as a link
- A project name over 255 characters or an address over 200 is refused with a message, on the client page drawer and in project settings, instead of a server error
- `?client=` with something other than a number on the project list is ignored instead of a server error
- An invoice with no lines, or a total of zero, can no longer be marked sent (it used to show as Paid straight away)
- Payments can only be recorded on a sent invoice; a draft is not owed yet
- A client's name on project pages links to the client only when that person can open the client, instead of leading to a "not found" page. Someone who may edit every project now also sees every project in the list
- The old free-text notes of a client, no longer editable since the notes module, are shown read-only on the profile so their text is not lost
- The client delete confirmation shows names with an apostrophe correctly
- The client and project lists count projects and tasks in one query instead of one per row
## [0.20.0] - 2026-10-08

### Changes
- The task list can be ordered **Manual**: the order the cards were dragged into on the board. It is the default when the list is grouped by status, so the list and the board show the same order. Other groupings still default to Priority. My Tasks does not offer it, since the order belongs to one project's columns
- **Show empty groups** in the Display menu lists the groups that have no task, with a count of 0, so an empty status no longer disappears from the list. It is on by default when grouping by status and off for the other groupings. Changing "Group by" also moves the order and this switch to the new grouping's defaults, unless you had changed them yourself
- The list search finds a task by its id as well as its title: "CUST-12", "cust-12", "12" or "#12"
- Anyone who can see a task can now comment on it, not only people who may edit it. Changing or deleting a comment is still for its author or an admin
- A task whose status changes from the drawer or the quick menu lands at the top of its new board column, the same place a new task goes. Dragging still puts it where it is dropped
- Board column headers show the status icon, as the list's group headers do
- New keys on a selected task: **I** assigns it to you, **D** sets the due date (Today, Tomorrow, Next week, In two weeks, or any date), **Shift+L** picks labels, **Ctrl/⌘+.** copies its id and **Ctrl/⌘+Shift+,** copies its link. "?" lists them
- A quick edit (priority, assignee, labels, due date) now refreshes only the row or card it changed, so edits feel instant on long lists. The whole list still reloads when the task moves to another group or place, leaves the filter, or changes status
- **Subscribe / Unsubscribe** next to a task's activity: unsubscribe to stop comment notifications on a task you were assigned, created or commented on, or subscribe to one you have no part in. Mentions still reach you
- **Properties** in the Display menu choose which columns a list row shows: ID, Labels, Due date and Estimate (plus Project on My Tasks). The choice is kept in the URL and the saved view
- Sub-tasks can be renamed (click the title) and dragged into another order by people who can edit the task
- Tasks have a **Billable** switch (on by default) and projects an **Hourly rate** (Settings > General), in the client's currency. The time page splits billable from non-billable time and shows what the billable time is worth. Invoices are not affected
- Tasks have an optional **Start date** in the drawer, and the Filter menu can show only tasks already started or only those not started yet
- The time page can show a **Month** as well as a week, **group** the totals by project, client or person (person for those who see everyone's time), and **download a CSV** of the entries or of the grouped totals

### Migrations
- `tasks.0023_task_subscription` adds the table behind Subscribe / Unsubscribe. It only creates a table, nothing is rewritten
- `projects.0017_project_hourly_rate` adds the empty hourly rate to projects
- `tasks.0024_task_billable_start_date` adds Billable (every existing task becomes billable) and the empty start date to tasks

### Documentation
- `docs/ui-patterns.md` records the rules above, why rows show at most three labels (then "+N") while cards show them all, and how billing, start dates and the time page fit together

## [0.19.2] - 2026-10-08

### Fixes
- People who may only view a task now see it read-only in the drawer, on the full page and in the Inbox: the title, description, properties, sub-tasks and labels show their values, with no menus, no "Add sub-task", no "Attach" and no comment box that would only answer "forbidden". Empty values read "No due date", "No labels" and so on instead of "Add …"
- The board offers dragging only to people who may edit the project's tasks
- Anyone who may edit a task can add sub-tasks to it, not only people who may create tasks. People who may create tasks but not edit this one can still add a sub-task, but not tick or delete it
- A title longer than 1,000 characters is refused with a message instead of a server error, and the title field stops at that length
- Saving the edit form inside the drawer shows the full drawer again, with its assignee and label menus filled
- Reordering cards within a board column no longer changes a task's "Updated" time, so "Order by: Updated" stays put after a tidy-up. Moving a card to another status still counts as an update
- Adding, ticking or deleting a sub-task updates the "2/5" count on its board card straight away
- Due dates in another year show the year in the list and on cards ("Jan 05, 2027"), and the activity line for a due date change always includes it
- Expired timers are closed once per request instead of up to three times when a task opens
- The "+" on a board column shows when it gets keyboard focus, and has a label for screen readers

## [0.19.1] - 2026-10-02

### Documentation
- `docs/roadmap.md` records the tasks roadmap: the four points (unified view, speed, depth, time tracking), the pull requests and versions that delivered each, the decisions that still hold, and what was left out or declined. The README links it next to the changelog and the UI patterns

## [0.19.0] - 2026-10-02

### Changes
- The **Inbox** now works like a mail client: notifications in a column on the left, on three lines each (who and when, the task, what happened), and the one you pick open on the right with the whole task, so you can reply, change its status or log time without leaving the Inbox. It no longer looks like My Tasks, because it is a stream of what happened rather than a list of work
- Moving with J / K opens the next or previous notification and marks it read, as in a mail client; the count in the sidebar and on the Unread tab follow at once
- For a comment or a mention, the pane scrolls to that comment and highlights it
- Tabs show All, Unread or Mentions; notifications are separated by day (Today, Yesterday, This week, Older); "Show more" loads 50 at a time. On the Unread tab the notification you have open stays in the list until you move on
- The address names the open notification, so a reload or a shared link opens the same one; opening it from a link marks it read only once the page has loaded

### Features
- Mark a notification unread again, or delete it, from the bar above the task; deleting opens the next one
- Keyboard in the Inbox: J / K to move, Enter to open, E to mark read or unread, Backspace or Delete to delete, ? for the list, Esc to close the notification
- On a narrow screen the open notification covers the list, with a back button
- Moving to another notification, closing or deleting one asks first when a reply or an edit is being written in the pane

### Fixes
- Sub-tasks and attachments added in the drawer land in that task's own lists when another task is open in the page under it (the Inbox pane)
- The "Add sub-task" button no longer logs a script error on every click

## [0.18.1] - 2026-10-02

### Fixes
- Editing a time entry in the Work log updates the totals above it straight away, instead of leaving the old duration until the next refresh
- Changing only the note of a time entry leaves its times alone: a timer of 29m 45s is no longer rounded to 30m, and an entry longer than a day (an import) can still have its note edited
- A refused edit of a time entry keeps the date that was typed
- A day with a mistyped year (a two-digit year becomes the year 25) is refused instead of logging time in the distant past
- The estimate on the new-task and edit forms shows what was typed and can be cleared again
- A duration written with dozens of digits is refused with a message instead of a server error
- The Work log no longer says "No time logged yet." next to an "Others" total, shows two people with the same name as two lines, and cannot show a phantom "Others <1m" while a timer runs
- A failed request no longer closes the Log time popover and discards what was typed
- On the full task page, the State, Assignee, Priority and Labels menus open inside the Properties sidebar instead of running past the edge of the window and being cut off

## [0.18.0] - 2026-10-01

### Features
- Time you log now appears in a task's **Activity**, in order with comments and changes: "Lex logged 1h 30m — note". A time entry sits where it was logged, so an entry logged now for yesterday is next to today's activity
- Activity has **All / Comments / Work log** tabs. Work log opens with each person's total (and "Others" for time you cannot see, so the sum matches the Time property). Every task opens on All; writing a comment from Work log returns to All
- Edit and delete a time entry right in Activity, like a comment. A running timer shows as "timer running"
- The activity list also refreshes when a timer starts or stops, or time is logged, edited or deleted

### Changes
- The "Time" section in the task body is gone: its entries live in Activity, and Start/Stop and Log time are in the Time property and the task header
- Time entries record when they were logged. Existing entries are dated by when they ended, and Perfex imports by their finish time

## [0.17.0] - 2026-10-01

### Features
- A single **Time** property in a task shows `2h 15m / 4h` with a thin progress bar (going over is written out: "Over by 30m"), and holds Start/Stop, **Log time** and the estimate, which is edited by clicking it
- A Start/Stop button in the task header (drawer and full page), for people who can log time
- Time is logged as **a duration and a date** (plus a note): `45m` for yesterday, `1h 30m` for today. A day cannot be in the future; the duration is 1 minute to 24 hours. Logging early in the morning no longer fails because the end would be "in the future"
- Time lists show a date and a duration, never start and end times

### Changes
- Editing a logged entry changes its duration, date and note. A timer keeps its real start; the end follows the duration
- My Week has Date and Duration columns in place of Start and End
- The Time section in the task body is now just the list of entries; Start/Stop and logging moved into the property
- Logging from the property does not close the task drawer
- Entries from the same day keep a steady order

## [0.16.0] - 2026-10-01

### Features
- Estimates and durations are written as text with hours and minutes: `1h 30m`, `1h30`, `90m`, `1.5h` or `1:30`. A bare number is hours in the estimate field; logging time asks for a unit so `15` can't log 15 hours
- Estimates can be set in minutes. Until now the field said "Hours" and accepted halves, but the server refused them
- A wrong estimate gets a message in the popover and in the create drawer, instead of closing silently
- One time zone for the whole app, `TIME_ZONE` (default `Europe/Bucharest`), set in `.env`

### Changes
- **Times on screen move from UTC to Bucharest time** (activity, comments, invoices, My Week). Stored dates and times do not change
- "Today" follows that time zone: a task due today is no longer overdue from 02:00 or 03:00 at night, and the day lists and week no longer flip at that hour
- Durations read the same everywhere: `1h 30m`, `45m`, `2h`, and `<1m` under a minute. Totals that read `3h 05m` now read `3h 5m`
- The estimate is stored in minutes (`Task.estimate_minutes`); existing estimates keep their value, so 4h stays 4h. An estimate of 0 hours becomes "no estimate"

### Fixes
- Saving the full task form no longer reads the estimate back as a different number

## [0.15.0] - 2026-10-01

### Features
- Done and canceled tasks archive themselves 14 days after they were closed: they leave the boards and the default lists, and stay in search, the project counts and the drawer
- "Show archived" in the Filter menu (list and board) brings them back; the count row says "N archived · Show" next to "hidden by filters", and a Done column holding only archived tasks says so
- An archived task shows "Archived" in its drawer; reopening it brings it back
- "Show all" on My Tasks includes archived tasks

### Changes
- **On deploy, tasks closed more than 14 days ago disappear from boards and default lists.** Existing closed tasks are dated by their last status change, or their last update when there is none
- Changing a status's type to completed or canceled (or back) closes or reopens the tasks in it, from the project settings and from the admin alike
- Tasks imported from Perfex are dated by their finish date, so old finished work archives at once

### Fixes
- A GitHub issue sync no longer moves every synced task back to the first status; the first status only applies to a new issue, and reopening an issue on GitHub reopens its task
- A list whose tasks are all archived says so and offers to show them, instead of "No tasks yet"

## [0.14.1] - 2026-10-01

### Fixes
- A commit or pull request that writes a task as `#CUST-12` is linked like one that writes `CUST-12`, and a message naming several tasks links to the first one that exists
- File names such as `manage.py`, `README.md` or `deploy.sh` in a description or comment are no longer turned into links; a link needs `http://`, `https://` or an email address
- Mentioning `@Alex Pop` no longer also notifies Alex when he had been picked in the same comment earlier
- Losing access to a project withdraws an unread "assigned you" notice along with the assignment, so it does not come back if the person is added again
- Saving the full task form no longer logs "updated the description" when only the whitespace at its ends differed
- The description editor's Save button works again after a save was refused for being too long
- Two projects created at the same moment with the same name prefix no longer fail on the derived key

## [0.14.0] - 2026-10-01

### Features
- An Inbox (sidebar and command palette, for people with the Tasks module) lists what happened on your tasks: being assigned, being mentioned, and comments on tasks you follow; unread first, then earlier ones
- Clicking a notification opens the task in the drawer and marks it read; "Mark all read" clears the list
- Typing `@` in the comment box lists the people who can see the task; picking one mentions them, and a mention takes the place of the "commented" notification
- Following a task means being its assignee, its creator, or someone who commented on it; your own changes never notify you
- The sidebar shows the unread count, refreshed when you come back to the tab

### Changes
- Notifications are only created by a person's action, so imports and GitHub syncs do not send any; a notification disappears from the Inbox when you lose access to its task or when its comment is deleted
- Several comments on one task while you have not looked collapse into one notification showing the latest

## [0.13.0] - 2026-10-01

### Features
- Comments can be edited and deleted by their author (while they can still edit the task) or by an admin; an edited comment says so, and editing or deleting changes only that comment, not the whole list
- Activity also records title changes, description updates ("updated the description", without a diff), estimate changes, and labels added or removed from the drawer or the edit form

### Changes
- New activity rows appear in the open drawer right after a title, description, estimate or label change
- The activity list loads every author in one query instead of one per row

## [0.12.0] - 2026-10-01

### Features
- Task descriptions and comments are written in Markdown: bold, italics, lists, code, quotes, headings, tables and links; bare URLs become links, and a single line break is kept, so existing text reads the same
- The description editor and the comment box have Write and Preview tabs; Escape in Preview goes back to Write instead of closing the drawer, and Ctrl/Cmd+Enter saves or posts
- The description has an explicit edit button (also reachable with the keyboard)

### Changes
- Clicking a link in a description opens the link instead of starting an edit
- Raw HTML typed into a description or comment is shown as text and images are not embedded. Links open in a new tab without access to the opener; a link with another scheme (`javascript:`, `data:` and so on) loses its target
- Descriptions and comments are limited to 100,000 characters
- Descriptions imported from Perfex that contain HTML will show their tags as text

## [0.11.0] - 2026-10-01

### Features
- Task ids count per project: each project has a key (derived from its name, for example `CUST`) and its tasks are numbered `CUST-1`, `CUST-2`, ... in the list, on board cards, in the drawer, on the full page and in the command palette
- The key can be changed under project Settings (2 to 6 capital letters or digits, starting with a letter, unique across projects); renaming the project no longer changes its task ids
- Search finds `CUST-12` as task 12 of the project with that key, and a plain `12` as task 12 of any project you can see
- GitHub commits and pull requests that mention `CUST-12` (the exact key, as a whole word) link to that task; the older `#TASK-<id>` form still works

### Changes
- **Every task gets a new id.** Existing tasks are numbered per project in the order they were created, so `ERP-285` may become `ERP-12`. Task links and URLs are unchanged
- Search no longer ignores the prefix of a task id: an unknown key finds nothing
- In the admin, a task's number and a project's task counter are read-only

### Upgrade notes
- The migration runs when the new container starts; stop the old instance from creating tasks while it runs

## [0.10.0] - 2026-10-01

### Features
- A command palette: Ctrl/Cmd+K (or the Search button in the sidebar) searches tasks by title or id, projects, clients and pages, shows only what the person may open, and opens a task in the drawer on the page they are on

## [0.9.0] - 2026-10-01

### Features
- Status, priority and assignee can be changed straight from a task row or board card, without opening the drawer; the list and the board keep their scroll position after an edit or a drag
- Keyboard on the Tasks pages: `J` / `K` or the arrows move a selection through rows and cards (`H` / `L` between board columns), `Enter` opens the task, `/` searches, `C` creates a task, `S` / `P` / `A` change status, priority and assignee on the selected row, and `?` lists the shortcuts
- The new-task drawer is faster: the title is focused when it opens, Enter or Ctrl/Cmd+Enter creates the task, and a double submit makes one task
- The new-task drawer has a status picker, so the status it was opened with can be changed before creating
- "Create more" in the new-task drawer keeps it open on a fresh form with the same status, assignee and priority (remembered between visits)
- A "+" on each status, priority and assignee group header in the Tasks list opens the new-task drawer with that value filled in
- Escape closes one thing at a time: shortcut list, quick menu, dropdown, drawer, then the selection; collapsible sections such as the ones in the permission preset drawer are not dropdowns and stay open

### Changes
- Closing the drawer empties it, so it stops fetching activity for a task nobody is looking at
- Setting a task's priority to a value that is not one of the choices is refused instead of saved
- Picking the status a task already has no longer moves its card to the end of the column

### Fixes
- Opening the new-task drawer with a status that is not a number no longer fails with a server error, and neither does changing a task's status with one
- A template comment that spanned two lines was printed as text on the Tasks and My Tasks pages; a test now catches multi-line `{# #}` comments

## [0.8.0] - 2026-10-01

### Features
- Statuses have a type (backlog, unstarted, started, completed, canceled) instead of a "counts as done" flag; canceled work no longer counts as active or overdue, and the settings page has a type select per status
- Status, priority and unassigned icons follow Linear's design (Tabler and Material Design Icons SVGs, inlined)
- Each project has one full-width Tasks page at `/projects/<pk>/tasks/` with a List/Board toggle, shared filters (status, priority, assignee, labels), search, and — in the list — grouping, sorting and "Show more"
- The Tasks page state lives in the URL, so views can be shared and Back works; the last view you used on a project is remembered per person
- My Tasks uses the same URL-driven list as the Tasks page: grouped by project (or status type, or priority), filtered by status type and priority, searchable, with "Show more"; it shows only open tasks until you ask for finished ones, and remembers your last view
- On the board, dropping a card under active filters places it under the card it landed on instead of at a position counted only among visible cards
- Time tracking on tasks: one running timer per person with a 12-hour automatic stop, manual start and end entries, the logged total shown under Estimate, and a My Week page
- Invoices: an invoice belongs to one client, mixes that client's projects with free-text lines, keeps a bill-to snapshot, and derives its status from send state, payments and the due date; clients carry a billing name, email and tax id
- Company settings, a fixed currency per client, and a choice of where the currency symbol sits (snapshotted on invoices)
- Permission presets are grouped into module cards, with view-all, create and edit flags for clients, projects, tasks, notes, salaries and team
- Each project has a Team screen that lists and edits who has access to it
- Perfex SQL import; task titles can be up to 1000 characters
- A light theme, chosen globally in Settings; the dark theme is retinted to the Linear palette

### Changes
- `/projects/<pk>/kanban/` now redirects to the Tasks page in board layout
- The project Tasks tab and its saved status/priority filter are replaced by the Tasks page; filters saved on the old tab reset once
- My Tasks no longer pages its list or filters statuses by name; its saved status/priority filter resets once and `/tasks/my/filter/` is gone
- Editing a task's assignee, priority, due date, estimate, labels or title in the drawer refreshes the list behind it, and on My Tasks the Assigned Tasks count with it
- Client and project section menus sit on the left, and list tables sit in cards

### Fixes
- Board columns are ordered by the status order even when the database returns them differently
- Permission checks that leaked data or disagreed between a list and its detail page now apply the same rule

### Infrastructure
- A Dokploy compose file for deployment; database migrations run when the container starts

## [0.7.0] - 2026-08-31

### Features
- Kanban cards can be reordered within a column, not just moved between them — the drop position is persisted and survives a reload
- Statuses can be marked "counts as done" from project settings; project stats derive "Completed" and "Active" from that flag instead of matching status names
- Empty states, permission badges, and the drawer open/close handlers are now shared components instead of copy-pasted markup
- Team members can be added from inside the app: admins get an "Add Member" drawer that sets name, email, role, preset and an initial password, so adding people no longer requires Django admin (and therefore `is_staff`) access

### Fixes
- Deleting a project or a client no longer 500s when its tasks reference a status (`Task.status` uses `RESTRICT` rather than `PROTECT`)
- Validation errors in the task-create and client create/edit drawers are rendered instead of being swallowed by HTMX; typed values are kept
- Creating a task from the project Tasks tab or the dashboard now refreshes those lists
- Editing a client from the detail page refreshes the profile panel and the notes count
- Note creation through the client/project drawers works again — the form now assigns the parent before model validation runs
- Last-admin guards actually lock now — `select_for_update().count()` emitted no `FOR UPDATE`, so two concurrent demotions could both succeed
- `preset_create`, `status_create`, `task_update_assignee`, `task_update_due_date` and the note drawers return errors instead of 500s on duplicate names, non-numeric ids, impossible dates, and missing parents
- Task assignee dropdowns on task detail, the full-page view and the assignee update endpoint are scoped to project members
- `notes_visible_to_user` now applies the project-membership check, matching `can_view_note`
- Notes list and detail render "deleted user" where the modifying user has been removed

### Changed
- Todo, subtask, status-visibility and status-done toggles run inside a transaction with the row locked
- List refreshes re-fetch the current URL, so filters and pagination survive; the count pill and pagination moved inside the refreshed region
- HTMX error toasts cover network and target errors, and show a generic message for 5xx instead of the raw response body
- All CDN scripts are pinned to exact versions with Subresource Integrity; `@alpinejs/collapse` added (`x-collapse` was previously a no-op)
- Signup is closed; the Team page's "Add Member" button opens the in-app create-member drawer rather than the allauth signup page or the Django admin
- The Team list count pill and pagination moved inside the refreshed region, so creating a member updates both without a reload

### Infrastructure
- The unique-constraint migrations de-duplicate pre-existing data before adding the constraint, instead of failing mid-migrate
- `tasks.0005_phase_c` copies any legacy `Comment` rows into `TaskActivity` before dropping the table, so hand-entered admin data on existing installs is not lost
- README: the testing section installs `requirements-dev.txt`, which the install steps do not cover
- CI: valid Fernet key, `SECURE_SSL_REDIRECT=False`, `manage.py check`, and a `collectstatic` step so templates can render under `DEBUG=False`
- Docker: `collectstatic` runs with build-only secrets so the static manifest is generated, the image runs as a non-root user, gunicorn gets explicit workers/timeout, and `CHANGELOG.md` is no longer excluded (the in-app changelog page read it at request time)
- Settings: optional `SECURE_PROXY_SSL_HEADER`, and an explicit `EMAIL_BACKEND` is required outside `DEBUG` rather than silently discarding mail
- `.env.example` documents every supported variable
- Test suite is green on a fresh database and on `--reuse-db`; `ruff check .` is clean

## [0.6.0] - 2026-03-25

### Features
- Full user CRUD in Team page — admins can edit name, email, role, and permission preset from the user detail drawer
- User deactivation (soft-delete) — deactivated users can't log in or be assigned to new tasks, shown greyed out with "Inactive" badge in team list
- User deletion with two-tier cascade warning — clean delete for users with no data, force delete with itemized count of affected records (todos, notes, comments, attachments, salary, project memberships)
- Consolidated user management into single edit form replacing separate toggle-role and update-preset actions

### Fixes
- Filter inactive users from task assignee dropdowns across all task views (task detail, full page, update assignee)

## [0.5.0] - 2026-03-24

### Features
- Add app-level RBAC with permission presets (Admin, Developer) controlling access to Clients, Salaries, Team, and other sections
- Sidebar dynamically shows/hides navigation links based on user's permission preset
- User detail drawer on Team page for viewing user info and assigning permission presets
- Preset editor UI for creating, editing, and deleting custom permission presets with per-section toggle switches
- Client names shown as plain text (not clickable links) for users without client access in project breadcrumbs, lists, and detail pages
- Client filter dropdown hidden from project list for restricted users
- System presets (Admin, Developer) protected from deletion; presets with assigned users cannot be deleted

## [0.4.1] - 2026-03-24

### Fixes
- Fix note deletion from client profile page failing with HTMX target error
- Show Paid status badge for salary months with bonus payments instead of no badge

## [0.4.0] - 2026-03-24

### Features
- Add My To-Dos section to dashboard showing incomplete todos with title, client, due date, and edit action

## [0.3.0] - 2026-03-24

### Features
- Add status board visibility toggle — managers can hide status columns from the kanban board to reduce clutter
- Hidden tasks badge shows count of tasks in non-visible columns on the board header
- New tasks default to the first visible status when created without specifying one

### Fixes
- Support both Keep a Changelog and release skill section labels in changelog template

## [0.2.0] - 2026-03-24

### Features
- Add unified notes table on client profile showing notes from client and all its projects
- Add changelog page with parsed version history accessible from sidebar
- Add Iconify integration for brand icons (GitHub)

### Fixes
- Remove unreachable duplicate URL route in clients app
- Fix missing GitHub icon on project overview page (Lucide dropped brand icons)

## [0.1.2] - 2026-01-29

### Fixed
- Preserve instance values when editing salary month forms (empty drawer bug)
- Make PaymentForm initialization explicit for new records only
- Resolve HTMX/Alpine.js conflict in edit buttons using htmx.ajax() workaround

### Changed
- Add service layer structure for salaries app
- Refactor views to use service layer (thin controllers pattern)
- Add comprehensive service layer tests

## [0.1.1] - 2026-01-27

### Changed
- Standardize drawer button styling across all modules
- Remove `flex-1` from primary buttons for compact layout
- Add gray transparent background with subtle border to Cancel buttons
- Change notes module from purple to accent color for consistency

## [0.1.0] - 2025-01-27

### Added
- Initial release
- User authentication with django-allauth
- Client management (CRUD operations)
- Project tracking with status workflow
- Task management with assignments
- Todo lists per task
- Notes system for clients, projects, and tasks
- Salary management with monthly payments
- Team management for admins
- GitHub integration support
- Dashboard with overview metrics
