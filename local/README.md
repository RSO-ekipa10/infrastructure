# Local development

Chance on one machine: what the services depend on runs in containers ([`compose.yaml`](compose.yaml)), and the service
you work on runs natively against it, alone or with the others. Nothing here touches Azure, GitHub or the cluster.

## What you need

- Node.js 24 with npm, and Docker Engine with the compose plugin. The playbook in [`../ansible`](../ansible/README.md)
  installs them.
- The repositories side by side in one folder, since Keycloak is built from `../../identity` and the payment provider
  from `../../payment-provider`. When they are somewhere else, `REPOS_DIR` names the folder.
- About 1 GB of memory for the containers, most of it Keycloak's.

## Start and stop

```bash
cd infrastructure/local
docker compose up -d --wait --build            # everything; the first start takes a few minutes, later ones about one
docker compose up -d --wait postgres nats      # only what the service needs
docker compose ps
docker compose down                            # stop; the data stays
docker compose down -v                         # stop and delete the data
```

| Service | Address | What it is |
|---|---|---|
| `postgres` | `localhost:5432` | PostgreSQL 18, the version of the cluster. One database and one login role per service: `tenants`, `payments`, `audit`, `markets`, `trading`, `market_data` and `keycloak`; name, role and password are the same word. A role cannot open another one's database and has a limit on its connections, as in the cluster. Superuser: `postgres` |
| `nats` | `nats://localhost:4222`, monitoring `http://localhost:8222` | NATS with JetStream, version and settings of `broker`, its limit on the disk included |
| `keycloak` | `http://localhost:8081`, health and metrics `http://localhost:9001` | The image of `identity` with the realm `chance`; admin console under `/admin` |
| `mailpit` | `http://localhost:8025` | Every mail that Keycloak sends ends here |
| `payment-provider` | `http://localhost:8082` | The mock provider with its payment pages |

The ports are open on `127.0.0.1` only. The logins are in `compose.yaml`; they are local values and open nothing else.
The compose files of the single services use the same ports, so stop one stack before you start another.

## Run a service

In the folder of the service, the way it always starts, with its settings from [`env.sh`](env.sh):

```bash
cd tenants
npm ci && npm run build
(. ../infrastructure/local/env.sh tenants && npm start)
```

The parentheses keep the settings out of your shell, where the next service would find them. `env.sh` is for bash and zsh.
It connects the services to each other, so with only one of them running its calls to the others fail as in an outage. To
let the service work alone, take the address out again and it uses its stand-in, if it has one (see its README):

```bash
(. ../infrastructure/local/env.sh markets && unset TRADING_URL && npm start)      # funding answered by a fake
```

| Service | API | Metrics | Also | Needs |
|---|---|---|---|---|
| tenants | 8101 | 9101 | | PostgreSQL, NATS, Keycloak; markets for share links |
| payments | 8102 | 9102 | | PostgreSQL, NATS, Keycloak, the provider; trading for withdrawals |
| audit | 8103 | 9103 | | PostgreSQL, NATS |
| markets | 8104 | 9104 | | PostgreSQL, NATS, Keycloak; trading to open a market |
| trading | 8105 | 9105 | internal API 8115, gRPC 8125 | PostgreSQL, NATS |
| market-data | 8106 | 9106 | | PostgreSQL, NATS |
| market-maker | 8107 | 9107 | | NATS, Keycloak, trading |

Every service checks tokens, here too, so any call with a token needs Keycloak. The services listen on all interfaces of
the machine, unlike the containers: on a network you do not trust, close these ports in the firewall.

### Several services

[`e2e/run.sh`](e2e/README.md) starts all seven with this stack, checks them and removes everything again. By hand, each
runs in a terminal of its own; the order does not matter, except that `tenants` has to run for a new organization to
reach the others. They create its schema when they read `TenantCreated` from NATS and answer `503 tenant_not_ready` until
then.

The web app (`npm run dev` in `../../web`) sends `/v1` and `/checkout` to one address, `GATEWAY_URL`. The gateway of the
cluster has no counterpart here, so the pages of one service at a time work:
`GATEWAY_URL=http://localhost:8101 npm run dev` for tenants.

## In the editor

Any editor that knows TypeScript will do. For Visual Studio Code, with the folder of all the repositories open:

- **ESLint** (`dbaeumer.vscode-eslint`) underlines what `npm run lint` would refuse, an import against the direction of
  the layers too. Each repository has rules of its own, so the settings need
  `"eslint.workingDirectories": [{ "mode": "auto" }]`.
- **TypeScript:** *TypeScript: Select TypeScript Version*, then *Use Workspace Version*, or the editor may complain about
  other things than `npm run typecheck`.
- **Breakpoints:** start the service in a *JavaScript Debug Terminal*, with the same commands as above. The build writes
  source maps, so a breakpoint in `src/` holds. A single test stops at one too: `npx vitest run tests/<file>`.

## Signing in

- **A new account:** *Register* on the login page. The mail with the link is in Mailpit, and the link asks for the
  password.
- **The platform admin:** `platform-admin`, with the password in `compose.yaml`. The first login asks for a new one.
- **A forgotten password:** the reset mail goes to Mailpit too.
- **Google:** the link is on the login page, but Google refuses the stand-in client of `compose.yaml`. A real client is
  set up as the README of `identity` says ("Google login"); its two values go into a compose file outside the
  repository, given as a second `-f`. The realm takes them at its first import only, so start from `down -v`.

## Start over

`docker compose down -v` deletes the databases, the streams and the realm. A changed realm file of `identity` arrives
only that way: Keycloak imports it into an empty database and never again.

One database alone is dropped and made again like this, with its service stopped:

```bash
docker compose exec postgres psql -U postgres -c 'DROP DATABASE audit WITH (FORCE)'
docker compose exec postgres psql -U postgres -f /docker-entrypoint-initdb.d/10-create-databases.sql
```

The service then has empty tables, but its consumers on NATS go on where they were: the old events do not come again.
When it needs them (audit and market-data build everything from events), start over with everything.
