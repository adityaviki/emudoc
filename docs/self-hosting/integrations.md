# Connected folders and webhooks

Both are optional. A connected folder keeps a project in step with a folder in a member's Google
Drive, Dropbox, OneDrive or SharePoint; each service needs an OAuth app you register. Webhooks
tell an organisation's programs when a document is ready, and need nothing set on the server.

## Connected folders

The app offers only the services you have set up, and none on the sample project. In the
library's "Connected folders", a member who may change the project connects a service, consents
to the app reading their files, then chooses one of their folders and where its files go in the
project. The app keeps the service's refresh token, encrypted with `ENCRYPTION_KEYS`
([The encryption keys](security.md#the-encryption-keys)).

### How syncing works

- A project holds at most 10 connected folders. Another folder of the same account is another
  connection.
- The worker syncs each folder every 15 minutes, and when a member clicks "Sync now". Uploads and
  answers go first.
- A sync first asks the service whether anything changed (one request when nothing did). When
  something did, it reads the folder whole and compares it with the last sync:
  - a new or changed file is downloaded and goes through an upload's checks (its type, its size,
    bytes the project holds already), into the folders of its path;
  - a changed file becomes a new version of its document, and the earlier file is kept (if the
    document is being indexed, the file waits for the next sync);
  - the document of a file no longer in the folder goes to the project's trash.
- A file is read once per version. One the project keeps, rejects, or a member deleted is not
  read again until it changes. A file with no bytes of its own is exported where the service
  allows it (below), and listed as left out where it does not.
- A sync takes at most 100 files, and queues the next one at once while more wait. A folder with
  more than 5,000 files below it syncs nothing.
- Nothing goes to the trash unless the folder was read whole. If the service stops answering, or
  the folder is deleted or no longer shared, every document stays as it is and the connection
  says why.
- What a sync adds counts as one upload by its member, with the usual notices. Its audit rows
  name the service, and the documents a sync puts in the trash get rows of their own.

A connection **pauses** until its member connects it again when the service no longer accepts
the grant (the member took the access back, or it lapsed), or when the member may no longer
change the project. It **goes**, with its grant, when its member is removed or their account is
deleted, or when a member disconnects it, which gives the grant back to the service. Its
documents stay in the library either way. A project in the trash holds its syncs back. A
connection whose folder was never chosen is forgotten after a day.

The log names a connection by its id, never a file or a folder.
`emudoc_connector_syncs_total` and `emudoc_connector_files_total` count the syncs and the files
they read ([Metrics](metrics.md)). A sync that failed is among the failed jobs, named "the
connected folder <id>".

### Setting up a service

Each service needs an OAuth client of its own, registered with this one redirect URI:

```text
{APP_URL}/api/connectors/callback
```

The app only reads from the service, and sends it nothing from the projects. The settings are
listed in [Settings](settings.md#mail-and-sign-in).

### Google Drive

In the Google Cloud console:

1. Enable the Google Drive API in the client's project.
2. Add the scope `https://www.googleapis.com/auth/drive.readonly` to its consent screen.
3. Make a "Web application" client with the redirect URI `{APP_URL}/api/connectors/callback`.
4. Set its id and secret as `GOOGLE_DRIVE_CLIENT_ID` and `GOOGLE_DRIVE_CLIENT_SECRET`. Without an
   id, Google Drive is not offered.

Use a different client from Google sign-in's, since this one's consent asks to read the member's
files.

> **Warning:** `drive.readonly` is a restricted scope. Until Google has verified the app
> (restricted scope verification, with a security assessment by an assessor Google names,
> renewed every year), only the test users listed on the consent screen may connect, at most a
> hundred. While the app is in testing, Google's grants lapse after seven days, so the
> connections pause every week.

Browsing starts at My Drive, the shared drives and what was shared with the member. Google's own
documents are exported: a Doc as a Word document, a Sheet as an Excel workbook, Slides and
Drawings as PDFs (Google exports at most 10 MB). Forms, sites and the like cannot be.

### Dropbox

In Dropbox's App Console:

1. Make a "Scoped access" app with "Full Dropbox" access.
2. Give it the permissions `files.metadata.read`, `files.content.read` and `account_info.read`.
   The consent asks for what the app has.
3. Add the redirect URI `{APP_URL}/api/connectors/callback`.
4. Set its App key and App secret as `DROPBOX_APP_KEY` and `DROPBOX_APP_SECRET`.

> **Warning:** An app in development may be linked by at most 500 accounts. Once 50 are linked,
> Dropbox gives two weeks to apply for production status before it stops linking more. Apply
> from the app's page in the console before then.

Browsing starts at the member's Dropbox. A folder stays connected when it moves. A Paper document
is exported as Markdown. A file Dropbox will not let be downloaded (a Google document kept there)
cannot be read.

### OneDrive

OneDrive and SharePoint, through Microsoft Graph. In Microsoft Entra ID, register an app with:

1. Its supported account types as `ONEDRIVE_TENANT` says: `common` (the default) for work,
   school and personal accounts, or a tenant id for one directory alone.
2. A Web redirect URI, `{APP_URL}/api/connectors/callback`.
3. A client secret.
4. The delegated Microsoft Graph permissions `offline_access`, `User.Read`, `Files.Read.All` and
   `Sites.Read.All`.

Set its application (client) id and the secret's value as `ONEDRIVE_CLIENT_ID` and
`ONEDRIVE_CLIENT_SECRET`.

Most directories let their users consent only to apps of a verified publisher, and some to none.
Verify the publisher (Microsoft Partner Network). An organisation's administrator may have to
grant the permissions for its users first.

> **Warning:** A client secret lasts as long as it was made for, two years at most. Make the next
> one before it runs out ([Rotating a key](runbooks.md#rotating-a-key)).

Browsing starts at the member's OneDrive ("My files") and the document libraries of the
SharePoint sites they follow (up to 20). A OneNote notebook cannot be read. Microsoft cannot take
back a single grant, so disconnecting only forgets it; a member can remove the app from their
account's "Apps" page.

## Webhooks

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
