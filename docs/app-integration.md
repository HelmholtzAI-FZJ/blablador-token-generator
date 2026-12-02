# Getting a key into your app

This guide is for developers of apps (desktop, mobile, command line, editor
plugins) that need a Blablador API key from the user. Instead of asking the
user to create a key on the dashboard and paste it, the app asks this service
for one, the user approves it with one click in the browser, and the app
collects it. The flow follows the OAuth 2.0 device authorization grant
(RFC 8628). The exact request and answer formats are in the
[API reference](api.md#key-hand-off-for-apps).

## The flow

```mermaid
sequenceDiagram
    participant App
    participant Service as Token service
    participant Browser as User's browser
    App->>Service: POST /api/v1/key-requests {name, ...}
    Service-->>App: request_id, user_code, approve_url, interval
    App->>Browser: open approve_url, show user_code
    Browser->>Service: sign in (if needed), Approve
    loop every interval seconds
        App->>Service: POST /api/v1/key-requests/poll {request_id}
        Service-->>App: pending | approved + token | denied | expired
    end
```

1. **Start** a request with a name that identifies your app and the device.
2. **Show** the `user_code` in your app and **open** `approve_url` in the
   user's default browser.
3. **Poll** with the `request_id` every `interval` seconds until the answer is
   no longer `pending`.
4. On `approved`, **store** the token in the platform's secret store. On
   `denied` or `expired`, stop and let the user try again.

No account, client registration, session cookie or CSRF token is needed: the
secret `request_id` is the only credential, so keep it in memory and never
log or display it.

## Step by step

### 1. Start

```bash
curl -s -X POST https://token.blablador.fz-juelich.de/api/v1/key-requests \
  -H 'Content-Type: application/json' \
  -d '{"name": "MyApp (laptop-anna)", "description": "Key for MyApp 2.1", "days": 365, "return_url": "blablador://key"}'
```

| Field | Required | Notes |
| --- | --- | --- |
| `name` | yes | Becomes the token's name. Include the device (host name, device model) so the user can tell keys apart; at most 255 characters after cleaning. |
| `description` | no | Shown on the approval page and stored with the token; at most 1000 characters. |
| `days` | no | Lifetime; clamped to the server's allowed range, server default if omitted. |
| `return_url` | no | Only `blablador:` URLs are kept; the approval page then shows **Back to the app**. Other values are silently dropped. |

Answer `201`:

```json
{"request_id": "Xq...", "user_code": "WDJB-MJHT", "approve_url": "https://token.blablador.fz-juelich.de/key-requests/WDJB-MJHT", "expires_in": 600, "interval": 2}
```

Use the `interval` and `expires_in` values from the answer rather than
hard-coding them.

### 2. Send the user to the browser

Open `approve_url` with the system browser (not an embedded web view: the
user's sign-in and session live in their browser). Show the `user_code` in
your app with a short text such as "Check that your browser shows
**WDJB-MJHT**, then press Approve." If opening the browser fails, show
`approve_url` as a link or text the user can copy.

The user signs in if needed, checks the code and the app name, and presses
**Approve** or **Deny**. If they already have active keys with exactly the same
name, the page offers to revoke them, so reusing the same name for the same
device replaces the old key cleanly.

### 3. Poll

```bash
curl -s -X POST https://token.blablador.fz-juelich.de/api/v1/key-requests/poll \
  -H 'Content-Type: application/json' -d '{"request_id": "Xq..."}'
```

| Answer | What to do |
| --- | --- |
| `200 {"status": "pending"}` | Wait `interval` seconds, poll again. |
| `200 {"status": "approved", "token": "...", "name": "...", "expires_at": "..."}` | Store the token; stop polling. This answer is given **once only**. |
| `200 {"status": "denied"}` | Stop; tell the user the request was denied. |
| `200 {"status": "expired"}` | Stop; offer to start again. Also the answer for an unknown or already collected request. |
| `429` | You polled too fast: wait `Retry-After` seconds (and increase your interval). |
| `5xx` or network error | Wait and retry while the request has not expired. |

Stop polling once `expires_in` has passed, or when the user cancels in your
app.

### 4. Store and use the key

Keep the token in the platform's secret store (macOS/iOS Keychain, Windows
Credential Manager, libsecret/Secret Service, Android Keystore), not in a plain
configuration file. Send it to the Blablador API as
`Authorization: Bearer <token>`. Keep `expires_at` so you can start a new
request before the key expires.

## Example: Python

```python
import time
import webbrowser

import httpx

BASE = "https://token.blablador.fz-juelich.de"


def get_key(name: str, description: str | None = None) -> str | None:
    with httpx.Client(base_url=BASE, timeout=10) as client:
        start = client.post("/api/v1/key-requests", json={"name": name, "description": description})
        start.raise_for_status()
        data = start.json()
        print(f"Approve in your browser; check that it shows {data['user_code']}")
        print(data["approve_url"])
        webbrowser.open(data["approve_url"])

        interval = data["interval"]
        deadline = time.monotonic() + data["expires_in"]
        while time.monotonic() < deadline:
            time.sleep(interval)
            try:
                answer = client.post("/api/v1/key-requests/poll", json={"request_id": data["request_id"]})
            except httpx.TransportError:
                continue
            if answer.status_code == 429:
                interval += 1
                time.sleep(int(answer.headers.get("Retry-After", interval)))
                continue
            if answer.status_code >= 500:
                continue
            answer.raise_for_status()
            status = answer.json()
            if status["status"] == "approved":
                return status["token"]
            if status["status"] in ("denied", "expired"):
                return None
        return None
```

## Example: Swift

```swift
struct Start: Decodable { let request_id, user_code, approve_url: String; let expires_in, interval: Int }
struct Poll: Decodable { let status: String; let token: String?; let expires_at: String? }

func getKey(name: String) async throws -> String? {
    let base = URL(string: "https://token.blablador.fz-juelich.de/api/v1/key-requests")!
    var req = URLRequest(url: base)
    req.httpMethod = "POST"
    req.setValue("application/json", forHTTPHeaderField: "Content-Type")
    req.httpBody = try JSONEncoder().encode(["name": name])
    let start = try JSONDecoder().decode(Start.self, from: try await URLSession.shared.data(for: req).0)
    // Show start.user_code in the UI, then:
    NSWorkspace.shared.open(URL(string: start.approve_url)!)  // UIApplication.shared.open on iOS

    var poll = URLRequest(url: base.appendingPathComponent("poll"))
    poll.httpMethod = "POST"
    poll.setValue("application/json", forHTTPHeaderField: "Content-Type")
    poll.httpBody = try JSONEncoder().encode(["request_id": start.request_id])
    var interval = start.interval
    let deadline = Date().addingTimeInterval(TimeInterval(start.expires_in))
    while Date() < deadline {
        try await Task.sleep(for: .seconds(interval))
        guard let (data, response) = try? await URLSession.shared.data(for: poll),
              let http = response as? HTTPURLResponse else { continue }
        if http.statusCode == 429 { interval += 1; continue }
        guard http.statusCode == 200 else { continue }
        let answer = try JSONDecoder().decode(Poll.self, from: data)
        switch answer.status {
        case "approved": return answer.token  // store in the Keychain
        case "denied", "expired": return nil
        default: continue
        }
    }
    return nil
}
```

## Example: Rust

Condensed from the Blablador desktop app and the `bla` command line, which
share the parsing in `shared/src/handoff.rs` and send it with their own HTTP
client. This version uses `ureq` 2 and `serde_json`:

```rust
use serde_json::{json, Value};
use std::time::{Duration, Instant};

const BASE: &str = "https://token.blablador.fz-juelich.de";

fn post(url: &str, body: Value) -> Result<(u16, Value), String> {
    let request = ureq::post(url).timeout(Duration::from_secs(15));
    let (status, text) = match request.send_json(body) {
        Ok(r) => (r.status(), r.into_string().unwrap_or_default()),
        Err(ureq::Error::Status(code, r)) => (code, r.into_string().unwrap_or_default()),
        Err(e) => return Err(e.to_string()),
    };
    Ok((status, serde_json::from_str(&text).unwrap_or(Value::Null)))
}

/// Returns the key, or None when the user denied, the request expired, or the service was unreachable.
fn get_key(name: &str) -> Option<String> {
    let (status, started) = post(&format!("{BASE}/api/v1/key-requests"),
                                 json!({"name": name, "days": 365})).ok()?;
    if !(200..300).contains(&status) {
        return None; // 404/405: an older service; fall back to the dashboard
    }
    let request_id = started["request_id"].as_str()?.to_string();
    let approve_url = started["approve_url"].as_str()?;
    eprintln!("Check that your browser shows {}, then press Approve:\n  {approve_url}",
              started["user_code"].as_str()?);
    let _ = open::that(approve_url); // the `open` crate; printing the link is enough over SSH

    let mut interval = started["interval"].as_u64().unwrap_or(2).clamp(1, 60);
    let deadline = Instant::now() + Duration::from_secs(started["expires_in"].as_u64().unwrap_or(600) + 30);
    while Instant::now() < deadline {
        std::thread::sleep(Duration::from_secs(interval));
        let Ok((status, answer)) = post(&format!("{BASE}/api/v1/key-requests/poll"),
                                        json!({"request_id": request_id})) else { continue };
        match (status, answer["status"].as_str()) {
            (429, _) => interval = (interval * 2).min(60), // polled too fast: keep the slower pace
            (200, Some("approved")) => return answer["token"].as_str().map(str::to_string),
            (200, Some("denied" | "expired")) => return None,
            _ => {} // pending, 5xx or a broken answer: try again at the next interval
        }
    }
    None
}
```

## Checklist

- Put the device in `name`, and keep it the same when the same device asks
  again, so the user can replace the old key.
- Show `user_code` in the app; never show or log `request_id` or the token.
- Open the system browser, not a web view.
- Poll no faster than `interval`; back off on `429`; stop at `expires_in`.
- Treat `approved` as one-shot: write the token to the secret store before
  doing anything else with it. A lost answer cannot be fetched again; start a
  new request.
- Handle `denied` and `expired` with a clear message and a way to retry.
- Use `return_url` only with a `blablador:` URL your app actually handles; the
  link carries no secret, it only brings the app to the front.

## Limits

- A request is valid for 10 minutes. A key approved but not collected in that
  time is revoked.
- Per client address: 10 starts per minute and 120 polls per minute (operators
  can change these, see `rate_limits` in the
  [configuration reference](configuration.md)); and one poll per `interval`
  per request.
- The key counts towards the user's token limit and follows the server's
  expiry rules, exactly like a key made on the dashboard.

## Trying it locally

Run the service in development mode (`./start.sh development`, see
[Development](development.md)), sign in in a browser, and point the examples
at `http://localhost:8080` (or your configured port). Starting a request with
`curl`, opening `approve_url`, and polling with `curl` walks through the whole
flow by hand.
