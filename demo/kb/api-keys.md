# API keys

## Creating an API key
Workspace admins create API keys under Settings → Developers → API keys. Each key belongs to one workspace and can be limited to read-only scopes. The full key is shown once; store it in your secret manager.

## Rotating an API key without downtime
To rotate an API key without downtime, create a second key first, deploy it to your integration, confirm traffic is using the new key in the key's "last used" column, and only then revoke the old key. Both keys stay valid at the same time during the rotation window, so requests never fail. Keys never expire automatically.

## Revoking a compromised key
Revoking a key takes effect within 60 seconds in every region. Requests with a revoked key receive HTTP 401 with the error code key_revoked.
