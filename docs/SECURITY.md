# Local-only security boundary

Use a trusted, single-user system and a clean browser profile without upstream cookies. Keep both services on IPv4 loopback. Do not expose either program through a reverse proxy, tunnel, public interface or shared port. Browser credentials can be cached across ports on the same host. The viewer uses local HTTP Basic authentication in Live mode, **not** TLS or per-user permissions. Other local processes may already reach Komari. Do not use a shared or untrusted host.

* Demo is unauthenticated, synthetic and separate. Keep a clean Demo copy; do not embed real data, addresses or labels. Never serve the source root with a generic static server.
* Live accepts a dedicated local password, not upstream administrative credentials. Do not reuse passwords or pass them in URLs or command lines. Prefer the prompt over environment variables. Stop the viewer, close the private browser profile and restart with a new password to revoke access.
* Viewer labels, aggregates and pseudonymous identifiers can be identifying. Protect configuration and screenshots. A hashed ID is a stable alias, not guaranteed anonymity. Do not include cookies, credentials, machine names, addresses or telemetry in reports.
* The adapter requests a fixed read projection. This is not a proxy or a mechanism to strengthen the backend's own access controls. Authentication failures should stop the test, not trigger wider permissions. Treat a real-data problem disguised by sample data as a release blocker.

## Confidential reporting

Do **not** open a public issue, discussion or pull request about a possible vulnerability. Do not post secrets, addresses, production logs, captures or real telemetry.

Use **Security → Report a vulnerability** on the official GitHub repository. If that option is absent, do not send sensitive details through a public fallback or an unrelated project with a similar name.

Provide the version or source hash, affected mode, expected and observed behavior, impact and minimal steps using synthetic data only. Never test on others’ deployments. Await a private reply before coordinating disclosure. No response-time commitment or support for production deployments is offered for this candidate.
