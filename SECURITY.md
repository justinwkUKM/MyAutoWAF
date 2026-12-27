# Security Policy

## Defensive-only scope

**MyAutoWAF** is a defensive, educational security engineering laboratory for studying stateful web application firewall detection, historical rule replay, and safe policy deployment.

- The repository uses synthetic traffic and local/sandbox demo environments (`Forma` storefront) to teach defensive engineering controls.
- The local Lesson 9A reverse proxy is a teaching prototype for controlled lab scenarios and is **not** intended for unhardened production deployment.
- Contributions or usage aimed at offensive exploitation, bypassing third-party defenses, or targeting systems without authorization are strictly out of scope.

## Reporting a vulnerability

If you discover a security vulnerability in MyAutoWAF (for example, in the Lesson 9A teaching proxy, deployment scripts, storefront lab, or `solutions` reference code), please report it privately rather than opening a public issue:

1. **GitHub Security Advisories (preferred):** Open a private vulnerability report at <https://github.com/justinwkUKM/MyAutoWAF/security/advisories/new>.
2. **Email:** Send details directly to `waqasobeidy@gmail.com`.

Please include:

- The affected branch (`main` or `solutions`), file path, and commit SHA (if known).
- A clear description of the vulnerability and its potential impact.
- Minimal reproduction steps or a proof-of-concept using local/synthetic inputs only.

## Response expectations

We aim to acknowledge private reports within **5 business days**, assess severity and impact, and coordinate a fix before public disclosure. Please avoid testing against any third-party infrastructure or sharing exploit details publicly until a fix is available.
