# Google Cloud setup for the deployment lessons

## Optional threat-intelligence IP feed

MyAutoWAF can periodically fetch the high-confidence bare-IP EDL from the Agentic IoC Feed. The feature is disabled by default. Begin in shadow mode and verify the client IP observed by the proxy before enabling enforcement.

For local Compose, add these settings to the ignored `deployment/.env` file:

```dotenv
IOC_API_KEY=your_feed_api_key
WAF_INTEL_ENABLED=true
WAF_INTEL_MODE=shadow
```

Create an API key at [ioc.waqasobeidy.com](https://ioc.waqasobeidy.com/). The proxy refreshes the HTTPS feed every 30 minutes. It validates every entry, skips configured allowlist addresses, rejects oversized or unexpectedly changed snapshots, and retains the last good snapshot on fetch errors. Stale snapshots stop matching after 24 hours. To enforce matches, explicitly set `WAF_INTEL_MODE=enforce` after reviewing shadow logs. The default decision uses the direct socket peer. Forwarded client-IP headers are ignored until a trusted proxy configuration is provided.

The worker calls the provider API with `X-API-Key`. Do not commit the key or put it in the image. The local demo listens only on localhost. The proxy uses the socket peer by default. Behind a trusted load balancer, set `WAF_INTEL_TRUSTED_PROXY_CIDRS` to the specific proxy CIDRs before relying on `X-Forwarded-For`. Never add broad internet ranges to this setting.

Advanced · optional · [Back to the local lab](../lessons/09-deployment.md)

**For Lessons [9B](../lessons/09b-independent-cloud.md) and [9C](../lessons/09c-website-onboarding.md)** — Complete Steps 1–3 once. Return to 9B at the checkpoint. These steps prepare your own project, database and runtime identity.

**Cost and scope** — Use a fresh, billing-enabled sandbox project you control. Building images, storing artifacts and running services can incur charges. Cloud SQL can keep billing even while the website is idle. Set a budget alert, review the [pricing calculator](https://cloud.google.com/products/calculator) and read the cleanup step first. Skip this exercise if you only want the free local lab. Never point this example at a production database.

## 1 · Sign in when you run the lab

Install the [Google Cloud CLI](https://docs.cloud.google.com/sdk/docs/install). From the repository’s `deployment/` directory, run the following in Bash. Keep this terminal open for the remaining steps.

```bash
bash
gcloud auth login
gcloud auth list --filter=status:ACTIVE
read -r -p 'Your sandbox project ID: ' PROJECT_ID
read -r -p 'Region close to you: ' REGION
read -r -p 'New Cloud SQL instance name: ' SQL_INSTANCE
export PROJECT_ID REGION SQL_INSTANCE
gcloud projects describe "$PROJECT_ID" --format='table(projectId,name,lifecycleState)'
```

Verify the active account and project before continuing. [Google’s sign-in flow](https://docs.cloud.google.com/sdk/docs/authenticate) keeps credentials in the CLI’s user configuration. Never paste a Google password, token or service-account key into this repository. The script requires explicit project and region values. The local Compose password stays on your computer.

You need permission to enable services, build and deploy images, manage the lab database, create and use a runtime service account, grant its two roles and invoke the service. On a managed project, have the project administrator prepare Steps 2–3 and grant your identity access to the lab.

## 2 · Prepare the project once

```bash
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com cloudbuild.googleapis.com \
  secretmanager.googleapis.com iam.googleapis.com --project="$PROJECT_ID"

gcloud artifacts repositories create myautowaf --repository-format=docker \
  --location="$REGION" --project="$PROJECT_ID"
gcloud iam service-accounts create myautowaf-run --project="$PROJECT_ID"
RUNTIME="myautowaf-run@$PROJECT_ID.iam.gserviceaccount.com"
gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME" --role=roles/cloudsql.client
```

The runtime identity connects to Cloud SQL. Your own identity deploys revisions. The [Cloud Build identity](https://docs.cloud.google.com/build/docs/build-push-docker-image) needs permission to write to the lab’s Artifact Registry repository and use its build logs and staging bucket. These identities serve different purposes.

## 3 · Create the logbook

1. In **Cloud SQL**, create a dedicated PostgreSQL 17 instance with the name and region you selected. Choose a small single-zone development configuration. For the [built-in Cloud SQL connection](https://docs.cloud.google.com/sql/docs/postgres/connect-run), choose public IP with **no authorized networks**. Leave the database inaccessible to direct internet clients. Keep the administrator password in a password manager.
2. Create a database named `demo`. Open Cloud SQL Studio as the database administrator, select `demo` and run [init.sql](init.sql) once. In the same database create a limited role with the SQL below.

```sql
CREATE ROLE waf_runtime NOLOGIN;
GRANT USAGE ON SCHEMA public TO waf_runtime;
GRANT SELECT, INSERT, DELETE ON observations TO waf_runtime;
GRANT SELECT, UPDATE (since, blocked_until) ON control TO waf_runtime;

-- Least-privilege grants for optional canary telemetry & cached templates
GRANT SELECT, INSERT, DELETE ON canary_hits TO waf_runtime;
GRANT SELECT, INSERT, UPDATE, DELETE ON canary_sessions TO waf_runtime;
GRANT USAGE, SELECT ON SEQUENCE canary_hits_id_seq TO waf_runtime;
GRANT SELECT ON canary_templates TO waf_runtime;

-- Optional offline/async canary worker role (never shared with the HTTP proxy)
CREATE ROLE canary_worker NOLOGIN;
GRANT USAGE ON SCHEMA public TO canary_worker;
GRANT SELECT ON canary_hits, canary_sessions TO canary_worker;
GRANT SELECT, INSERT, UPDATE, DELETE ON canary_templates TO canary_worker;
GRANT INSERT, SELECT ON canary_triage TO canary_worker;
GRANT USAGE, SELECT ON SEQUENCE canary_triage_id_seq TO canary_worker;
```

3. Under **Cloud SQL → Users**, add a built-in PostgreSQL user named `lab`. Assign only the `waf_runtime` role, leaving `cloudsqlsuperuser` unselected. Use a new generated password. See [Cloud SQL user management](https://docs.cloud.google.com/sql/docs/postgres/create-manage-users).
4. In **Secret Manager**, create `myautowaf-db` in this project. Set version `1` to that same `lab` password, with no trailing newline. The deployment pins this version. [Grant secret access](https://docs.cloud.google.com/run/docs/configuring/services/secrets) only on this secret to the runtime identity.

```bash
gcloud secrets add-iam-policy-binding myautowaf-db --project="$PROJECT_ID" \
  --member="serviceAccount:$RUNTIME" --role=roles/secretmanager.secretAccessor
```

**Check** — Run `SELECT stopped, blocked_until FROM control;` in Studio. Expect one row with `false` and `NULL`. The cloud database is independent of your local Compose volume.

**Local `canary-worker` egress note** — In local Docker Compose ([compose.yaml](compose.yaml)), the optional `canary-worker` service stays on the internal-only `history` network by default (zero outbound egress, deterministic fallback). To opt in to host/external `CANARY_LLM_URL` connectivity (such as local Ollama or an OpenAI-compatible API), layer [compose.llm-egress.yaml](compose.llm-egress.yaml):

```bash
docker compose -f compose.yaml -f compose.llm-egress.yaml --profile ai-canaries up -d
```

**Checkpoint for the independent deployment** — [Continue to Lesson 9B](../lessons/09b-independent-cloud.md#step-2--deploy-the-shop-first). Stop here if you are following the main course.

---

## Optional comparison · Deploy both containers in one service

For a separate experiment, [Cloud Run sidecars](https://docs.cloud.google.com/run/docs/deploying#sidecars) let the WAF and shop share a service and scale together. The shop listens on localhost port 8001. This variant shares a service identity and revision. Use a separate sandbox or finish the independent lab first so the two experiments never share a single control row.

### 4 · Build and deploy in alert mode

```bash
gcloud meta list-files-for-upload
bash deploy-cloud.sh alert
```

The [upload allowlist](.gcloudignore) includes the Dockerfile, Docker ignore file, requirements, three Python files and the shop page. Stop if you see any credentials. The [deployment script](deploy-cloud.sh) checks the account and instance location, shows the destination and asks you to type `deploy`. It submits a Docker build, pushes the image and deploys both containers with an origin startup probe. The WAF receives its database password through Secret Manager.

The service requires [Cloud Run Invoker access](https://docs.cloud.google.com/run/docs/securing/managing-access). Verify that neither `allUsers` nor `allAuthenticatedUsers` has access, including inherited project grants. The HTTPS endpoint is reachable over the internet, and IAM checks the caller before requests enter the lab.

```bash
gcloud run services get-iam-policy myautowaf-lab --region="$REGION" --project="$PROJECT_ID"
gcloud run services proxy myautowaf-lab --port=18081 --region="$REGION" --project="$PROJECT_ID"
```

Open [the cloud shop through the local proxy](http://localhost:18081) on the machine running the CLI. The [CLI proxy](https://docs.cloud.google.com/run/docs/authenticating/developers) authenticates your browser requests. Leave the terminal running. Local Compose uses `18080`, so you can compare the two shops side by side.

**Check** — Expect `alert · both` and a product `200 · pass`. Click **Send test marker** and expect `200 · stateless`. Run the burst. Look for `404 · review`. If the page reports `degraded`, check the database role, connection, secret version and runtime IAM grants before proceeding. If the 16 requests take longer than ten seconds, fewer than 15 results may fit in the window. Use a nearby region. Keep test data fictional because platform request logs may include URLs.

### 5 · Change one setting and verify rollback

Press Ctrl+C to stop the CLI proxy. Change only the WAF’s mode and start the proxy again.

```bash
gcloud run services update myautowaf-lab --project="$PROJECT_ID" --region="$REGION" \
  --container=waf --update-env-vars=WAF_MODE=enforce
gcloud run services proxy myautowaf-lab --port=18081 --region="$REGION" --project="$PROJECT_ID"
```

Reload the page, click the marker, run the burst and view the product. Expect `403 · stateless`, then `404 · review` followed by `403 · stateful`, and finally `200 · pass`. The shop and WAF scale together. All instances consult the same PostgreSQL row.

**Practice** — Use Cloud SQL Studio as the administrator to stop both layers. The WAF’s restricted database user cannot change `stopped`.

```sql
UPDATE control SET stopped = true, since = clock_timestamp(), blocked_until = NULL;
```

The next marker should return `200 · stopped`. Stop the CLI proxy. Repeat the service update with `WAF_MODE=alert`. Once that revision is serving, run the SQL again with `stopped = false` to resume from an empty window. Record the results without saving any credentials.

### 6 · Clean up the sidecar experiment

Stop the local CLI proxy with Ctrl+C. Confirm the project ID and remove only resources you created for the exercise. The commands below prompt before deletion where supported.

```bash
printf 'Lab project: %s\n' "$PROJECT_ID"
gcloud run services delete myautowaf-lab --project="$PROJECT_ID" --region="$REGION"
```

In the console, delete the dedicated lab SQL instance after saving any results you need. Check for retained backups. Remove the lab secret, Artifact Registry repository, runtime IAM binding and service account. Inspect Cloud Build staging storage and logs for remaining data. Verify the billing dashboard. Deleting the Cloud Run service alone leaves Cloud SQL running. On a shared machine, revoke your own CLI login when finished.

## What changes for a public website?

For a public release, use an external HTTPS Application Load Balancer with a managed certificate, a serverless network endpoint group and [Cloud Armor](https://docs.cloud.google.com/armor/docs/integrating-cloud-armor). Set [Cloud Run ingress](https://docs.cloud.google.com/run/docs/securing/ingress) to `internal-and-cloud-load-balancing` and review the default URL and authentication policy so external clients cannot bypass the edge. This changes how the private CLI exercise works. Keep the learning proxy in alert mode while validating real rules, capacity, availability, access controls and rollback. The sidecar shares the service identity, so use it only for an origin you trust.

[Return to the deployment lessons](../README.md#see-myautowaf-in-action)
