# End-to-end run

One command starts the stack of [`../compose.yaml`](../compose.yaml) and all seven services on this machine, does what
people do with Chance through the real Keycloak and the real APIs, prints every check as PASS or FAIL, and removes
everything again:

```bash
cd infrastructure/local/e2e
./run.sh all        # exit code 0 only when every check has passed
```

It takes about two minutes when the images and the services are built, most of it Keycloak's first start.

## What it checks

Ana runs an organization, Bor trades in it, and Eva runs another one. They sign up and sign in on Keycloak's own pages,
with the authorization code flow and PKCE of the web app's client, and read their mails in Mailpit. The web app and the
gateway are not part of it: the calls go to the ports of the services.

| Step | What happens |
|---|---|
| `platform-admin` | The first login with the temporary password asks for a new one and nothing else; the token opens the list of organizations and no organization's data |
| `sign-up` | A form without a password, one mail, the password behind its link, a verified address in the token; a wrong password is refused |
| `google` | The login page offers Google and sends the browser there with this Keycloak's client; what a first login with Google would run |
| `password-reset` | A mail for a forgotten password, a new one behind its link, the old one refused, other browsers signed out |
| `organizations` | Ana creates one and is its admin; Keycloak gets it with its groups; Bor joins with an invite code that nobody can use twice; what a trader and somebody from outside may not do |
| `deposits` | A payment on the provider's page, its webhook, the credits in trading; a declined payment; a request repeated with its key |
| `trading` | A market from the draft to the first offers of the market maker; Bor buys and sells; market-data shows both trades over GraphQL |
| `sharing` | Links for everyone, for members and for single addresses: who sees the market, who gets in, and a link taken back |
| `withdrawals` | One paid out, debited over gRPC; one that the provider refuses, which ends in a refund |
| `settlement` | The market closes and pays; what Ana and Bor have then is what was paid in less what was paid out, to the millionth |
| `suspension` | A suspended organization makes no markets, orders or invites, but its members get their credits out; then it works again |
| `books` | The audit log has every kind of event and its chain holds; trading's balances equal a replay of its ledger; no consumer has set an event aside; every service counts its requests and has logged no error |

## In parts

```bash
./run.sh up                    # the containers
./run.sh start                 # the services
./run.sh flows                 # all steps, as often as you like: each time with new people
./run.sh flows sharing         # one step, with the steps it needs before it
./run.sh down
```

- **The services** are taken from their folders beside `infrastructure` (or in `REPOS_DIR`), whatever branch is checked
  out there. `run.sh build` runs `npm ci` and `npm run build` where the code is newer than `dist/`. After a change stop
  and start the run.
- **It has a compose project of its own,** `chance-e2e`, so the data of the development stack is safe. The ports are the
  same, though: the run stops before it starts anything when one of them is in use.
- **Logs** are in `logs/`, one per service, and `compose.log` with those of the containers. They stay until the next run.
- **It talks to this machine only.** A redirect that leads elsewhere, as the one to Google does, is read and not followed;
  a request to another address ends the step.
- **Many runs on one stack** meet the limit of tenants, 20 new organizations an hour; two go with each. `run.sh down`
  resets it.

It needs Linux, Docker with the compose plugin, Node.js 24, curl and Python 3.10 or newer, without packages.
