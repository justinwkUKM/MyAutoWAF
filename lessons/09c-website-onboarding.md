# 9C. Website onboarding

Advanced · optional deployment lab · [MyAutoWAF learning project](../README.md)

**Goal** — Give the existing shop from [9B](09b-independent-cloud.md) a test domain, connect it through HTTPS and prove that visitors can reach it only through the protected entrance. Leave the shop’s code and revision unchanged.

## Before you start · The big picture

The corner shop has a new street sign pointing to the checkpoint. The sign helps people find the entrance. It cannot lock a side door. The guard still needs a staff pass, and the shop must still check it.

**DNS** gives a name an address. **HTTPS** lets a browser verify the name and encrypts the connection. **Identity and Access Management (IAM)** decides who can invoke each service. We’ll put Google’s **Identity-Aware Proxy (IAP)** on the load balancer so only approved learners can open the lab.

![The shop domain points to the HTTPS entrance, then the WAF and shop. Anonymous direct access to the shop is denied.](../assets/anim-09c-onboarding.svg)

```mermaid
flowchart LR
    D["DNS A record"] -. "resolves to" .-> L["External HTTPS load balancer"]
    B["Browser"] --> L --> I["IAP · learner sign-in"] --> W["MyAutoWAF"]
    W -->|"WAF identity"| S["Existing shop"]
    A["Anonymous direct request"] --> X["Denied by shop IAM"]
```

## What you need

- A working 9B deployment in alert mode. Continue in that Bash terminal. Keep the same project and region.
- An **unused subdomain you control**, such as `shop-lab` under your own domain. Keep all real customer records unchanged. If you lack a domain, draw the route and use the 9B proxy for the request exercises.
- Permission to manage DNS, load balancing, certificates and IAP. The load balancer, public IP and database can incur charges. Read Step 6 first.
- If your Google account is outside an organization, check the [custom OAuth client requirements for IAP](https://docs.cloud.google.com/iap/docs/enabling-cloud-run) before creating resources. The default Google-managed client is organization-only.

## Step 1 · Write the connection details down

The existing website is the shop you already released in 9B. Keep visitor and origin names separate. Sending the WAF back to the visitor hostname would create a forwarding loop.

| Setting | Value |
| --- | --- |
| Visitor address | Your new HTTPS subdomain |
| Load balancer destination | `myautowaf-edge`, the WAF |
| WAF destination | The shop’s canonical HTTPS `run.app` URL |
| Who may enter the lab? | Learners explicitly granted IAP access |
| Who may invoke the shop? | WAF service identity and authorized operators |
| Initial policy | Both layers in alert mode |

```bash
mkdir -p ../practice/lesson-09c
: "${PROJECT_ID:?Use the Lesson 9B shell}" "${REGION:?Check your region}"
: "${EDGE:?Check the WAF name}" "${SHOP:?Check the shop name}" "${SHOP_URL:?Check the origin}"
read -r -p 'Unused test hostname, without https:// or a path: ' DOMAIN
EDGE_URL=$(gcloud run services describe "$EDGE" --region="$REGION" \
  --project="$PROJECT_ID" --format='value(status.url)')
printf 'Browser: %s\nWAF: %s\nShop: %s\n' "$DOMAIN" "$EDGE_URL" "$SHOP_URL"
gcloud run services get-iam-policy "$SHOP" --region="$REGION" --project="$PROJECT_ID"
curl -sS -o /dev/null -w 'Anonymous origin: %{http_code}\n' "$SHOP_URL/products/42"
```

**Check** — The three addresses differ. The last request should return `403`. Keep IAM checks enabled and verify the shop has no public or overly broad inherited Invoker grant. The shop’s `run.app` address must remain available to the WAF. Only the WAF’s external ingress changes in Step 4.

<details>
<summary>Practice extension · connect a different existing Cloud Run demo</summary>

Use a trusted, IAM-protected test service in the same project. Confirm the owner approves the change. This proxy expects a canonical HTTPS `run.app` service URL, small buffered requests and relative links. It removes incoming authorization headers. Use a demo without application-level bearer login. The stock exercises require the two fixture routes from 9A.

```bash
read -r -p 'Name of the other Cloud Run demo service: ' OTHER_SHOP
OTHER_URL=$(gcloud run services describe "$OTHER_SHOP" --region="$REGION" \
  --project="$PROJECT_ID" --format='value(status.url)')
printf 'Proposed origin: %s\n' "$OTHER_URL"
```

Verify the new service is distinct from the WAF and the original shop. Confirm anonymous visits are denied. In this exercise use an isolated, empty lab database or reset the window and hold in Cloud SQL Studio before each switch. This teaching proxy supports one active site per database.

```bash
gcloud run services add-iam-policy-binding "$OTHER_SHOP" --region="$REGION" \
  --project="$PROJECT_ID" --member="serviceAccount:$RUNTIME" --role=roles/run.invoker
gcloud run services update "$EDGE" --region="$REGION" --project="$PROJECT_ID" \
  --update-env-vars="ORIGIN_URL=$OTHER_URL,WAF_MODE=alert"
edge_proxy
```

Open [the WAF proxy](http://localhost:18081) and confirm the other site’s content and the `X-WAF-Decision` header. Press Ctrl+C. Restore the original site before continuing, then remove the extra grant only if you added it.

```bash
gcloud run services update "$EDGE" --region="$REGION" --project="$PROJECT_ID" \
  --update-env-vars="ORIGIN_URL=$SHOP_URL,WAF_MODE=alert"
gcloud run services remove-iam-policy-binding "$OTHER_SHOP" --region="$REGION" \
  --project="$PROJECT_ID" --member="serviceAccount:$RUNTIME" --role=roles/run.invoker
```

</details>

## Step 2 · Build the HTTPS entrance

Use a [global external Application Load Balancer](https://docs.cloud.google.com/load-balancing/docs/https/setup-global-ext-https-serverless). A serverless network endpoint group (NEG) tells it which Cloud Run service to call. Choose the **WAF** as that service. Use the names below only in a sandbox where they are unused.

```bash
gcloud services enable compute.googleapis.com iap.googleapis.com --project="$PROJECT_ID"
compute_lab() { gcloud compute "$@" --project="$PROJECT_ID"; }
compute_lab addresses create waf-lab-ip --global --ip-version=IPV4
IP=$(compute_lab addresses describe waf-lab-ip --global --format='value(address)')
compute_lab network-endpoint-groups create waf-lab-neg --region="$REGION" \
  --network-endpoint-type=serverless --cloud-run-service="$EDGE"
compute_lab backend-services create waf-lab-backend --global \
  --load-balancing-scheme=EXTERNAL_MANAGED --protocol=HTTP
compute_lab backend-services add-backend waf-lab-backend --global \
  --network-endpoint-group=waf-lab-neg --network-endpoint-group-region="$REGION"
compute_lab url-maps create waf-lab-map --global --default-service=waf-lab-backend
```

Attach a Google-managed certificate for your exact hostname. Publish only HTTPS on port 443.

```bash
compute_lab ssl-certificates create waf-lab-cert --global --domains="$DOMAIN"
compute_lab target-https-proxies create waf-lab-proxy --global \
  --url-map=waf-lab-map --ssl-certificates=waf-lab-cert
compute_lab forwarding-rules create waf-lab-https --global \
  --load-balancing-scheme=EXTERNAL_MANAGED --address=waf-lab-ip \
  --target-https-proxy=waf-lab-proxy --ports=443
printf 'Create an A record for %s pointing to %s\n' "$DOMAIN" "$IP"
```

**Expected** — A reserved IPv4 address and an HTTPS forwarding rule. The certificate can still show `PROVISIONING` until DNS points to the load balancer.

## Step 3 · Connect DNS and verify HTTPS

1. In your DNS provider, confirm the test name is unused. Save any previous DNS state and time-to-live (TTL), the period resolvers may cache a record. If you discover real traffic, use another name.
2. Add one **A** record for the test hostname with the IPv4 address printed above. Use DNS-only mode. This lab has no IPv6 frontend, so avoid conflicting AAAA or CNAME records for that name.
3. Check DNS and the [managed certificate](https://docs.cloud.google.com/load-balancing/docs/ssl-certificates/google-managed-certs). DNS propagation and certificate provisioning can take time.

```bash
dig +short A "$DOMAIN"
dig +short AAAA "$DOMAIN"
compute_lab ssl-certificates describe waf-lab-cert --global \
  --format='yaml(managed.status,managed.domainStatus)'
```

Expect the reserved IPv4 address, no IPv6 result and eventually `ACTIVE` for the certificate and domain. If validation fails, check the exact hostname, public DNS answers and certificate attachment. Keep TLS verification enabled.

**Try it** — Does the DNS change alone stop someone who already knows the shop URL? Explain your answer using the result from Step 1.

## Step 4 · Restrict both entrances

1. In Google Cloud’s [IAP console](https://console.cloud.google.com/security/iap), select this project and the **load balancer backend** `waf-lab-backend`. Enable IAP for this backend only. Follow [Google’s IAP setup](https://docs.cloud.google.com/iap/docs/enabling-cloud-run) for consent and OAuth settings. Keep Cloud CDN off.
2. Grant your learner account **IAP-secured Web App User** on that backend. Confirm the IAP service agent has **Cloud Run Invoker** on the WAF. The following grant targets only the WAF.
3. Restrict the WAF’s [ingress](https://docs.cloud.google.com/run/docs/securing/ingress) to internal traffic and the load balancer. Keep the shop’s IAM restriction from 9B. The signed-in CLI proxy from outside your network will no longer be the route to the WAF.

```bash
PROJECT_NUMBER=$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')
gcloud run services add-iam-policy-binding "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:service-$PROJECT_NUMBER@gcp-sa-iap.iam.gserviceaccount.com" \
  --role=roles/run.invoker
gcloud run services update "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
  --ingress=internal-and-cloud-load-balancing --invoker-iam-check
```

**Check** — The WAF accepts the IAP identity. The shop accepts the WAF identity. Neither service needs an anonymous Invoker grant. Internal callers and administrators with separate permissions can still have direct access. Review those permissions before treating the route as exclusive.

## Step 5 · Prove the route

From your laptop, compare three anonymous requests. These commands do not follow sign-in redirects.

```bash
for url in "https://$DOMAIN" "$EDGE_URL" "$SHOP_URL"; do
  curl -sS -o /dev/null -w "%{http_code}  $url\n" "$url/products/42"
done
```

| Address | Expected outside the cloud network |
| --- | --- |
| Test domain | IAP sign-in redirect or access challenge |
| Direct WAF URL | Access denied, typically `404` or `403` |
| Direct shop URL | `403` from IAM |

Open the test domain in your browser using HTTPS. Sign in as the approved learner. Click **View product** and **Send test marker**. In the browser’s Network panel, inspect the two responses.

- The product should return `200` with `X-WAF-Decision: pass`.
- The marker should return `200` with `X-WAF-Decision: stateless` in alert mode.
- A `403` before the shop loads may come from IAP or IAM. Look for a WAF decision header before attributing it to a rule.

**Mini-project** — Save your route diagram and the four access results in `practice/lesson-09c/onboarding.md`. Use fictional hostnames. Record the shop revision with `shop_info latestReadyRevisionName` and compare it with `$BEFORE` from 9B. Explain which configuration changed while the application stayed the same.

## Step 6 · Rehearse rollback and clean up

For a bad rule, run `set_waf_mode alert` from 9B. For a candidate shadow rule, verify `X-WAF-Shadow` stays separate from `X-WAF-Decision` and clear it with `--update-env-vars="WAF_SHADOW_RULE="`. For a bad origin change, restore the known-good `ORIGIN_URL`. Keep DNS pointing to a protected entrance during either repair.

When retiring this lab, remove only the test DNS record or restore its previous protected destination. Wait for its old TTL to pass and verify the lab IP is no longer advertised before releasing it. Save evidence first. Remove the resources you created in dependency order.

```bash
printf 'Lab project: %s\n' "$PROJECT_ID"
compute_lab forwarding-rules delete waf-lab-https --global
compute_lab target-https-proxies delete waf-lab-proxy --global
compute_lab ssl-certificates delete waf-lab-cert --global
compute_lab url-maps delete waf-lab-map --global
compute_lab backend-services delete waf-lab-backend --global
compute_lab network-endpoint-groups delete waf-lab-neg --region="$REGION"
compute_lab addresses delete waf-lab-ip --global
```

Remove any lab-only OAuth client and IAP grants. If you are finished, complete [9B cleanup](09b-independent-cloud.md#step-6--continue-or-clean-up), including Cloud SQL.

<details>
<summary>Keep the private 9B services and return to the signed-in CLI proxy</summary>

Remove the lab’s IAP Invoker grant. Confirm the WAF has no public or broadly inherited Invoker grants before restoring the original ingress setting.

```bash
gcloud run services remove-iam-policy-binding "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
  --member="serviceAccount:service-$PROJECT_NUMBER@gcp-sa-iap.iam.gserviceaccount.com" \
  --role=roles/run.invoker
gcloud run services get-iam-policy "$EDGE" --project="$PROJECT_ID" --region="$REGION"
gcloud run services update "$EDGE" --project="$PROJECT_ID" --region="$REGION" \
  --ingress=all --invoker-iam-check
curl -sS -o /dev/null -w 'Anonymous WAF: %{http_code}\n' "$EDGE_URL/products/42"
```

Expect `403`. Use `edge_proxy` again to verify the product works for an authorized operator. Remember that Cloud SQL can still incur charges.

</details>

## Quick self-check

1. Why does the test domain point to the load balancer instead of the shop?
2. Why does the WAF still need the shop’s original URL?
3. How do you distinguish an IAP denial from a WAF rule match?

<details>
<summary>Answers and explanations</summary>

1. The load balancer terminates HTTPS and directs approved visitors to the WAF.
2. The WAF needs a separate destination for forwarded requests and a matching token audience.
3. IAP can reject the visitor before MyAutoWAF runs. The demo WAF identifies its own decisions using response headers and a block reason.

</details>

- [ ] I confirmed the test hostname and certificate, verified the protected route and checked both direct URLs.
- [ ] I recorded how to reverse the change and accounted for all billable resources.

<details>
<summary>Second-pass build spec · public websites</summary>

The lab limits access to learners. For a real public service, design the visitor authentication policy separately, consider [Cloud Armor](https://docs.cloud.google.com/armor/docs/integrating-cloud-armor) on the backend and keep origin access restricted. Test absolute redirects, cookies, application authentication, health checks and certificate renewal. Rehearse a cutover between two protected endpoints before changing a customer domain.

</details>

---

Previous · [9B. Independent cloud deployment](09b-independent-cloud.md)  |  [Course overview](../README.md)  |  Advanced local track · [10. Connect incidents across time](10-incident-links.md)
