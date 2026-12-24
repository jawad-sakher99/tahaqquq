# Connect your system to Tahaqquq

Your system can create payment requests, read their status, and be told when a payment changes.
An owner sets this up in the app, on the **Integrations** page.

A payment becomes `paid` only when the money is in the imported bank statement. Nothing in this API can mark it as paid.

## API keys

Create a key on the Integrations page. It looks like `tq_<prefix>_<secret>` and is shown once.
Keep it on your server, never in a web page or a mobile app. Send it with every call:

```
Authorization: Bearer tq_...
```

| Scope | Allows |
|---|---|
| `payment_requests:write` | Creating payment requests |
| `payment_requests:read` | Reading a payment request |

A key works only inside its own organisation, and for everybody who has it: it keeps working after its creator leaves, until an owner revokes it.
Each key can make 120 calls a minute.

## Create a payment request

The collection id is the last part of the address of the collection's page.

```bash
export TAHAQQUQ_URL=http://localhost:25173
export TAHAQQUQ_KEY=tq_...
export COLLECTION_ID=...

curl -X POST "$TAHAQQUQ_URL/api/v1/collections/$COLLECTION_ID/payment-requests" \
  -H "Authorization: Bearer $TAHAQQUQ_KEY" \
  -H "Idempotency-Key: order-1042" \
  -H "Content-Type: application/json" \
  -d '{"payer_name": "Example Payer", "amount_due": "15.000"}'
```

| Field | |
|---|---|
| `payer_name` | Required |
| `amount_due` | JOD, as a string with up to 3 decimals. Never a JSON number |
| `price_option_id` | One of the collection's prices |
| `phone`, `email` | Optional |

The answer has status 201:

```json
{
  "id": "0b0c7a54-6d0e-4c55-9a53-0d1f5f0f3a11",
  "collection_id": "5f1c2f0e-27a5-4c0c-8f3c-1c7a9f7f2b10",
  "reference": "TQ-7K3M9P",
  "status": "unpaid",
  "amount_due": "15.000",
  "paid": "0.000",
  "remaining": "15.000",
  "page_url": "http://localhost:25173/p/..."
}
```

Send the payer to `page_url`. The link is private: whoever has it can open the page.

**`Idempotency-Key` is required.** Use an id that belongs to the order in your system. If a call times out, repeat it with the
same key and the same body: you get the first answer, and no second request is created. The same key with a different body gives
422 `idempotency_key_reused`. In a repeated answer `page_url` is `null`, because Tahaqquq
does not store private links. If you never received the first answer, make a new link for this payer in the app. A failed call does not use up its key.
A key is remembered for 30 days. After that it counts as new and creates another request.

## Read a payment request

```bash
curl "$TAHAQQUQ_URL/api/v1/payment-requests/$REQUEST_ID" -H "Authorization: Bearer $TAHAQQUQ_KEY"
```

The answer has the same fields, without `page_url`. `status` is `unpaid`, `partial`, `paid`, `overpaid`, `refunded` or `cancelled`.

## Errors

```json
{ "error": { "code": "scope_missing", "message": "...", "details": null, "request_id": "..." } }
```

Use `code` in your program. `message` is for people and can change.

| Status | Code | What to do |
|---|---|---|
| 401 | `invalid_api_key` | Check the key. It may have been revoked |
| 403 | `scope_missing` | Create a key with the scope you need |
| 404 | `not_found` | The id is wrong or belongs to another organisation |
| 404 | `price_option_unknown` | The price option is not part of this collection |
| 400, 422 | `invalid_input` | See `details` |
| 422 | `idempotency_key_reused` | Use a new key for a new request |
| 429 | `rate_limited` | Wait for the number of seconds in `Retry-After` |

## Webhooks

Add your address on the Integrations page. It must start with `https://`, use port 443 or 8443, and be on the public internet.
The signing secret (`whsec_...`) is shown once. When a payment changes, Tahaqquq sends:

```
POST /your/path
Content-Type: application/json
Tahaqquq-Event-Id: 3b7c...
Tahaqquq-Timestamp: 1767225600
Tahaqquq-Signature: v1=<hex>

{"id":"3b7c...","type":"payment.updated","created_at":"2026-01-01T00:00:00+00:00","data":{
  "payment_request_id":"...","collection_id":"...","reference":"TQ-7K3M9P",
  "amount_due":"15.000","paid":"15.000","remaining":"0.000","status":"paid"}}
```

Names and contact details are never sent. The other event type is `test`, from the "Send a test" button. Ignore types you do not know.

**Check every message before you use it:**

1. Compute HMAC-SHA256 with the whole secret as the key, over the timestamp, a dot and the raw body: `timestamp.body`.
2. Compare it with the value after `v1=`, with a constant-time function.
3. Refuse a timestamp more than five minutes away from your clock.
4. Ignore an `id` you have already handled. The same event can arrive twice.

**Answer with a status from 200 to 299 within 10 seconds**, and do slow work afterwards. Redirects are not followed.
Anything else counts as a failure. Tahaqquq then tries again after 1 minute, 5 minutes, 30 minutes, 2 hours, 6 hours and
16 hours, and after that marks the update as not delivered. If your address stops answering, other updates to it can skip an attempt.
You can see every update of the last 90 days on the Integrations page and send it again.

Updates can arrive in a different order. Keep the one with the newest `created_at`, or read the payment request again.

## Try it on your computer

[`examples/webhook-receiver/receiver.py`](../examples/webhook-receiver/receiver.py) does all these checks with the Python
standard library only. A local Tahaqquq refuses local addresses unless you allow them in `.env`. Production refuses to start with this setting:

```
WEBHOOK_ALLOW_PRIVATE=true
```

Restart the API and the worker, add `http://127.0.0.1:28200/` on the Integrations page, and start the receiver with the secret:

```bash
TAHAQQUQ_WEBHOOK_SECRET=whsec_... python examples/webhook-receiver/receiver.py
```

Then press **Send a test**. If Tahaqquq runs in Docker, `127.0.0.1` is the container itself: start the receiver with
`RECEIVER_HOST=0.0.0.0` and use `http://host.docker.internal:28200/`.
