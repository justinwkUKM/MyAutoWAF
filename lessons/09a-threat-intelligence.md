# 9A optional extension. Add a threat-intelligence feed

This optional lesson extends 9A with a periodically refreshed list of high-confidence public IP indicators. You will configure the feed, observe matches in shadow mode, check client-IP attribution, then decide whether enforcement is appropriate. It uses the local Docker Compose stack and the PostgreSQL snapshot table. A provider API key is required for live feed retrieval. No cloud account is needed.

## Learning goals

- Configure a credential without committing it.
- Explain the difference between shadow and enforcement modes.
- Verify which source address the proxy uses and when forwarded headers are trusted.
- Understand the freshness, allowlist, size, and change safeguards.

## Step 1 · Configure the feed

Complete 9A first. From the repository root, open `deployment/.env` in a local editor and add the following values. Get a key from the feed provider. Keep it private and do not paste it into notes, screenshots, or commands.

```dotenv
IOC_API_KEY=your_feed_api_key
WAF_INTEL_ENABLED=true
WAF_INTEL_MODE=shadow
```

The feed URL defaults to the high-confidence bare-IP list. The feature remains disabled unless `WAF_INTEL_ENABLED=true`. Recreate the services to load the settings.

```bash
cd deployment
docker compose up -d --build --wait
```

## Step 2 · Observe shadow decisions

In shadow mode, a listed client IP is allowed through and the response includes `X-WAF-Shadow: would-block:ip-intelligence`. The worker fetches the feed on startup and refreshes every 30 minutes. It validates public, individual IP addresses, retains the last accepted snapshot after a failed refresh, and stops matching when a snapshot is older than 24 hours.

Inspect the WAF logs for feed refresh failures and matches.

```bash
docker compose logs --since=10m waf
```

Do not expect a match from a made-up or private address. The feed parser rejects private/special-use addresses and CIDR entries. For a deterministic local walkthrough, use a disposable test feed only with a separate development deployment. Never add synthetic indicators to the shared provider feed.

## Step 3 · Verify client-IP attribution

By default the WAF uses the direct TCP peer address. It ignores `X-Forwarded-For` unless `WAF_INTEL_TRUSTED_PROXY_CIDRS` contains the specific address ranges of your trusted reverse proxy. Configure this only when the proxy overwrites or safely appends the forwarding header. Do not trust broad public ranges or headers supplied directly by clients.

For this local Compose exercise, the direct peer is the Docker network address. Observe the request path and explain why the lesson cannot reliably infer an internet client address from an arbitrary forwarded header. For an actual trusted proxy, configure its narrow CIDR in `.env`, restart the WAF, and verify the complete forwarding chain before relying on IP-based decisions.

## Step 4 · Review safeguards and enforcement

The allowlist can exempt known addresses. The feed is bounded by entry and response-size limits. A large difference from the current snapshot is rejected to avoid silently replacing the list. The last accepted list is stored in PostgreSQL and restored after a WAF restart.

Keep `shadow` mode until you have verified attribution and reviewed matches for false positives. Enforcement is an explicit operator decision. If you choose to exercise it in this local lab, change `WAF_INTEL_MODE=enforce` in `.env`, recreate the WAF, and confirm a listed IP receives `403`. Switch back to `shadow` immediately after the exercise. Do not use this teaching deployment as a production edge WAF.

## Check your understanding

Write answers in `practice/lesson-09a-ip-intel/feed-review.md`.

1. Why is the direct socket peer safer than trusting an arbitrary `X-Forwarded-For` value?
2. What happens when a feed refresh fails, and when does the saved snapshot stop matching?
3. Which observations would you require before changing from shadow to enforcement?

Previous · [9A. Local deployment](09-deployment.md) | [Course overview](../README.md) | Next · [9B. Independent cloud deployment](09b-independent-cloud.md)
