# Forma Demo Storefront

A standalone PostgreSQL-backed demo storefront (`storefront/`) that you can run on its own or connect behind MyAutoWAF as a second demo website in [Lesson 9A](../lessons/09-deployment.md#step-5--connect-another-demo-website).

## Run locally

```bash
cd storefront
test -e .env || (umask 077; printf 'STORE_PASSWORD=%s\n' "$(openssl rand -hex 24)" > .env)
docker compose up -d --build --wait
```

Open `http://127.0.0.1:18090` (or override `STORE_PORT` in `storefront/.env`). When placing Forma behind the Lesson 9A WAF proxy, remove its direct `ports:` mapping so traffic enters only through the WAF on `127.0.0.1:18080`.

## Shut down

```bash
docker compose down
```
