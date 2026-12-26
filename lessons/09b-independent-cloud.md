# 9B. Independent cloud deployment

Advanced · optional deployment lab · [MyAutoWAF learning project](../README.md)

**Goal** — Deploy the website first. Add MyAutoWAF as a separate Google Cloud Run service, switch the WAF from alert to enforce and prove that the website stayed on its original revision.

## Before you start · The big picture

The corner shop already has shelves, staff and a till. A security company opens a checkpoint across the street. Its guard has a staff pass accepted by the shop. Changing the guard’s instructions takes no work inside the shop.

Think of a **service** as a business with its own address and a **revision** as a particular release of that business’s software and settings. Each service has a **service account**, the identity it presents to Google Cloud. The WAF uses its own identity to ask the shop for a page.

![The learner reaches the WAF, which uses its own identity to call the independent shop. Only the WAF revision changes.](../assets/anim-09b-services.svg)

```mermaid
flowchart LR
    B["Browser"] -->|"Signed-in CLI proxy"| W["Cloud Run · myautowaf-edge"]
    W -->|"HTTPS + shop-specific ID token"| S["Cloud Run · myautowaf-shop"]
    W --> P[("Cloud SQL · PostgreSQL")]
    D["Anonymous direct visit"] -->|"Denied by shop IAM"| X["403"]
```

| What changes? | 9A · Local | 9B · Cloud |
| --- | --- | --- |
| Website address used by the WAF | `http://origin:8001` | The shop’s HTTPS `run.app` URL |
| Who can reach the shop? | Containers on the shop network | Identities with permission to invoke the shop |
| How do you update the WAF? | Recreate its Compose container | Release an independent WAF revision |
| Who remembers the stock checks? | Local PostgreSQL | Cloud SQL for PostgreSQL |

## Step 1 · Prepare your sandbox

Complete [9A](09-deployment.md) first. You need a billing-enabled sandbox, a browser and the Google Cloud CLI. **Cloud SQL, builds and storage can cost money even when the shop has no visitors.** Read the cleanup step before starting. No custom domain is needed yet.

From the repository root, create `practice/lesson-09b/`. Follow **only Steps 1–3** of [Google Cloud setup](../deployment/google-cloud.md). Sign in using your own account at runtime. Keep that Bash terminal open in `deployment/`. Your account needs permission to invoke both services during setup, grant access to the WAF identity and deploy using the two service accounts. Never put credentials in lesson files.

```bash
mkdir -p ../practice/lesson-09b
: "${PROJECT_ID:?Complete the setup first}" "${REGION:?Choose your region}" "${SQL_INSTANCE:?Choose your lab instance}"
export SHOP=myautowaf-shop EDGE=myautowaf-edge
export RUNTIME="myautowaf-run@$PROJECT_ID.iam.gserviceaccount.com"
export SHOP_ID="myautowaf-shop@$PROJECT_ID.iam.gserviceaccount.com"
export CONNECTION=$(gcloud sql instances describe "$SQL_INSTANCE" \
  --project="$PROJECT_ID" --format='value(connectionName)')
printf 'Selected database: %s\n' "$CONNECTION"
gcloud run services list --project="$PROJECT_ID" --region="$REGION"
```

Check that the database connection name matches your project, region and instance. Start with unused service names in a fresh project. Keep the optional sidecar experiment separate so two labs never share a stock window.

## Step 2 · Deploy the shop first

Build once. Both services can use the same Docker image because each starts a different Python application. They can be updated, scaled and removed separately. Check the upload list first. It should contain only the Docker build files, requirements, three Python files and the shop page.

```bash
gcloud meta list-files-for-upload
export IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/myautowaf/lab:$(date -u +%Y%m%d%H%M%S)"
gcloud builds submit . --project="$PROJECT_ID" --region="$REGION" \
  --tag="$IMAGE" --ignore-file=.gcloudignore
gcloud iam service-accounts create myautowaf-shop --project="$PROJECT_ID"
gcloud run deploy "$SHOP" --project="$PROJECT_ID" --region="$REGION" \
  --image="$IMAGE" --args=demo_site:app,--port,8001 --port=8001 \
  --service-account="$SHOP_ID" --min=0 --max=2 \
  --invoker-iam-check --no-allow-unauthenticated
```

The shop’s runtime identity needs no database grants. Save its URL and revision, then open it as an authorized operator.

```bash
shop_info() {
  gcloud run services describe "$SHOP" --project="$PROJECT_ID" --region="$REGION" \
    --format="value(status.$1)"
}
export SHOP_URL=$(shop_info url)
export BEFORE=$(shop_info latestReadyRevisionName)
printf 'Shop revision: %s\n' "$BEFORE"
gcloud run services proxy "$SHOP" --project="$PROJECT_ID" --region="$REGION" --port=18082
```

Open [the shop directly as the operator](http://localhost:18082). Expect the oak mug and **Direct connection · no WAF**. The shop already works. Press Ctrl+C in the terminal to end the temporary operator connection.

```bash
curl -sS -o /dev/null -w 'Anonymous shop request: %{http_code}\n' "$SHOP_URL/products/42"
```

Expect `403` for an anonymous request. If it succeeds, stop and review the shop’s [Invoker policy](https://docs.cloud.google.com/run/docs/securing/managing-access), including inherited project access and the IAM check. The URL is internet-reachable. IAM controls who can use it.

**Try it** — Explain why the same product was visible through the signed-in proxy and unavailable to anonymous curl.

## Step 3 · Give the WAF its staff pass

Grant the WAF identity permission on this **one shop**. The shop gets no reciprocal access to the WAF or database.

```bash
gcloud run services add-iam-policy-binding "$SHOP" \
  --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:$RUNTIME" --role=roles/run.invoker
gcloud run services get-iam-policy "$SHOP" --project="$PROJECT_ID" --region="$REGION"
```

Find the WAF service account under `roles/run.invoker`. Check that neither `allUsers` nor `allAuthenticatedUsers` has access. Keep direct operator access limited to the people who need it.

The [proxy](../deployment/waf_proxy.py) obtains a short-lived [Google ID token](https://docs.cloud.google.com/run/docs/authenticating/service-to-service) for the configured shop URL. The **audience** tells Google which service should accept that token. The proxy removes incoming identity headers before attaching its own service token. It never follows a redirect with that token.

## Step 4 · Deploy only the WAF

```bash
gcloud run deploy "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
  --image="$IMAGE" --args=waf_proxy:app,--port,8080 --port=8080 \
  --service-account="$RUNTIME" --execution-environment=gen2 \
  --set-cloudsql-instances="$CONNECTION" \
  --set-env-vars="ORIGIN_URL=$SHOP_URL,WAF_MODE=alert,WAF_LAYERS=both,PGHOST=/cloudsql/$CONNECTION,PGDATABASE=demo,PGUSER=lab" \
  --set-secrets=PGPASSWORD=myautowaf-db:1 \
  --min=0 --max=2 --concurrency=8 --invoker-iam-check --no-allow-unauthenticated
edge_proxy() {
  gcloud run services proxy "$EDGE" --project="$PROJECT_ID" --region="$REGION" --port=18081
}
edge_proxy
```

Open [the protected shop](http://localhost:18081). Expect **alert · both** and `200 · pass`. Click **Send test marker**. Expect `200 · stateless`. The same shop is now reached through the WAF. Run one burst. Expect `404 · review` when 15 stock responses fit inside ten seconds. Stop the proxy with Ctrl+C.

**Troubleshooting** — A Google access error before the page loads points to caller or service permissions. Check both Invoker grants, the canonical shop URL and the active account. A `502` can mean the WAF could not obtain its token or reach the shop. A `degraded` decision means PostgreSQL is unavailable and the lab is forwarding without enforcement. Resolve that before continuing.

## Step 5 · Release a WAF change without redeploying the shop

```bash
set_waf_mode() {
  gcloud run services update "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
    --update-env-vars="WAF_MODE=$1"
}
set_waf_mode enforce
edge_proxy
```

Reload the protected shop. Send the marker, run the burst and view the product. Expect `403 · stateless` immediately, `404 · review` on stock check 15, `403 · stateful` on check 16 and `200 · pass` for the product. If network latency spreads the burst across more than ten seconds, use a nearer region or record the smaller observed count. Press Ctrl+C.

```bash
AFTER=$(shop_info latestReadyRevisionName)
printf 'Before: %s\nAfter:  %s\n' "$BEFORE" "$AFTER"
test -n "$BEFORE" && test "$BEFORE" = "$AFTER" && echo "Shop revision unchanged"
set_waf_mode alert
```

**Mini-project** — Save `practice/lesson-09b/independent-release.md`. Draw both request paths. Record the anonymous status, the marker result in each mode and whether the shop revision changed. Keep account names, tokens and project IDs out of the report.

*(Optional shadow policy check)* You can test `WAF_SHADOW_RULE=missing_stock` on the WAF service (`gcloud run services update "$EDGE" --update-env-vars="WAF_SHADOW_RULE=missing_stock"`) and verify `X-WAF-Shadow` appears separately without changing `X-WAF-Decision`, origin responses, or the shop revision. Roll back with `--update-env-vars="WAF_SHADOW_RULE="`.

## Step 6 · Continue or clean up

For [9C](09c-website-onboarding.md), keep both services running in this sandbox and keep your Bash terminal open. Otherwise, verify the selected project and delete only this lab’s services and shop identity.

```bash
printf 'Lab project: %s\n' "$PROJECT_ID"
gcloud run services delete "$EDGE" --region="$REGION" --project="$PROJECT_ID"
gcloud run services delete "$SHOP" --region="$REGION" --project="$PROJECT_ID"
gcloud iam service-accounts delete "$SHOP_ID" --project="$PROJECT_ID"
```

Remove the dedicated SQL instance and any retained backups, lab secret, artifact repository, build staging files, runtime IAM grants and WAF service account in the console. Check billing for remaining resources. If you used an existing website, preserve it and remove only the lab’s Invoker grant.

## Quick self-check

1. Why can the shop and WAF use one image and still be independent?
2. Which identity is allowed to ask the shop for a page?
3. What happens to the shop when the WAF is deleted?

<details>
<summary>Answers and explanations</summary>

1. Each service has its own entry point, identity, configuration and revisions.
2. The WAF runtime identity has the shop’s Invoker role. Authorized operators may also have direct access.
3. The shop stays deployed. Its IAM restrictions stay in place, so visitors lose their route until another authorized entry point is configured.

</details>

- [ ] I saw the shop work before deploying MyAutoWAF.
- [ ] I verified anonymous access was denied and the shop revision stayed unchanged.
- [ ] I restored alert mode and chose whether to continue or clean up.

<details>
<summary>Second-pass build spec · separate releases</summary>

Give the two services separate image build pipelines and pin tested image digests. Add authenticated integration tests, bounded ID token reuse with expiry, database pooling and monitored latency budgets. Require an explicit per-site configuration before sharing a WAF across multiple websites. The teaching database currently models one shop.

</details>

---

Previous · [9A. Local deployment](09-deployment.md)  |  [Course overview](../README.md)  |  Next · [9C. Website onboarding](09c-website-onboarding.md)
