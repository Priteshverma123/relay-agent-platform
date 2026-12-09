# Webhooks

## Signing
Every webhook request carries an X-Acme-Signature header: an HMAC-SHA256 of the raw body with your endpoint secret. Verify it with a constant-time comparison and reject requests older than five minutes.

## Retries
Failed deliveries are retried with exponential backoff for up to 24 hours. Each delivery has a unique id so your endpoint can ignore duplicates.
