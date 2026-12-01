# Step 7: Nginx with TLS, API key, rate limit and body size

## How do Nginx and the API work together?

Nginx is the front door: it is the only service reachable from the computer, on `127.0.0.1:443`. The API is behind it, on the internal `app` network.

```
curl --HTTPS + X-API-Key--> Nginx --GET /auth--> API   (204 = valid key, 401 = refused)
                            Nginx --POST /ask--> API   (only after a 204)
```

For each request to `/ask`, Nginx checks, in this order:

1. TLS 1.3 (HTTPS only).
2. The rate limit: too many requests give a 429.
3. The body size: a body over 4 KB gives a 413.
4. The API key, with `auth_request`: Nginx sends a small request to the API's `/auth` endpoint with the same headers but without the body. Only if the API answers 204, Nginx forwards the real request to `/ask`.

## Why check the API key with auth_request, and a second time on /ask?

Nginx does not know the key: it asks the API to check it. This way, the key never appears in clear text in the Nginx configuration, and a request without a valid key is blocked at the front door, before reaching `/ask`.

The API checks the key a second time on `/ask` (defense in depth): if someone bypasses Nginx and calls the API directly from the `app` network, they are still blocked.

## Why use compare_digest instead of ==?

We use `compare_digest` to avoid a timing attack. With `==`, the comparison stops at the first wrong character, so a wrong key whose first characters are right takes a little more time to be refused. By measuring the response time of many attempts, an attacker could guess the API key character by character. `compare_digest` takes the same time wherever the first wrong character is.

## Why is the rate limit applied before the API key check?

We apply the rate limit before the API key check to slow down brute force. If someone could test the key as many times as they want, they could try many different keys. Here, after a few attempts, Nginx answers 429 without even calling the API.

## Why use 127.0.0.1:443 and not just 443?

We use `127.0.0.1:443:8443` because the port is then only open on my machine. With `443:8443`, Docker would open the port on all the Mac's network interfaces, so anyone on the same network (for example the same Wi-Fi) could reach the service.

## Why use --cacert instead of -k?

`-k` tells curl to accept any certificate. The connection is still encrypted, but we no longer know who we are talking to: an attacker in the middle (man-in-the-middle) could present their own certificate, and curl would send them the API key.

`--cacert nginx/certs/cert.pem` tells curl to trust only our certificate, and to check that it matches the name `localhost`. Any other certificate is refused. Using `-k` is also a bad habit: it gets copied into scripts and CI, and then into production.

## Verification

All `curl` commands use this option set (`$=C` splits it into arguments in zsh):

```
C="--cacert nginx/certs/cert.pem -s -o /dev/null -w %{http_code}\n"
```

| Test | Command | Expected | Result |
|---|---|---|---|
| Valid key | `make ask Q="How many days of annual leave do employees get?"` | 200 | 200, "25 days", source `leave-policy.md` |
| No key | `curl $=C -X POST -H 'Content-Type: application/json' -d '{"question":"test"}' https://localhost/ask` | 401 | 401 |
| Wrong key | `curl $=C -X POST -H 'X-API-Key: wrong' -d '{"question":"test"}' https://localhost/ask` | 401 | 401 |
| Wrong method | `curl $=C https://localhost/ask` (GET) | 403 | 403 |
| Internal endpoint | `curl $=C https://localhost/_auth` | 404 | 404 |
| API endpoint not exposed | `curl $=C https://localhost/health` | 404 | 404 |
| Body too large (5,016 bytes) | `python3 -c '...' \| curl $=C -X POST --data-binary @- https://localhost/ask` | 413 | 413 |
| Rate limit | 10 quick requests with a wrong key | 6 × 401, then 429 | 6 × 401, then 4 × 429 |
| TLS 1.2 refused | `curl $=C --tls-max 1.2 https://localhost/healthz` | 000 | 000 |

Security headers, on `/healthz`:

```
HTTP/1.1 200 OK
Server: nginx
X-Content-Type-Options: nosniff
Cache-Control: no-store
Content-Security-Policy: default-src 'none'; frame-ancestors 'none'
Referrer-Policy: no-referrer
```

`Server: nginx` shows no version number: this is `server_tokens off`.

### What the logs prove

**1. Nginx and the API share the same request ID.** The successful question, in Nginx and then in the API:

```
nginx | {"request_id":"822b90a489546e0f2d5a9a4394a97126","method":"POST","path":"/ask","status":200,"duration_s":73.777}
api   | {"message": "request", "request_id": "822b90a489546e0f2d5a9a4394a97126", "method": "GET", "path": "/auth", "status": 204}
```

The same ID lets us follow one request across both services. The question took 74 seconds: almost all of it is the LLM generation.

**2. The rate limit protects the API.** During the loop, the API logged 6 `auth_failed` lines (one per 401), and none for the 4 requests refused with 429: Nginx refused them without calling the API.

```
nginx | [error] limiting requests, excess: 5.987 by zone "ask", client: 172.21.0.1
api   | {"level": "WARNING", "message": "auth_failed"}
```

**3. The API key never appears in the logs**, neither in Nginx nor in the API: only the method, the path and the status.

**4. All requests come from `172.21.0.1`**, the Docker network gateway, not from the Mac's real address. So the per-IP rate limit is in practice a global limit.

### Issue found and fixed

Each request was logged twice by Nginx: once in the image's default text format and once in our JSON format. The image's `nginx.conf` already has an `access_log` in the `http` block, and Nginx keeps every `access_log` set at the same level. Fix: `access_log` moved into the `server` block, where it replaces the inherited one.
