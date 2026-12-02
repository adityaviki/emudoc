# Sign-in

Who can sign in, and how: the first admin, invitations, open sign-up, and Google or Microsoft.
Passwords work with no setup; Google and Microsoft are optional.

A visitor without a session is sent to the sign-in page, then back to the page they wanted. No
search engine should list your install: `/robots.txt` turns every crawler away, and every page
sends `X-Robots-Tag: noindex`.

## The first run, and who signs up

A new install has no account, and every page sends to `/setup`. There you type the admin's name,
address and password; the team needs no name. This makes the install's owner, with the address
confirmed and the [sample project](models.md#the-sample-project), and signs them in. `/setup` is
refused once any account exists, and two browsers at once still make only one admin.

> **Set it up before the address is public.** Until then, whoever reaches the install first
> becomes its admin.

Or make the admin from the shell ([Running a maintenance
command](README.md#running-a-maintenance-command)). It has no password, and the command prints a
link that sets one:

```bash
python -m app.maintenance create-admin ada@example.com --name "Ada Lovelace"   # refused once any account exists; the link works once, within a day
```

**Invitations.** After that, people come in by invitation. An owner or admin who invites someone,
or invites them again, sees the link to copy and hand on, as well as the mail. With no mail relay
([Mail](mail.md)), the page says nothing was mailed, and the address rests on the inviter's word.

**A forgotten password, with no mail.** An owner or admin makes a link from the members list, for
a member within their own role, and the audit log keeps it. Or print one from the shell:

```bash
python -m app.maintenance reset-password grace@example.com   # the link, working once within a day; the account's earlier ones stop
```

**One team.** The install holds one team. Its owners and admins manage its members and settings
in Settings (`/settings`). Nobody can start another, leave it, join it by email domain,
or delete it. A removed member keeps their account with no access: signing in tells them so, and
to ask an admin. An invitation brings them back.

**Open sign-up.** `SIGNUP_OPEN` is `false` by default: the sign-up form refuses every address and
says to ask the team's admin, a first sign-in through Google or Microsoft makes no account, and
the sign-in page says to ask the admin for an invitation. With `SIGNUP_OPEN=true`, anyone who
reaches the install can sign up, by a link mailed to them or through Google or Microsoft, and
joins as a member. Sign-up links stop working once you close sign-up again. A change takes effect
with `docker compose up -d`.

## Sign-in with Google or Microsoft

Members sign in with a password, and with each provider whose OAuth client you register. A first
sign-in through a provider:

- signs in the account with the same address, where both the provider and the account have
  confirmed it;
- makes an account for someone who came from their invitation's page, or where `SIGNUP_OPEN` lets
  anyone sign up;
- is refused otherwise.

Register each client with its redirect address under `APP_URL`, which must be the address people
open.

**Google**

1. In the Google Cloud console, under APIs & Services, configure the OAuth consent screen:
   internal to the team's Google Workspace, or external for any Google account.
2. Make an OAuth client of the type "Web application", with the authorised redirect URI
   `{APP_URL}/api/auth/oauth/google/callback`.
3. Set its id and secret as `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET`.

**Microsoft**

1. In Microsoft Entra ID, register an application with a Web redirect URI
   `{APP_URL}/api/auth/oauth/microsoft/callback`.
2. Make a client secret under "Certificates & secrets".
3. Set its application (client) id and the secret's value as `MICROSOFT_OAUTH_CLIENT_ID` and
   `MICROSOFT_OAUTH_CLIENT_SECRET`.
4. Set `MICROSOFT_OAUTH_TENANT` to say whose accounts may sign in: `common` (the default) for
   work, school and personal accounts, `organizations` for work and school ones, or your
   directory's id for your team's alone.

Rotate the secrets at the provider's console, which holds two at once ([Rotating a
key](runbooks.md#rotating-a-key)). Connected folders need a client of their own
([Connected folders](integrations.md#connected-folders)). [Settings](settings.md#mail-and-sign-in)
describes each variable.
