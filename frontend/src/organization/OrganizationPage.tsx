// Settings, at /settings: the team's name, the settings and security settings (the audit log is AuditPage.tsx), the
// API keys the owners and admins make for their programs and the webhooks those programs hear of the work at, the share
// links (ShareLinksSection.tsx), the way to what Emudoc holds and used (UsagePage.tsx) and to the Administration page
// (src/admin/AdminPage.tsx), the members, their roles, when each was last seen and removing them, making another an
// owner, and the invitations the owners and admins send. The code calls what it changes the organisation
// (backend/app/api/organizations.py); the screens name no workspace since 2026-11-29.

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AtSign, Check, Copy, History, KeyRound, UserMinus, UserPlus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Link, useLocation } from 'react-router'
import { ROLES, ROLE_LABELS, isWithin, organizations } from '../api.ts'
import type {
  ApiKey,
  ApiKeyMade,
  ApiKeyScope,
  Invitation,
  Languages,
  Me,
  Member,
  Role,
  Webhook,
  WebhookEvent,
  WebhookMade,
} from '../api.ts'
import { KEY_DAYS, SCOPES, UPLOAD_CLIENT, callWith, daysOf, describeKey, mayRoll, uploadWith } from '../apiKeys.ts'
import { setSignedIn, useMe } from '../auth.ts'
import { useAuthOptions } from '../account/authOptions.ts'
import { PasswordField } from '../account/shared.tsx'
import { NoticeChoices } from '../components/NoticeChoices.tsx'
import { HandedLink, SentInvitation } from '../components/HandedLink.tsx'
import { Button, Checkbox, Chip, FIELD, InputField, LinkButton, Loading, Notice, Radio, Row, Section, SelectField } from '../components/ui.tsx'
import { formatDate, formatDateTime } from '../format.ts'
import {
  LANGUAGES_KEY,
  chosenLanguage,
  deletes,
  heldByTwoFactor,
  keptChoices,
  keptWords,
  languageChoices,
  languageName,
  sessionDayChoices,
  signInWords,
} from '../organizationSettings.ts'
import type { Kept } from '../organizationSettings.ts'
import { EVENT_ORDER, WEBHOOK_EVENTS, chosenEvents, deliveryWords, describeWebhook, subjectWords, webhookProblem } from '../webhooks.ts'
import { ShareLinksSection } from './ShareLinksSection.tsx'

const MEMBERS_KEY = ['organization', 'members'] as const
const INVITATIONS_KEY = ['organization', 'invitations'] as const
const KEYS_KEY = ['organization', 'keys'] as const
const WEBHOOKS_KEY = ['organization', 'webhooks'] as const
const WEBHOOK_URL = 'webhook-url'

export function OrganizationPage() {
  const me = useMe()
  const { hash } = useLocation()
  // A link to a section opens the page there, with its first field ready to type in.
  useEffect(() => {
    const section = hash ? document.getElementById(hash.slice(1)) : null
    if (!section) return
    section.scrollIntoView({ block: 'start' })
    section.querySelector<HTMLInputElement>('input')?.focus({ preventScroll: true })
  }, [hash])
  return (
    <div className="h-full overflow-y-auto">
      <div className="mx-auto max-w-2xl px-6 py-10">
        <div className="mb-6">
          <h1 className="text-2xl font-semibold tracking-tight">Settings</h1>
          <p className="mt-1 text-[13px] text-muted">The team’s name, the settings and how everyone signs in, the API keys and webhooks, and the members.</p>
        </div>
        <div className="space-y-5">
          <NameSection me={me} />
          <SettingsSection me={me} />
          <SecuritySection me={me} />
          {isWithin('admin', me.role) && (
            <>
              <ApiKeysSection me={me} />
              <WebhooksSection />
              <ShareLinksSection me={me} />
            </>
          )}
          <MembersSection me={me} />
          {isWithin('admin', me.role) && <InvitationsSection me={me} />}
        </div>
      </div>
    </div>
  )
}

function NameSection({ me }: { me: Me }) {
  const queryClient = useQueryClient()
  const [name, setName] = useState(me.organization.name)
  const rename = useMutation({
    mutationFn: () => organizations.change({ name }),
    onSuccess: (account) => setSignedIn(queryClient, account),
  })
  const mayRename = me.role === 'owner' || me.role === 'admin'
  const changed = name.trim() !== me.organization.name

  function submit(event: FormEvent) {
    event.preventDefault()
    if (changed && name.trim()) rename.mutate()
  }

  return (
    <Section title="General">
      {mayRename ? (
        <form onSubmit={submit} className="max-w-sm space-y-3">
          <InputField
            label="Your team’s name"
            hint="Shown in the header and in the mail Emudoc sends."
            maxLength={200}
            required
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          {rename.isError && <Notice tone="bad">{rename.error.message}</Notice>}
          <div className="flex items-center gap-3">
            <Button type="submit" variant="primary" disabled={!changed || !name.trim() || rename.isPending}>
              Rename
            </Button>
            {rename.isSuccess && !changed && <span className="text-[13px] text-muted">Renamed.</span>}
          </div>
        </form>
      ) : (
        <p className="text-[13px] text-muted">Only the owners and admins can change it.</p>
      )}
      <dl className="mt-4 divide-y divide-line border-t border-line">
        {!mayRename && <Row label="Your team’s name">{me.organization.name}</Row>}
        <Row label="Your role">
          <Chip>{ROLE_LABELS[me.role]}</Chip>
        </Row>
        <Row label="Identifier">
          <code className="font-mono text-xs">{me.organization.slug}</code>
        </Row>
        <Row label="Usage">
          <Link to="/settings/usage" className="font-medium text-accent hover:underline">
            See what Emudoc holds and has used
          </Link>
        </Row>
        {isWithin('admin', me.role) && (
          <Row label="Administration">
            <Link to="/admin" className="font-medium text-accent hover:underline">
              See the jobs, services and costs
            </Link>
          </Row>
        )}
      </dl>
    </Section>
  )
}

// The language the documents are searched in, how long a chat and an audit log entry are kept,
// and how the members are told each kind of notice until they choose
// (backend/app/api/organizations.py). Owners and admins change them as they choose; the others
// read the first three.
function SettingsSection({ me }: { me: Me }) {
  const organization = me.organization
  const mayChange = isWithin('admin', me.role)
  const languages = useQuery({ queryKey: LANGUAGES_KEY, queryFn: organizations.languages, staleTime: Infinity, enabled: mayChange })

  if (!mayChange) {
    return (
      <Section title="Searching and keeping" description="Chosen by the owners and admins for everyone.">
        <dl className="divide-y divide-line border-t border-line">
          <Row label="Language">{organization.language === null ? 'As Emudoc searches by default' : languageName(organization.language)}</Row>
          <Row label="Chats kept">{keptWords(organization.chat_days)}</Row>
          <Row label="Audit log kept">{keptWords(organization.audit_days, 'entries')}</Row>
        </dl>
      </Section>
    )
  }

  return (
    <Section title="Searching, keeping and notices" description="Chosen for everyone.">
      <div className="max-w-md space-y-4">
        {languages.data && <LanguageChoice me={me} languages={languages.data} />}
        <KeptDays me={me} what="chats" />
        <KeptDays me={me} what="entries" />
      </div>
      <h3 className="mt-5 mb-2 text-[13px] font-medium">How members are told, until they choose for themselves</h3>
      <NoticeChoices
        key={JSON.stringify(organization.notice_defaults)}
        saved={organization.notice_defaults}
        change={(choice) => organizations.change({ notices: [choice] })}
      />
    </Section>
  )
}

// The select shows the choice being saved, then the saved one, which a failure leaves as it was.
function LanguageChoice({ me, languages }: { me: Me; languages: Languages }) {
  const queryClient = useQueryClient()
  const save = useMutation({
    mutationFn: (chosen: string) => organizations.change({ language: chosen || null }),
    onSuccess: (account) => setSignedIn(queryClient, account),
  })
  const language = save.isPending ? save.variables : chosenLanguage(me.organization, languages)

  return (
    <div className="space-y-2">
      <SelectField
        label="Language of the documents"
        hint="Search matches the words of the documents by their stems in this language, and answers are in it when a question does not show another. Documents indexed before move to it within minutes."
        value={language}
        disabled={save.isPending}
        onChange={(event) => save.mutate(event.target.value)}
      >
        {languageChoices(languages).map((choice) => (
          <option key={choice.value} value={choice.value}>
            {choice.label}
          </option>
        ))}
      </SelectField>
      {save.isError && <Notice tone="bad">{save.error.message}</Notice>}
    </div>
  )
}

// A shorter time deletes chats for every member, or audit log entries, so it is saved by a
// button, after the page has said what goes; once saved, the choice is the saved one, and a
// failure leaves it to try again.
function KeptDays({ me, what }: { me: Me; what: Kept }) {
  const queryClient = useQueryClient()
  const saved = what === 'chats' ? me.organization.chat_days : me.organization.audit_days
  const [days, setDays] = useState(saved === null ? '' : String(saved))
  const save = useMutation({
    mutationFn: organizations.change,
    onSuccess: (account) => setSignedIn(queryClient, account),
  })
  const chosen = days === '' ? null : Number(days)
  const warning = deletes(saved, chosen, what)

  return (
    <div className="space-y-2">
      <div className="flex items-end gap-3">
        <SelectField
          label={what === 'chats' ? 'Chats kept' : 'Audit log kept'}
          className="min-w-0 flex-1"
          value={days}
          disabled={save.isPending}
          onChange={(event) => setDays(event.target.value)}
        >
          {keptChoices(saved, what).map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </SelectField>
        <Button onClick={() => save.mutate(what === 'chats' ? { chat_days: chosen } : { audit_days: chosen })} disabled={chosen === saved || save.isPending}>
          Save
        </Button>
      </div>
      {warning && chosen !== saved && <Notice tone="warn">{warning}</Notice>}
      {save.isError && <Notice tone="bad">{save.error.message}</Notice>}
    </div>
  )
}

// How its members sign in (backend/app/security.py): whether two-factor is required, which only someone who signs in
// with it may turn on, and how often they sign in again; and the way to its audit log. Owners and admins change them;
// the others read them.
function SecuritySection({ me }: { me: Me }) {
  const organization = me.organization
  const signIn = signInWords(organization.session_days ?? organization.max_session_days)
  if (!isWithin('admin', me.role)) {
    return (
      <Section title="Security" description="Chosen by the owners and admins for everyone.">
        <dl className="divide-y divide-line border-t border-line">
          <Row label="Two-factor sign-in">{organization.mfa_required ? 'Required' : 'Up to each member'}</Row>
          <Row label="Sign in again">{signIn}</Row>
        </dl>
      </Section>
    )
  }

  return (
    <Section title="Security" description="How everyone signs in, and what was done in Emudoc.">
      <div className="max-w-md space-y-4">
        <RequireTwoFactor me={me} />
        <SessionDays me={me} />
      </div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4 text-[13px]">
        <span className="text-muted">Who signed in, changed, shared or deleted what, and when.</span>
        <LinkButton to="/settings/audit">
          <History className="size-4" />
          Audit log
        </LinkButton>
      </div>
    </Section>
  )
}

// Turning it on holds every member without two-factor until they set it up, so the page names them first; it cannot
// be turned on by someone who would be held themselves.
function RequireTwoFactor({ me }: { me: Me }) {
  const queryClient = useQueryClient()
  const organization = me.organization
  const [asking, setAsking] = useState(false)
  const members = useQuery({ queryKey: MEMBERS_KEY, queryFn: organizations.members })
  const save = useMutation({
    mutationFn: (on: boolean) => organizations.change({ mfa_required: on }),
    onSuccess: (account) => {
      setAsking(false)
      setSignedIn(queryClient, account)
    },
  })
  const held = members.data ? heldByTwoFactor(members.data) : null
  const checked = save.isPending ? save.variables : organization.mfa_required

  function toggle(on: boolean) {
    if (asking) setAsking(false)
    else if (on && held) setAsking(true)
    else save.mutate(on)
  }

  return (
    <div className="space-y-2">
      <Checkbox
        label={
          <>
            <span className="font-medium">Require two-factor sign-in</span>
            <span className="block text-muted">
              Everyone signs in with a code from an authenticator app as well, those who sign in through Google or
              Microsoft too.
            </span>
          </>
        }
        checked={checked || asking}
        disabled={save.isPending || members.isPending || (!organization.mfa_required && !me.mfa_enabled)}
        onChange={(event) => toggle(event.target.checked)}
      />
      {!organization.mfa_required && !me.mfa_enabled && (
        <p className="pl-6.5 text-[13px] text-muted">
          <Link to="/account" className="font-medium text-accent hover:underline">
            Turn it on for your own account
          </Link>{' '}
          first: once it is required, nobody works in Emudoc without it.
        </p>
      )}
      {asking && held && (
        <div className="space-y-2 pl-6.5">
          <Notice tone="warn">{held}</Notice>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => save.mutate(true)} disabled={save.isPending}>
              Require it
            </Button>
            <Button variant="ghost" onClick={() => setAsking(false)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {save.isError && <Notice tone="bad">{save.error.message}</Notice>}
    </div>
  )
}

// A shorter time signs out every member who signed in longer ago at their next request, so it is saved by a button.
function SessionDays({ me }: { me: Me }) {
  const queryClient = useQueryClient()
  const organization = me.organization
  const [days, setDays] = useState(organization.session_days === null ? '' : String(organization.session_days))
  const save = useMutation({
    mutationFn: organizations.change,
    onSuccess: (account) => setSignedIn(queryClient, account),
  })
  const chosen = days === '' ? null : Number(days)

  return (
    <div className="space-y-2">
      <div className="flex items-end gap-3">
        <SelectField
          label="Sign in again"
          className="min-w-0 flex-1"
          value={days}
          disabled={save.isPending}
          onChange={(event) => setDays(event.target.value)}
        >
          {sessionDayChoices(organization).map((choice) => (
            <option key={choice.value} value={choice.value}>
              {choice.label}
            </option>
          ))}
        </SelectField>
        <Button onClick={() => save.mutate({ session_days: chosen })} disabled={chosen === organization.session_days || save.isPending}>
          Save
        </Button>
      </div>
      <p className="text-xs text-muted">A member who signed in longer ago is asked to sign in again at their next step.</p>
      {save.isError && <Notice tone="bad">{save.error.message}</Notice>}
    </div>
  )
}

// Owners and admins only. A key acts as the member who makes it, within their role and its scope, and reaches the
// projects alone (backend/app/apikeys.py). It is shown once, as it is made or rolled; the list shows its first
// characters after that. Only its own member rolls a key, since the new one acts as them; any owner or admin revokes.
function ApiKeysSection({ me }: { me: Me }) {
  const queryClient = useQueryClient()
  const keys = useQuery({ queryKey: KEYS_KEY, queryFn: organizations.keys })
  const [name, setName] = useState('')
  const [scope, setScope] = useState<ApiKeyScope>('read')
  const [days, setDays] = useState(KEY_DAYS[0].value)
  const [shown, setShown] = useState<ApiKeyMade | null>(null)
  const make = useMutation({
    mutationFn: () => organizations.makeKey({ name: name.trim(), scope, days: daysOf(days) }),
    onSuccess: (made) => {
      setName('')
      setShown(made)
      void queryClient.invalidateQueries({ queryKey: KEYS_KEY })
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (name.trim()) make.mutate()
  }

  return (
    <Section
      id="api-keys"
      title="API keys"
      description="A program calls Emudoc with a key as the member who made it: it reads what you may in the projects, and with the write scope changes it, but nothing of the accounts or of Settings."
    >
      {shown && <NewKey made={shown} onDone={() => setShown(null)} />}
      <form onSubmit={submit} className="space-y-3">
        <div className="flex flex-wrap items-end gap-2">
          <InputField
            label="Name"
            required
            maxLength={100}
            autoComplete="off"
            placeholder="Invoices sync"
            className="min-w-48 flex-1"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
          <SelectField label="Runs for" value={days} onChange={(event) => setDays(event.target.value)}>
            {KEY_DAYS.map((choice) => (
              <option key={choice.value} value={choice.value}>
                {choice.label}
              </option>
            ))}
          </SelectField>
        </div>
        <fieldset className="space-y-2">
          <legend className="sr-only">What it may do</legend>
          {(Object.keys(SCOPES) as ApiKeyScope[]).map((option) => (
            <Radio
              key={option}
              name="api-key-scope"
              label={SCOPES[option].label}
              hint={SCOPES[option].hint}
              checked={scope === option}
              onChange={() => setScope(option)}
            />
          ))}
        </fieldset>
        <Button type="submit" variant="primary" icon={<KeyRound className="size-4" />} disabled={!name.trim() || make.isPending}>
          Make a key
        </Button>
        <p className="text-[13px] text-muted">
          With a key that reads and writes, the upload client sends a folder from a computer into a project, or each file a
          scanner saves to one:{' '}
          <a href={UPLOAD_CLIENT} download className="font-medium text-accent hover:underline">
            download the upload client
          </a>
          , give it the key in <code className="font-mono">EMUDOC_API_KEY</code>, and{' '}
          <code className="font-mono">python3 emudoc_upload.py --help</code> says how to run it.
        </p>
      </form>
      {make.isError && (
        <div className="mt-3">
          <Notice tone="bad">{make.error.message}</Notice>
        </div>
      )}
      {keys.isPending && <Loading />}
      {keys.isError && <Notice tone="bad">{keys.error.message}</Notice>}
      {keys.data &&
        (keys.data.length ? (
          <ul className="mt-4 divide-y divide-line border-t border-line">
            {keys.data.map((apiKey) => (
              <ApiKeyRow key={apiKey.id} me={me} apiKey={apiKey} onRolled={setShown} />
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-[13px] text-muted">There are no API keys yet.</p>
        ))}
    </Section>
  )
}

/** A key just made or rolled, which nothing shows again, with how a program sends it. */
function NewKey({ made, onDone }: { made: ApiKeyMade; onDone: () => void }) {
  const [copied, setCopied] = useState(false)

  async function copy() {
    try {
      await navigator.clipboard.writeText(made.key)
      setCopied(true)
    } catch {
      // The clipboard can be unavailable; the key is on screen to copy by hand.
    }
  }

  return (
    <div className="mb-4 space-y-3 text-[13px]">
      <Notice tone="warn">
        Copy the key “{made.name}” now: it is not shown again. Whoever holds it acts as you in the projects, so
        keep it where you keep passwords.
      </Notice>
      <code className="block rounded-md border border-line bg-sunken px-3 py-2 font-mono text-xs break-all select-all">{made.key}</code>
      <p className="text-muted">
        A program sends it in a header, as in{' '}
        <code className="font-mono text-xs break-all">{callWith(made.key, window.location.origin)}</code>
      </p>
      {made.scope === 'write' && (
        <p className="text-muted">
          The upload client takes it from its variable, as in{' '}
          <code className="font-mono text-xs break-all">{uploadWith(made.key, window.location.origin)}</code>
        </p>
      )}
      <div className="flex gap-2">
        <Button icon={copied ? <Check className="size-4" /> : <Copy className="size-4" />} onClick={copy}>
          {copied ? 'Copied' : 'Copy the key'}
        </Button>
        <Button variant="primary" onClick={onDone}>
          I have saved it
        </Button>
      </div>
    </div>
  )
}

// Rolling and revoking each stop the program that holds the key at once, so each asks first.
function ApiKeyRow({ me, apiKey, onRolled }: { me: Me; apiKey: ApiKey; onRolled: (made: ApiKeyMade) => void }) {
  const queryClient = useQueryClient()
  const [asking, setAsking] = useState<'roll' | 'revoke' | null>(null)
  const done = () => {
    setAsking(null)
    void queryClient.invalidateQueries({ queryKey: KEYS_KEY })
  }
  const roll = useMutation({
    mutationFn: () => organizations.rollKey(apiKey.id),
    onSuccess: (made) => {
      done()
      onRolled(made)
    },
  })
  const revoke = useMutation({ mutationFn: () => organizations.revokeKey(apiKey.id), onSuccess: done })
  const busy = roll.isPending || revoke.isPending
  const error = roll.error ?? revoke.error

  return (
    <li className="py-2.5 text-[13px]">
      {/* The key's line is what tells keys apart, so it wraps rather than being cut, the buttons below it on a phone. */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <div className="min-w-56 flex-1">
          <p className="font-medium break-words">{apiKey.name}</p>
          <p className={`text-xs ${apiKey.expired ? 'text-warn' : 'text-muted'}`}>{describeKey(apiKey)}</p>
        </div>
        <Chip>{SCOPES[apiKey.scope].label}</Chip>
        {mayRoll(apiKey, me) && (
          <Button variant="ghost" onClick={() => setAsking('roll')} disabled={busy}>
            Roll
          </Button>
        )}
        <Button variant="ghost" onClick={() => setAsking('revoke')} disabled={busy}>
          Revoke
        </Button>
      </div>
      {asking && (
        <div className="mt-2 space-y-2">
          <Notice tone="warn">
            {asking === 'roll'
              ? `Roll “${apiKey.name}”? You get a new key at once, and programs using this one stop until they are given it.`
              : `Revoke “${apiKey.name}”? Programs using it stop at once.`}
          </Notice>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => (asking === 'roll' ? roll.mutate() : revoke.mutate())} disabled={busy}>
              {asking === 'roll' ? 'Roll it' : 'Revoke it'}
            </Button>
            <Button variant="ghost" onClick={() => setAsking(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {error && (
        <div className="mt-2">
          <Notice tone="bad">{error.message}</Notice>
        </div>
      )}
    </li>
  )
}

// What happens in the organisation's projects, posted to its programs as it happens (backend/app/webhooks.py): a
// webhook is an address and the events it is told of, each signed with its secret, which is shown once.
function WebhooksSection() {
  const queryClient = useQueryClient()
  const hooks = useQuery({ queryKey: WEBHOOKS_KEY, queryFn: organizations.webhooks })
  const [shown, setShown] = useState<WebhookMade | null>(null)
  const make = useMutation({
    mutationFn: (body: { url: string; events: WebhookEvent[] }) => organizations.makeWebhook(body),
    onSuccess: (made) => {
      setShown(made)
      void queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEY })
    },
  })

  return (
    <Section
      id="webhooks"
      title="Webhooks"
      description="Emudoc posts what happens in the projects to your programs' addresses as it happens, each event signed with the webhook's secret: a document indexed, or not."
    >
      {shown && <NewSecret made={shown} onDone={() => setShown(null)} />}
      <WebhookForm
        action="Add the webhook"
        pending={make.isPending}
        onSubmit={(body, done) => make.mutate(body, { onSuccess: done })}
      />
      <p className="mt-3 text-[13px] text-muted">
        Each event carries what the versioned API answers for its document or run, and an{' '}
        <code className="font-mono">Emudoc-Signature</code> header your program checks with the secret:{' '}
        <code className="font-mono">t=</code> the time in seconds and <code className="font-mono">v1=</code> the
        HMAC-SHA256, in hex, of that time, a full stop and the body as sent.
      </p>
      {make.isError && (
        <div className="mt-3">
          <Notice tone="bad">{make.error.message}</Notice>
        </div>
      )}
      {hooks.isPending && <Loading />}
      {hooks.isError && <Notice tone="bad">{hooks.error.message}</Notice>}
      {hooks.data &&
        (hooks.data.length ? (
          <ul className="mt-4 divide-y divide-line border-t border-line">
            {hooks.data.map((hook) => (
              <WebhookRow key={hook.id} hook={hook} onRolled={setShown} />
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-[13px] text-muted">There are no webhooks yet.</p>
        ))}
    </Section>
  )
}

/** A webhook's address and events, to add one or change it; `done` clears the form once the server took it. */
function WebhookForm({
  hook,
  action,
  pending,
  onSubmit,
  onCancel,
}: {
  hook?: Webhook
  action: string
  pending: boolean
  onSubmit: (body: { url: string; events: WebhookEvent[] }, done: () => void) => void
  onCancel?: () => void
}) {
  const [url, setUrl] = useState(hook?.url ?? '')
  const [events, setEvents] = useState<WebhookEvent[]>(hook?.events ?? ['document.ready'])
  const problem = webhookProblem(url)

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!url.trim() || problem || !events.length) return
    onSubmit({ url: url.trim(), events: chosenEvents(events) }, () => {
      if (!hook) {
        setUrl('')
        setEvents(['document.ready'])
      }
    })
  }

  function toggle(event: WebhookEvent, on: boolean) {
    setEvents((chosen) => (on ? chosenEvents([...chosen, event]) : chosen.filter((other) => other !== event)))
  }

  return (
    <form onSubmit={submit} className="space-y-3">
      <InputField
        id={hook ? undefined : WEBHOOK_URL}
        label="Address"
        required
        inputMode="url"
        autoComplete="off"
        maxLength={2000}
        placeholder="https://hooks.example.com/emudoc"
        value={url}
        onChange={(event) => setUrl(event.target.value)}
        autoFocus={Boolean(hook)}
      />
      {problem && <p className="text-[13px] text-bad">{problem}</p>}
      <fieldset className="space-y-2">
        <legend className="mb-1 text-xs font-medium text-muted">What it is told of</legend>
        {EVENT_ORDER.map((event) => (
          <Checkbox
            key={event}
            label={
              <>
                {WEBHOOK_EVENTS[event].label} <code className="font-mono text-xs">{event}</code>
                <span className="block text-xs text-muted">{WEBHOOK_EVENTS[event].hint}</span>
              </>
            }
            checked={events.includes(event)}
            onChange={(change) => toggle(event, change.target.checked)}
          />
        ))}
      </fieldset>
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!url.trim() || Boolean(problem) || !events.length || pending}>
          {action}
        </Button>
        {onCancel && (
          <Button variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  )
}

/** A webhook just added or rolled, whose secret nothing shows again. The form's button it came from is disabled once
 * the form is cleared, which drops the focus: the keyboard goes on from the secret's first button. */
function NewSecret({ made, onDone }: { made: WebhookMade; onDone: () => void }) {
  const [copied, setCopied] = useState(false)
  const shown = useRef<HTMLDivElement>(null)
  useEffect(() => {
    shown.current?.querySelector('button')?.focus()
  }, [made])

  async function copy() {
    try {
      await navigator.clipboard.writeText(made.secret)
      setCopied(true)
    } catch {
      // The clipboard can be unavailable; the secret is on screen to copy by hand.
    }
  }

  return (
    <div ref={shown} className="mb-4 space-y-3 text-[13px]">
      <Notice tone="warn">
        Copy the secret of the webhook to {hostOf(made.url)} now: it is not shown again. Your program checks the
        signature of every event with it, so keep it where you keep passwords.
      </Notice>
      <code className="block rounded-md border border-line bg-sunken px-3 py-2 font-mono text-xs break-all select-all">{made.secret}</code>
      <div className="flex gap-2">
        <Button icon={copied ? <Check className="size-4" /> : <Copy className="size-4" />} onClick={copy}>
          {copied ? 'Copied' : 'Copy the secret'}
        </Button>
        <Button variant="primary" onClick={onDone}>
          I have saved it
        </Button>
      </div>
    </div>
  )
}

const hostOf = (url: string) => {
  try {
    return new URL(url).host
  } catch {
    return url
  }
}

// Rolling and removing each stop the program that checks the events at once, so each asks first; pausing is undone
// as easily as it is done.
function WebhookRow({ hook, onRolled }: { hook: Webhook; onRolled: (made: WebhookMade) => void }) {
  const queryClient = useQueryClient()
  const [asking, setAsking] = useState<'roll' | 'remove' | null>(null)
  const [editing, setEditing] = useState(false)
  const [log, setLog] = useState(false)
  const refresh = () => void queryClient.invalidateQueries({ queryKey: WEBHOOKS_KEY })
  const change = useMutation({
    mutationFn: (body: { url?: string; events?: WebhookEvent[]; enabled?: boolean }) => organizations.changeWebhook(hook.id, body),
    onSuccess: refresh,
  })
  const roll = useMutation({
    mutationFn: () => organizations.rollWebhook(hook.id),
    onSuccess: (made) => {
      setAsking(null)
      refresh()
      onRolled(made)
    },
  })
  const remove = useMutation({
    mutationFn: () => organizations.removeWebhook(hook.id),
    onSuccess: () => {
      refresh()
      // The row and the button that held the focus go: the keyboard goes on from the form.
      document.getElementById(WEBHOOK_URL)?.focus()
    },
  })
  const busy = change.isPending || roll.isPending || remove.isPending
  const error = change.error ?? roll.error ?? remove.error

  return (
    <li className="py-2.5 text-[13px]">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <div className="min-w-56 flex-1">
          <p className="font-mono text-xs break-all">{hook.url}</p>
          <p className="text-xs text-muted">{describeWebhook(hook)}</p>
          <div className="mt-1 flex flex-wrap gap-1">
            {hook.events.map((event) => (
              <Chip key={event}>{event}</Chip>
            ))}
          </div>
        </div>
        <Button variant="ghost" onClick={() => setLog((open) => !open)} aria-expanded={log}>
          Deliveries
        </Button>
        <Button variant="ghost" onClick={() => setEditing(true)} disabled={busy || editing}>
          Change
        </Button>
        <Button variant="ghost" onClick={() => change.mutate({ enabled: !hook.enabled })} disabled={busy}>
          {hook.enabled ? 'Pause' : 'Turn on'}
        </Button>
        <Button variant="ghost" onClick={() => setAsking('roll')} disabled={busy}>
          Roll the secret
        </Button>
        <Button variant="ghost" onClick={() => setAsking('remove')} disabled={busy}>
          Remove
        </Button>
      </div>
      {editing && (
        <div className="mt-3">
          <WebhookForm
            hook={hook}
            action="Save"
            pending={change.isPending}
            onSubmit={(body) => change.mutate(body, { onSuccess: () => setEditing(false) })}
            onCancel={() => setEditing(false)}
          />
        </div>
      )}
      {asking && (
        <div className="mt-2 space-y-2">
          <Notice tone="warn">
            {asking === 'roll'
              ? 'Roll its secret? You get a new one at once, every event from now on is signed with it, and your program refuses them until it is given it.'
              : `Remove the webhook to ${hostOf(hook.url)}? Nothing more is sent to it, and its delivery log goes with it.`}
          </Notice>
          <div className="flex gap-2">
            <Button variant="primary" onClick={() => (asking === 'roll' ? roll.mutate() : remove.mutate())} disabled={busy}>
              {asking === 'roll' ? 'Roll it' : 'Remove it'}
            </Button>
            <Button variant="ghost" onClick={() => setAsking(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
      {error && (
        <div className="mt-2">
          <Notice tone="bad">{error.message}</Notice>
        </div>
      )}
      {log && <DeliveryLog hook={hook} />}
    </li>
  )
}

const TONES = { good: 'text-good', warn: 'text-warn', bad: 'text-bad' } as const

/** A webhook's deliveries, the newest first, a page at a time: what each event was and how its last try went. */
function DeliveryLog({ hook }: { hook: Webhook }) {
  const deliveries = useInfiniteQuery({
    queryKey: [...WEBHOOKS_KEY, hook.id, 'deliveries', hook.last_delivery?.id ?? null],
    queryFn: ({ pageParam }) => organizations.webhookDeliveries(hook.id, pageParam),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_before,
  })
  const shown = deliveries.data?.pages.flatMap((page) => page.deliveries) ?? []

  return (
    <section aria-label={`Deliveries to ${hostOf(hook.url)}`} className="mt-3 rounded-md border border-line bg-sunken px-3 py-2">
      {deliveries.isPending && <p className="text-xs text-muted">Loading the deliveries…</p>}
      {deliveries.isError && <Notice tone="bad">{deliveries.error.message}</Notice>}
      {deliveries.data && !shown.length && <p className="text-xs text-muted">Nothing was sent to it yet.</p>}
      {shown.length > 0 && (
        <ul className="divide-y divide-line">
          {shown.map((delivery) => {
            const words = deliveryWords(delivery)
            return (
              <li key={delivery.id} className="py-2 text-xs">
                <p>
                  <span className={`font-medium ${TONES[words.tone]}`}>{words.state}</span> ·{' '}
                  <code className="font-mono">{delivery.event_type}</code> · {subjectWords(delivery)} ·{' '}
                  {formatDateTime(delivery.created_at)}
                </p>
                {words.detail && <p className="text-muted">{words.detail}</p>}
                <p className="font-mono text-muted break-all">{delivery.event_id}</p>
              </li>
            )
          })}
        </ul>
      )}
      {deliveries.hasNextPage && (
        <Button variant="ghost" onClick={() => void deliveries.fetchNextPage()} disabled={deliveries.isFetchingNextPage}>
          Show older deliveries
        </Button>
      )}
    </section>
  )
}

function MembersSection({ me }: { me: Me }) {
  const members = useQuery({ queryKey: MEMBERS_KEY, queryFn: organizations.members })
  const handOver = me.role === 'owner' ? ' Handing over makes another member an owner, and you an admin.' : ''

  return (
    <Section
      title="Members"
      description={`Everyone who works in Emudoc. Viewers read the projects and ask questions, members also change them, admins also manage the members, and owners the owners too.${handOver}`}
    >
      {members.isPending && <Loading />}
      {members.isError && <Notice tone="bad">{members.error.message}</Notice>}
      {members.data && (
        <ul className="divide-y divide-line">
          {members.data.map((member) => (
            <MemberRow key={member.user_id} me={me} member={member} />
          ))}
        </ul>
      )}
    </Section>
  )
}

// What the server lets the user do to another member: an owner anything, an admin anything to
// anyone but an owner (backend/app/api/organizations.py); their own role nobody changes here.
function MemberRow({ me, member }: { me: Me; member: Member }) {
  const queryClient = useQueryClient()
  // Handing the organisation over asks for the password; removing and a reset link ask to be
  // sure, and a link that moves the account for the address it moves to.
  const [open, setOpen] = useState<'hand over' | 'remove' | 'reset' | 'address' | null>(null)
  const refresh = () => queryClient.invalidateQueries({ queryKey: MEMBERS_KEY })
  const changeRole = useMutation({
    mutationFn: (role: Role) => organizations.changeRole(member.user_id, role),
    // Shown at once, and in the list's order once it is fetched again.
    onSuccess: (changed) =>
      queryClient.setQueryData<Member[]>(MEMBERS_KEY, (list) => list?.map((m) => (m.user_id === changed.user_id ? changed : m))),
    onSettled: refresh,
  })
  const remove = useMutation({
    mutationFn: () => organizations.removeMember(member.user_id),
    onSuccess: () => void refresh(),
  })
  const yours = member.user_id === me.id
  const manageable = !yours && isWithin('admin', me.role) && isWithin(member.role, me.role)
  const name = member.name || member.email

  return (
    <li className="py-2.5 text-[13px]">
      <div className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="flex items-center gap-2">
            <span className="truncate font-medium">{name}</span>
            {yours && <Chip tone="accent">You</Chip>}
            {member.mfa_enabled === false && <Chip>No two-factor</Chip>}
          </p>
          <p className="truncate text-xs text-muted">
            {member.name && <>{member.email} · </>}
            Member since {formatDate(member.joined_at)}
            {isWithin('admin', me.role) && <> · {lastSeenWords(member.last_seen_at)}</>}
          </p>
        </div>
        {manageable ? (
          <select
            aria-label={`Role of ${name}`}
            className={`${FIELD} w-auto! py-1 text-[13px]`}
            value={changeRole.isPending ? changeRole.variables : member.role}
            disabled={changeRole.isPending || remove.isPending}
            onChange={(event) => changeRole.mutate(event.target.value as Role)}
          >
            {ROLES.filter((option) => isWithin(option, me.role)).map((option) => (
              <option key={option} value={option}>
                {ROLE_LABELS[option]}
              </option>
            ))}
          </select>
        ) : (
          <Chip>{ROLE_LABELS[member.role]}</Chip>
        )}
        {me.role === 'owner' && member.role !== 'owner' && open === null && (
          <Button variant="ghost" onClick={() => setOpen('hand over')}>
            Hand over…
          </Button>
        )}
        {manageable && open === null && (
          <Button variant="ghost" onClick={() => setOpen('reset')}>
            Reset password…
          </Button>
        )}
        {manageable && open === null && (
          <Button variant="ghost" onClick={() => setOpen('address')}>
            Change address…
          </Button>
        )}
        {manageable && open === null && (
          <Button variant="ghost" onClick={() => setOpen('remove')}>
            Remove…
          </Button>
        )}
      </div>
      {changeRole.isError && (
        <div className="mt-2">
          <Notice tone="bad">{changeRole.error.message}</Notice>
        </div>
      )}
      {open === 'hand over' && <HandOverForm me={me} successor={member} onClose={() => setOpen(null)} />}
      {open === 'reset' && <ResetLinkForm member={member} onClose={() => setOpen(null)} />}
      {open === 'address' && <EmailLinkForm member={member} onClose={() => setOpen(null)} />}
      {open === 'remove' && (
        <div className="mt-3 max-w-md space-y-3">
          <Notice tone="warn">
            Remove {name}? Their private chats in the projects go, the chats they shared stay.
            Only an invitation lets them back in.
          </Notice>
          {remove.isError && <Notice tone="bad">{remove.error.message}</Notice>}
          <div className="flex gap-2">
            <Button variant="danger" icon={<UserMinus className="size-4" />} onClick={() => remove.mutate()} disabled={remove.isPending}>
              Remove {name}
            </Button>
            <Button variant="ghost" onClick={() => setOpen(null)}>
              Cancel
            </Button>
          </div>
        </div>
      )}
    </li>
  )
}

/** When a member was last seen, for an owner or admin: their sessions' latest, kept a month after each ends. */
function lastSeenWords(seen: string | null): string {
  return seen ? `last seen ${formatDateTime(seen)}` : 'not seen in the last month'
}

// A link that sets the member's password, for a member who forgot theirs where the install mails
// nothing (backend/app/signups.py). Whoever opens it chooses the password, so it is made only once
// asked twice, and its making is in the audit log.
function ResetLinkForm({ member, onClose }: { member: Member; onClose: () => void }) {
  const make = useMutation({ mutationFn: () => organizations.resetLink(member.user_id) })
  const name = member.name || member.email

  return (
    <div className="mt-3 max-w-lg space-y-3">
      {make.isSuccess ? (
        <>
          <HandedLink label={`Password link for ${name}`} link={make.data.link} />
          <p className="text-xs text-muted">
            It works once, until {formatDateTime(make.data.expires_at)}, and signs {name} out everywhere; two-factor
            sign-in, if on, still holds. It is not shown again.
          </p>
          <Button variant="ghost" onClick={onClose}>
            Done
          </Button>
        </>
      ) : (
        <>
          <Notice tone="warn">
            Make a link that sets {name}'s password? Whoever opens it chooses the password, so hand it to {name} alone.
            Their earlier links stop working.
          </Notice>
          {make.isError && <Notice tone="bad">{make.error.message}</Notice>}
          <div className="flex gap-2">
            <Button variant="primary" icon={<KeyRound className="size-4" />} onClick={() => make.mutate()} disabled={make.isPending}>
              Make the link
            </Button>
            <Button variant="ghost" onClick={onClose}>
              Cancel
            </Button>
          </div>
        </>
      )}
    </div>
  )
}

// A link that moves the member's account to the address they asked for, for a member who moves
// where the install mails nothing, so that no link sent to the new address could confirm it
// (backend/app/api/organizations.py). Opening it confirms the address, the owner or admin
// vouching for it, and its making is in the audit log.
function EmailLinkForm({ member, onClose }: { member: Member; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [email, setEmail] = useState('')
  const make = useMutation({
    mutationFn: () => organizations.emailLink(member.user_id, email.trim()),
    // The list shows the new address once the link is opened and the list fetched again.
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: MEMBERS_KEY }),
  })
  const name = member.name || member.email

  function submit(event: FormEvent) {
    event.preventDefault()
    if (email.trim()) make.mutate()
  }

  if (make.isSuccess) {
    return (
      <div className="mt-3 max-w-lg space-y-3">
        <HandedLink label={`Address link for ${name}`} link={make.data.link} />
        <p className="text-xs text-muted">
          Opened, it makes {email.trim().toLowerCase()} the address {name} signs in with, confirmed. It works once, until{' '}
          {formatDateTime(make.data.expires_at)}, and it is not shown again.
        </p>
        <Button variant="ghost" onClick={onClose}>
          Done
        </Button>
      </div>
    )
  }

  return (
    <form onSubmit={submit} className="mt-3 max-w-md space-y-3">
      <p className="text-[13px] text-muted">
        Make a link that moves {name}'s account from {member.email} to the address they asked for. Whoever opens it makes
        the change, so hand it to {name} alone. Their earlier links stop working.
      </p>
      <InputField
        label="New email address"
        type="email"
        autoComplete="off"
        required
        autoFocus
        value={email}
        onChange={(event) => setEmail(event.target.value)}
      />
      {make.isError && <Notice tone="bad">{make.error.message}</Notice>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" icon={<AtSign className="size-4" />} disabled={!email.trim() || make.isPending}>
          Make the link
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

// Confirmed as deleting the account is: by the password, or the address typed out for an account
// that signs in only through a provider.
function HandOverForm({ me, successor, onClose }: { me: Me; successor: Member; onClose: () => void }) {
  const queryClient = useQueryClient()
  const [confirmation, setConfirmation] = useState('')
  const handOver = useMutation({
    mutationFn: () =>
      organizations.handOver(
        me.has_password
          ? { user_id: successor.user_id, password: confirmation }
          : { user_id: successor.user_id, email: confirmation },
      ),
    onSuccess: (account) => {
      setSignedIn(queryClient, account)
      void queryClient.invalidateQueries({ queryKey: MEMBERS_KEY })
      onClose()
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (confirmation.trim()) handOver.mutate()
  }

  return (
    <form onSubmit={submit} className="mt-3 max-w-sm space-y-3">
      <Notice tone="warn">
        {successor.name || successor.email} becomes an owner, and you an admin: only an owner can make you one again.
      </Notice>
      {me.has_password ? (
        <PasswordField
          label="Your password"
          autoComplete="current-password"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
        />
      ) : (
        <InputField
          label={`Type ${me.email} to confirm`}
          autoComplete="off"
          required
          value={confirmation}
          onChange={(event) => setConfirmation(event.target.value)}
        />
      )}
      {handOver.isError && <Notice tone="bad">{handOver.error.message}</Notice>}
      <div className="flex gap-2">
        <Button type="submit" variant="primary" disabled={!confirmation.trim() || handOver.isPending}>
          Hand over
        </Button>
        <Button variant="ghost" onClick={onClose}>
          Cancel
        </Button>
      </div>
    </form>
  )
}

// Owners and admins only, as the server holds them: who is invited, and inviting more.
function InvitationsSection({ me }: { me: Me }) {
  const queryClient = useQueryClient()
  const invitations = useQuery({ queryKey: INVITATIONS_KEY, queryFn: organizations.invitations })
  const [email, setEmail] = useState('')
  const [role, setRole] = useState<Role>('member')
  // An install that mails nothing hands the invitation's link to whoever invites (S.1).
  const mailed = useAuthOptions().data?.mail ?? true
  const invite = useMutation({
    mutationFn: () => organizations.invite({ email: email.trim(), role }),
    onSuccess: () => {
      setEmail('')
      void queryClient.invalidateQueries({ queryKey: INVITATIONS_KEY })
    },
  })

  function submit(event: FormEvent) {
    event.preventDefault()
    if (email.trim()) invite.mutate()
  }

  return (
    <Section
      id="invitations"
      title="Invitations"
      description={`Invite someone by their email address: ${mailed ? 'the link they are sent' : 'the link shown here once you invite them, which you pass on yourself since this Emudoc sends no email,'} lets them join with the role you choose, and makes their account if they have none. An invitation runs out after a week unless it is accepted or revoked first.`}
    >
      <form onSubmit={submit} className="flex flex-wrap items-end gap-2">
        <InputField
          label="Email"
          type="email"
          required
          autoComplete="off"
          className="min-w-56 flex-1"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <SelectField label="Role" value={role} onChange={(event) => setRole(event.target.value as Role)}>
          {ROLES.filter((option) => isWithin(option, me.role)).map((option) => (
            <option key={option} value={option}>
              {ROLE_LABELS[option]}
            </option>
          ))}
        </SelectField>
        <Button type="submit" variant="primary" icon={<UserPlus className="size-4" />} disabled={!email.trim() || invite.isPending}>
          Invite
        </Button>
      </form>
      <div className="mt-3 space-y-3">
        {invite.isError && <Notice tone="bad">{invite.error.message}</Notice>}
        {invite.isSuccess && <SentInvitation sent={invite.data} />}
      </div>
      {invitations.isPending && <Loading />}
      {invitations.isError && <Notice tone="bad">{invitations.error.message}</Notice>}
      {invitations.data &&
        (invitations.data.length ? (
          <ul className="mt-3 divide-y divide-line border-t border-line">
            {invitations.data.map((invitation) => (
              <InvitationRow key={invitation.id} me={me} invitation={invitation} />
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-[13px] text-muted">Nobody is invited at the moment.</p>
        ))}
    </Section>
  )
}

function InvitationRow({ me, invitation }: { me: Me; invitation: Invitation }) {
  const queryClient = useQueryClient()
  const refresh = () => queryClient.invalidateQueries({ queryKey: INVITATIONS_KEY })
  const resend = useMutation({ mutationFn: () => organizations.resendInvitation(invitation.id), onSuccess: refresh })
  const revoke = useMutation({
    mutationFn: () => organizations.revokeInvitation(invitation.id),
    onSuccess: () => void refresh(),
  })
  const error = resend.error ?? revoke.error

  return (
    <li className="py-2.5 text-[13px]">
      <div className="flex items-center gap-3">
        <div className="min-w-0 flex-1">
          <p className="truncate font-medium">{invitation.email}</p>
          <p className="truncate text-xs text-muted">
            {invitation.invited_by && <>Sent by {invitation.invited_by} · </>}
            {invitation.expired ? (
              <span className="text-warn">Ran out on {formatDate(invitation.expires_at)}</span>
            ) : (
              <>Open until {formatDate(invitation.expires_at)}</>
            )}
          </p>
        </div>
        <Chip>{ROLE_LABELS[invitation.role]}</Chip>
        {/* Only an owner sends an owner's invitation again; anyone here may revoke one. */}
        {isWithin(invitation.role, me.role) && (
          <Button variant="ghost" onClick={() => resend.mutate()} disabled={resend.isPending || revoke.isPending}>
            {resend.isSuccess ? 'Sent' : 'Send again'}
          </Button>
        )}
        <Button variant="ghost" onClick={() => revoke.mutate()} disabled={resend.isPending || revoke.isPending}>
          Revoke
        </Button>
      </div>
      {error && (
        <div className="mt-2">
          <Notice tone="bad">{error.message}</Notice>
        </div>
      )}
      {resend.isSuccess && (
        <div className="mt-2">
          <SentInvitation sent={resend.data} />
        </div>
      )}
    </li>
  )
}
