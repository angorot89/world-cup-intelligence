# Deployment boundary

The application is deliberately provider-neutral:

- deploy `apps/web` to a Node-compatible frontend platform or container runtime;
- deploy the API and worker from the same immutable backend image with different commands;
- run Alembic as a release job before new API replicas receive traffic;
- use managed PostgreSQL, Redis, and S3-compatible object storage in production;
- route browser `/backend/*` requests to FastAPI through the same public origin;
- inject secrets at runtime rather than baking them into images.

The local Compose file is a development topology, not a production availability design.
Production manifests must add TLS termination, managed backups, autoscaling, secret
management, network policies, and the chosen OpenTelemetry/Sentry exporters.
