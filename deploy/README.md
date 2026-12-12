# Deploying the public demo (single server, shared Caddy)

Layout on the server:

    /opt/portfolio/research/
      repo/          git clone of this repository
      compose.yml    copy of deploy/compose.yml
      .env           secrets and limits, from deploy/.env.example (chmod 600)

Caddy block: `deploy/research.caddy` -> `/opt/portfolio/edge/sites/research.caddy`,
then reload Caddy.

Update after a push:

    cd /opt/portfolio/research/repo && git pull --ff-only
    cd .. && docker compose up -d --build

Protection layers: per-IP limit per minute and per day, global daily cap on runs
and tokens, bounded concurrency, request size limit (Caddy 4 KB and field
lengths), result cache, and `/samples` (ready reports, no LLM or search call)
for when a limit is reached.
