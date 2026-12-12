# Webhooks

Webhooks are optional. They tell an organisation's programs when a document is ready.

An organisation's owners and admins add webhooks in the Webhooks section of Settings, which also
says how a program checks a signature. There is nothing to set on the server.

- The events are `document.ready` and `document.failed`, sent once a document's indexing has
  ended and no more is to run after it.
- The body is the versioned API's document in an envelope, `{id, type, created_at, data}`, listed
  under `webhooks` in the API's contract
  ([`backend/app/api/v1/openapi.json`](../../backend/app/api/v1/openapi.json)).
- It is signed with the webhook's secret the way Stripe signs its own:
  `Emudoc-Signature: t=…,v1=…`. The secret is encrypted with `ENCRYPTION_KEYS`, and
  `encrypt-secrets` covers it ([The encryption keys](security.md#the-encryption-keys)).
- Anything but a 2xx within 10 seconds is tried again with the same body, the wait doubling from
  a minute, 12 times over about 34 hours. A delivery the worker gives up on is in the
  organisation's delivery log, not among the failed jobs: the receiver is the member's to fix.

The worker posts to addresses members chose, so its machine must reach the internet on port 443.
In production it refuses plain HTTP, and any name that resolves, wholly or in part, into the
deployment's own network: a private, loopback, link-local, shared or reserved address, IPv4
inside IPv6 included, so the cloud instance's metadata address too. It connects to the address
it checked, follows no redirect, and ignores `HTTPS_PROXY`.

> **Note:** A deployment whose outgoing traffic must go through a proxy sends no webhooks.

The log names a delivery by its id and event, never the address.
`emudoc_webhook_deliveries_total` counts the tries by how they ended ([Metrics](metrics.md)).
What the addresses receive (a document's name, title, summary and how far it is indexed) goes to
a company the organisation chose ([What leaves the deployment](privacy.md#what-leaves-the-deployment)).
