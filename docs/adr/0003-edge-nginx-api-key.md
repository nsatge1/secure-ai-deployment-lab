# ADR 0003: Nginx at the edge, API key checked by the API through auth_request

- Status: accepted
- Date: 2026-12-01

## Context

Nginx is the only service reachable from the host. It must reject unauthenticated requests before they reach the API, and the API key must not appear in clear text in the Nginx configuration. The lab needs TLS on `localhost`.

## Decision

1. **API key**: Nginx uses `auth_request` to call an internal API endpoint, `/auth`, before forwarding `/ask`. The API compares the `X-API-Key` header with the key using `hmac.compare_digest` (constant time). `/ask` checks the key again (defense in depth). The key exists only in `.env` and in the API container's environment.
2. **TLS**: a self-signed certificate for `localhost`, created by `make certs` with `openssl`, stored in `nginx/certs/` (git-ignored). TLS 1.3 only. Clients use `--cacert`, never `-k`.
3. **Image**: `nginxinc/nginx-unprivileged` (runs as uid 101, listens on 8443), published on `127.0.0.1:443` only.

## Options considered

- **Nginx compares the key itself** (key injected with envsubst): rejected. The key would be in clear text in the generated configuration and in Nginx's environment, and the comparison is not constant time.
- **The API checks the key alone**: rejected. Unauthenticated requests would reach the API, against the "Nginx blocks at the edge" decision.
- **mkcert**: rejected. It installs a local certificate authority in the macOS trust store: it changes the trust of the whole system, and the CA private key becomes a sensitive secret on disk.

## Consequences

- Each `/ask` costs one extra internal request (`/auth`), negligible next to the LLM generation.
- The rate limit is applied before the key check, so it also slows down key guessing.
- Behind Docker Desktop, all requests from the Mac share one source IP: the per-IP rate limit acts as a global limit.
- Browsers show a warning for the self-signed certificate: accepted for a local lab.
- The key is still in an environment variable: moved to Compose secrets in step 8.
