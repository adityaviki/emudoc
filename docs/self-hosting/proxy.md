# TLS and the reverse proxy

The app does not speak TLS. A reverse proxy holds the certificate, answers browsers on port 443,
and forwards each request as plain HTTP to the API on `127.0.0.1:8000`. The compose file's `tls`
profile runs [Caddy](#caddy) for you; this page is also for running Caddy or [nginx](#nginx) of
your own.

## What the proxy must do

Both examples below do all of this.

- **Set the forwarded headers**, `X-Forwarded-Proto` and `X-Forwarded-For`
  ([below](#forwarded-headers)).
- **Serve the web app and the API under one name**, from one site block, and pass the browser's
  `Host` header on unchanged. Do not serve the built frontend from a CDN or under a second name.
  The app answers no request from another origin (no CORS headers, no preflight), and its
  defence against forged cross-site requests depends on that.
- **Add no security headers.** The app sets `Content-Security-Policy`, `X-Content-Type-Options`,
  `X-Frame-Options`, `Referrer-Policy` and `Permissions-Policy` on every response, and
  `Strict-Transport-Security` for a year once a request arrives over HTTPS, and always in
  production. Never set `Content-Security-Policy` at the proxy for every response: the files the
  app sends itself (an original, a page image, a thumbnail) carry `sandbox` instead, so that a
  browser runs nothing in an uploaded file.
- **Compress the page's own files, and nothing else.** The app does not compress; its 605 kB
  script shrinks to a third. Leave the API's answers as they are: an answer's events must reach
  the browser as each is written, and compressing a member's text beside a visitor's search
  words could leak the text through the compressed length (BREACH).
- **Pass an answer's event stream on unbuffered** ([below](#the-answer-stream)).
- **Limit the request body**: up to `MAX_UPLOAD_REQUEST_MB` (500 MB by default) on the upload
  routes alone, the page's and the versioned API's, and 1 MB elsewhere. The proxy then refuses a
  larger body before the app has read it.

The app sets `Cache-Control` itself: `public, max-age=31536000, immutable` on the hashed files
under `/assets/`, `no-cache` on the page, `theme.js` and `favicon.svg` (so a browser loads a new
release at its next visit), and `no-store` on the API's answers.

The app's HSTS header names neither `includeSubDomains` nor `preload`, which bind every subdomain
of the name to HTTPS. To add them, replace the header at the proxy:

- Caddy, in the site block:
  `header Strict-Transport-Security "max-age=63072000; includeSubDomains; preload"`
- nginx, in the location: `proxy_hide_header Strict-Transport-Security;` and an `add_header` of
  your own.

## Forwarded headers

The app reads the scheme from `X-Forwarded-Proto`, for the `Secure` flag on its cookies, and the
client's address from `X-Forwarded-For`, which the account page shows with each session.
Without the address, every session seems to come from the proxy. In production the `Secure`
flag is always set, and a request that still arrives as plain HTTP is logged as a
misconfiguration, with what to fix. The host comes from `APP_URL`, not from a header.

uvicorn believes these headers only from the addresses in `FORWARDED_ALLOW_IPS`, which defaults
to `127.0.0.1,::1`. A proxy on the same machine needs nothing more than the default command:

```bash
cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The compose file already names its network's gateway, where connections from a proxy on the host
arrive ([The image](image.md#running-it-without-the-compose-file)). A proxy that connects from
another address, such as another container, needs it named in the API's environment:
`FORWARDED_ALLOW_IPS=10.0.0.5`, or a network such as `10.0.0.0/24`. It is uvicorn's variable, not
a setting of the app, so it does not go in `.env`.

> **Warning:** `FORWARDED_ALLOW_IPS=*` trusts every connection. Use it only when nothing but the
> proxy can reach the port at all. Anyone else who can reach it would choose the address their
> session shows, and could claim to be on HTTPS.

## The answer stream

An answer arrives as server-sent events from `GET /api/chats/{id}/messages/{id}/events`. The
response stays open until the answer is finished, and sends nothing while the model thinks.

- **Do not buffer it.** The app sends `X-Accel-Buffering: no`, which nginx honours. Caddy streams
  a `text/event-stream` response as it comes.
- **Do not close it as idle.** The app writes a comment line after every 15 seconds of silence,
  so an idle timeout of a minute, most proxies' and load balancers' default, never runs out.

If a connection drops anyway, the browser follows the answer again from the last event it saw,
and nothing is lost.

## Caddy

Caddy obtains and renews the certificate, sets the forwarded headers, passes `Host` through,
keeps its connections to the app open, and streams answers with no read timeout unless you set
one. This is the whole `/etc/caddy/Caddyfile`. The compose file's `caddy` service (the `tls`
profile) runs the same from its `x-caddyfile`, with `{$APP_URL}` for the name, on the host's
network so that it reaches the API at `127.0.0.1:8000`.

```caddyfile
emudoc.example.com {
    # Caddy keeps no access log without this block; with it, the query is cut from each
    # address, since it carries a search's words (logs.md).
    log {
        format filter {
            wrap json
            fields {
                request>uri regexp \?.*$ ?…
            }
        }
    }
    # The upload routes alone, the page's and the versioned API's, take a large body,
    # MAX_UPLOAD_REQUEST_MB (500 by default); the proxy refuses a larger one before the app
    # has read it. Every other request is small.
    @uploads path_regexp ^/api/(v1/)?projects/[0-9]+/documents$
    request_body @uploads {
        max_size 500MB
    }
    @others not path_regexp ^/api/(v1/)?projects/[0-9]+/documents$
    request_body @others {
        max_size 1MB
    }
    # The page's own files compressed, the script to a third of its size; the API's answers
    # as the app sends them, an answer's events among them.
    @page not path /api /api/*
    encode @page gzip
    # Each request's id, which Caddy's access log names `uuid` and the app's lines
    # `request_id`; one the browser sent is replaced (logs.md).
    reverse_proxy 127.0.0.1:8000 {
        header_up X-Request-ID {http.request.uuid}
    }
}
```

## nginx

nginx needs the headers and the body limits set by hand. It also needs HTTP/1.1 and an empty
`Connection` header towards the app: without both, it opens a connection per request instead of
reusing the `upstream` block's pool. Its default `proxy_read_timeout` of a minute is enough for an
answer's stream. Both examples' access logs leave out the query, which carries a search's words
([Logs](logs.md)).

```nginx
# The path without its query, which carries a search's words (logs.md), and no Referer;
# last, the request's id, which the app's lines name too.
log_format emudoc '$remote_addr - [$time_local] "$request_method $uri $server_protocol" '
                  '$status $body_bytes_sent $request_time $request_id';

upstream emudoc {
    server 127.0.0.1:8000;
    # Connections to the app kept open between requests.
    keepalive 16;
}

server {
    listen 443 ssl;
    server_name emudoc.example.com;
    ssl_certificate     /etc/letsencrypt/live/emudoc.example.com/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/emudoc.example.com/privkey.pem;
    access_log /var/log/nginx/emudoc.log emudoc;

    # Every request is small, except an upload: MAX_UPLOAD_REQUEST_MB, 500 by default, on
    # its routes alone, the page's and the versioned API's. The proxy refuses a larger body
    # before the app has read it.
    client_max_body_size 1m;
    # HTTP/1.1 and no Connection header towards the app: the pool above needs both.
    proxy_http_version 1.1;
    proxy_set_header Connection "";
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    # Each request's id, in place of any the browser sent.
    proxy_set_header X-Request-ID $request_id;
    # The page's own files compressed, text/html being always among the types; the API's
    # answers, JSON and an answer's events, are not among them.
    gzip on;
    gzip_vary on;
    gzip_comp_level 5;
    gzip_types text/javascript text/css image/svg+xml;

    location / {
        proxy_pass http://emudoc;
    }

    location ~ ^/api/(v1/)?projects/[0-9]+/documents$ {
        client_max_body_size 500m;
        proxy_pass http://emudoc;
    }
}

server {
    listen 80;
    server_name emudoc.example.com;
    return 301 https://$host$request_uri;
}
```

`$proxy_add_x_forwarded_for` appends the client's address to any `X-Forwarded-For` the browser
sent. uvicorn takes the rightmost address it does not trust, so a header forged by the browser
changes nothing.
