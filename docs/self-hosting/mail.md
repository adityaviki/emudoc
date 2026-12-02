# Mail

Sending mail, and a project's own address that turns mail into documents. Both are optional.
Without a mail relay, owners and admins hand on invitation and password links themselves,
notices show in the app alone, and open sign-up does not work ([Without a relay](#without-a-relay)).

## What the app mails

- **Account mail**, whatever the member chose: sign-up links (or, to an address that has an
  account, the way back in), address confirmations and a note to the old address, password
  resets, word that sign-ins from new browsers were paused or that the account is set to be
  deleted, and invitations.
- **Notices**, which members may turn off: to the member who uploaded files, once the last is
  ready, failed or set apart by the scan, if that took five minutes or more (one message per
  upload, naming the files that failed and why); and to the member who asked for a project's
  export, once it is ready or failed.
- **The operator's reports** to `ALERT_EMAIL` ([What the worker mails](metrics.md#what-the-worker-mails)).

Each notice also appears under the bell in the app's header, kept 90 days. Members choose email,
the app or both for each kind on the account page (all on by default). A notice's footer link
turns its kind's email off, and it carries `List-Unsubscribe` and
`List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058), so a mail program's "Unsubscribe"
works in one click without signing in, through `/api/mail/unsubscribe`. Indexing a document
again sends no notice.

Subjects are fixed sentences of the app's and may appear in the log; names and links are only in
the body. Links lead to `APP_URL`, which production requires.

### How it is sent

Mail is queued as a job with the change it is about, and a mail thread in each worker sends it
at once, so no backlog delays a link. The thread counts as one of the worker's database
connections. Without a running worker no mail goes out: `EmudocNoWorker` and `EmudocMailWaiting`
fire, and the queue keeps the mail.

- A relay that says "later" (out of reach, an SMTP 4xx, Resend's 429 or 5xx) gets the message
  again after 2, 4, 8 and 16 minutes.
- A permanent refusal (an SMTP 5xx, another Resend 4xx, a certificate this machine does not
  trust), or a fifth failure, fails the job. It shows in `EmudocJobsGivenUp`, the worker's
  digest, and `python -m app.maintenance failed-jobs`, by its subject. The member asks for
  another link.
- The operator's reports skip the queue and go to the relay at once.

A queued link holds its token, and a reset link signs in. So the queued message is encrypted
with `ENCRYPTION_KEYS` and dropped once sent or given up; the finished job keeps only the subject
for a month. A message whose key was removed from `ENCRYPTION_KEYS` is given up
([The encryption keys](security.md#the-encryption-keys)).

If a worker dies after handing a message over but before recording it, the message is sent
again. Through Resend it still arrives once (an `Idempotency-Key`, held for a day). Through SMTP
the member may get it twice.

## The providers

`MAIL_FROM` is the sender (default `Emudoc <no-reply@localhost>`). Set one of:

| Provider | Setting | Notes |
| --- | --- | --- |
| SMTP | `SMTP_URL`: `smtp://user:password@host:587` (STARTTLS) or `smtps://…:465` (TLS) | Any relay. Its certificate is checked against this machine's authorities and for its name. For Amazon SES, use SMTP credentials that may send from the domain and nothing else. |
| Resend | `RESEND_API_KEY`: a key with sending access (`re_…`) | Sends through `https://api.resend.com/emails`. Add and verify `MAIL_FROM`'s domain in Resend's dashboard first. [Mail in](#through-resend) needs a key with full access. |

Production refuses `SMTP_URL` and `RESEND_API_KEY` both set, a key that is not Resend's, or a
webhook secret that is not one.

### Without a relay

With neither, nothing is mailed. Every start warns, and the Administration page shows the mail
as none.

- The log gets a member's message by its subject alone, since its link may sign in. The
  operator's reports are logged whole. (In development, every message is logged whole.)
- Owners and admins hand on invitations and password reset links from the members list, and make
  the link for a member's new address on the account page ("Change address…").
  `python -m app.maintenance reset-password` prints a reset link. The forgotten-password page
  tells members to ask an owner or admin.
- The help menu shows whom to write to instead of sending ([The help menu](support.md#the-help-menu)).
- Notices appear in the app alone, with no email choice.
- Nobody can finish a sign-up, so `SIGNUP_OPEN` does not work.

## The domain: SPF, DKIM and DMARC

Receivers put mail they cannot check from `MAIL_FROM`'s domain in spam. Publish three records:

- **DKIM**: the key each message is signed with.
- **SPF**: the servers that may send for the envelope's domain (the Return-Path, where bounces
  go), a subdomain of the sending domain so that it aligns with the From domain.
- **DMARC**, at `_dmarc.<domain>`: require SPF or DKIM aligned with the From domain, what to do
  with a message that fails (`p=none`, `quarantine` or `reject`), and where to send reports
  (`rua=mailto:…`).

With Amazon SES:

| Record | Name | Value |
| --- | --- | --- |
| DKIM | Easy DKIM's three CNAMEs | As SES gives them |
| MX | A custom MAIL FROM domain, such as `bounce.<domain>` | SES's feedback address |
| TXT (SPF) | The same MAIL FROM domain | `v=spf1 include:amazonses.com ~all` |
| TXT (DMARC) | `_dmarc.<domain>` | `v=DMARC1; p=quarantine` |

Until SES finds the MX record, it sends from its own envelope domain and DMARC rests on DKIM
alone. With Resend, its dashboard lists the DKIM record and its envelope domain's SPF and MX; you
add `_dmarc` yourself. With another relay, its documentation says what to publish.

To check, mail a mailbox outside the deployment (a reset link to your own account will do). The
received message's `Authentication-Results` header should show `spf=pass`, `dkim=pass` and
`dmarc=pass` for the sending domain. `dig TXT _dmarc.<domain>` shows the policy.

## Bounces and complaints

Mail to an address that does not exist bounces; a reader who marks it as spam complains. SES
reviews an account at 5 in 100 messages bounced or 1 in 1,000 complained of, and may pause it at
10 in 100 or 5 in 1,000.

When the provider reports an address, the app sends it no notices for a year (it keeps only the
address's SHA-256). Transient bounces, such as a full mailbox, are not kept. Account mail is still
sent: the provider drops mail to addresses on its own list. A member who turns a notice's email
back on is written to again.

`emudoc_mail_sent_total` and `emudoc_mail_events_total` count what was sent and reported
([Metrics](metrics.md)), watched by `EmudocMailWaiting`, `EmudocMailRefused` and
`EmudocMailBounces` ([Rules on the metrics](metrics.md#rules-on-the-metrics)).

### With SES

1. Have the configuration set publish bounces and complaints to EventBridge.
2. Add an EventBridge rule that picks this deployment's events by the configuration set and sends
   them to an SQS queue.
3. Set `MAIL_EVENTS_QUEUE` to the queue. The worker reads it every minute with the app's AWS
   credentials, which need `sqs:ReceiveMessage` and `sqs:DeleteMessage` on the queue, nothing
   else.

Anything on the queue that is not an SES event is dropped with a warning. SES drops mail to
addresses on the account's suppression list; once an address works again:

```bash
aws sesv2 delete-suppressed-destination --email-address <address>
```

### With Resend

1. In Resend's dashboard, add a webhook at `{APP_URL}/api/mail/events` with the events
   `email.bounced` and `email.complained`, and `email.received` if Resend receives the projects'
   mail ([Mail in](#mail-in)). Other events are ignored.
2. Put its signing secret (`whsec_…`) in `RESEND_WEBHOOK_SECRET`.

A request not signed with that secret within five minutes gets 400 and a warning in the log.
Without the secret, the route answers 404.

### With another SMTP relay

It tells the app nothing: bounces go to the envelope's address, and every notice is sent.

## Mail in

A project can have its own address, `<token>@INBOUND_DOMAIN`, and mail sent to it becomes the
project's documents. The library offers "Email in" only while `INBOUND_DOMAIN` is set.

- The message's text becomes a `.txt` document named by its subject, with From, To, Date and
  Subject at the top.
- Each attachment goes through an upload's checks (type, size, already in the project) into the
  folder the address names, or the project's root. Inline images (a signature's logo) are left
  out.
- A message brings at most `MAX_UPLOAD_FILES` files (100 by default). Providers hand over at most
  40 MB per message, attachments included.

Members who may change the project manage the address in "Email in": create it, choose the
senders, replace one given out too widely (the old one stops working), or remove it. The audit
log records each change, counting the senders without naming them.

### Who may send

- Members who may change the project, from their confirmed addresses (it counts as their upload).
- Listed senders: an address, or a domain with its subdomains, but not a public one such as
  gmail.com. No notice follows their documents.

A message counts as its sender's only when DMARC passed for the From domain, or a DKIM signature
of that domain passed. Anything else is turned away, as is mail for a project in the trash.
Nothing is sent back, since the From may be forged. The address's page says why mail was turned
away: for want of DKIM, the sender's mail admin can sign it, or a member can forward it.

### What is kept

Each message's outcome is kept 30 days beside the address: sender, subject, documents kept, files
refused and why, or why it was turned away. A message delivered twice is kept once. The log holds
none of a message's text. `emudoc_inbound_messages_total` counts messages by `outcome`, including
mail to no project's address.

### Setting it up

Give `INBOUND_DOMAIN` a domain of its own, such as `in.example.com`, with no one's mailbox on
it. Its MX names the receiving provider. Once it is set, production refuses to start unless
Resend or SES hands the mail over.

`receive-mail` hands over a message saved as it was sent: one the provider kept but the app did
not take, or a test of an address. It goes to the projects its To, Cc and Delivered-To headers
name, or to each `--to <address>` given. The sender counts as proven, since you vouch for it.

```bash
python -m app.maintenance receive-mail <file.eml>
```

### Through Resend

Resend receives only when it also sends (`RESEND_API_KEY`, not `SMTP_URL`).

1. Add and verify the domain in Resend's dashboard, and turn on receiving.
2. Publish the MX record it shows, at the lowest priority, or Resend receives nothing.
3. Add `email.received` to the webhook at `{APP_URL}/api/mail/events` ([With Resend](#with-resend)).
4. Give `RESEND_API_KEY` full access: a sending-only key cannot read received mail.

Mail for an unknown address is counted as `unknown_address` and dropped. Resend passes DKIM only
for a signature of the From domain. If Resend is out of reach or says "later" (429, a 5xx), the
worker retries after 1, 2, 4 and 8 minutes. A message Resend no longer holds, a refusal, or a
fifth try fails the job (`failed-jobs` names it by Resend's id); download the message from
Resend's dashboard and hand it over with `receive-mail`.

### Through Amazon SES

1. Have SES verify the domain in a region that receives mail (not all do; Frankfurt does).
2. Set the domain's MX to `10 inbound-smtp.<region>.amazonaws.com`.
3. Add a receipt rule for the domain to the account's active rule set. A region has one active
   set, so deployments sharing an account and region each add their own rule.
4. Have the rule write each message into a bucket of yours under `inbound/` and notify an SNS
   topic.
5. Subscribe an SQS queue to the topic without SNS's envelope (raw message delivery).
6. Set `INBOUND_MAIL_QUEUE` to the queue. Then SES hands the mail over, whatever the Resend
   settings say.

The worker long-polls the queue (20 seconds) with the app's AWS credentials, reads each message
from the bucket, and deletes the notice and the bucket's copy. Anything on the queue that is not
an SES notice is dropped with a warning. A missing copy or an unreadable bucket fails the job; a
bucket out of reach is retried after 1, 2, 4 and 8 minutes. A message no job took is removed
after 14 days, as is its notice.

The sender is proven when DMARC passed, or, for a domain with no DMARC policy (SES's `GRAY`), when
DKIM passed and every DKIM signature is of the From domain or a domain above or below it.
