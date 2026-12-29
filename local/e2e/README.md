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
| `password-reset` | A mail for a forgotten password, a new one behind its link, the old one refused; browsers from before are signed out by the link, one that came in after it by the new password |
| `linking` to `admin-address` | Six steps with [somebody else's account](#somebody-elses-account) as the prize |
| `organizations` | Ana creates one and is its admin; Keycloak gets it with its groups; Bor joins with an invite code that nobody can use twice; what a trader and somebody from outside may not do |
| `deposits` | A payment on the provider's page, its webhook, the credits in trading; a declined payment; a request repeated with its key |
| `trading` | A market from the draft to the first offers of the market maker; Bor buys and sells; market-data shows both trades over GraphQL |
| `sharing` | Links for everyone, for members and for single addresses: who sees the market, who gets in, and a link taken back |
| `withdrawals` | One paid out, debited over gRPC; one that the provider refuses, which ends in a refund |
| `settlement` | The market closes and pays; what Ana and Bor have then is what was paid in less what was paid out, to the millionth |
| `suspension` | A suspended organization makes no markets, orders or invites, but its members get their credits out; then it works again |
| `books` | The audit log has every kind of event and its chain holds; trading's balances equal a replay of its ledger; no consumer has set an event aside; every service counts its requests and has logged no error |

### Somebody else's account

The README of `identity` lists the ways into an account of another person ("Account takeover protections", T1 to T11).
These steps try them from outside, each side in a browser of its own. Google cannot be driven from here, so a second
realm of the same Keycloak takes its place: the run makes it, sets it up as the realm's Google is set up, and creates the
accounts at it.

| Step | Who tries what | |
|---|---|---|
| `linking` | Nobody: the owner of an account adds the provider to it, which has to work, and takes the account's password | |
| `squatted-address` | A stranger signs up with the owner's address and a password added to the form; the owner follows the mail, or comes in through the provider later | T1 to T3 |
| `squatted-name` | A stranger takes the name the provider knows the owner by, or an address as a user name | T9 |
| `changed-address` | Somebody signed in turns the own address into the owner's: in the profile form, the account's API and the form for a new address | T4, T5 |
| `unproven-address` | An account at a provider that does not vouch for its address, before and after the owner has an account here: no account, no mail, and no word on whether there is one | T8, T11 |
| `admin-address` | A provider account with the platform admin's address | T7 |

T6 is no way in: it needs a session of the account. T10, a session that outlives a reset, is in `password-reset`. The
one-time code on linking is tested in `identity`.

## The storm

The steps above go one after the other and nothing fails. In the cluster many people come at once, a click is sent twice, and
a Pod can go at any moment. `run.sh storm` does that to the running stack, for 40 seconds or as long as it is told to:

- payments, markets and trading run twice, as two Pods would, and every request goes to one of the copies.
- Six people deposit, withdraw, buy and sell without a pause, in three markets at a time that open, close and pay. Two groups
  of four want the three places of an invite, and one member's role goes up and down. Every few seconds the provider declines
  what it is asked to pay out, so that credits have to come back.
- One request in four goes out twice at the same moment. Whoever gets no answer sends the same again, with the same key.
- Every second or two one of the ten processes is killed, most of the time without a warning; the broker and the database are
  restarted once each.

The run writes down what people paid at the provider and what they were told. Then it waits until the background jobs have
finished what was interrupted and every event has been read, and holds the databases against that and against the provider:

| | What has to be true |
|---|---|
| Credits | Each deposit somebody paid is credited once, to that person and in full; each withdrawal is debited once and each declined one refunded once; accounts and shares hold exactly what was paid in less what was paid out |
| Provider | It has paid what payments counts as paid out, nothing that was refunded, and has made no payout that payments does not know |
| Trades | The ledger has exactly the trades that people were told of, each for the right one; its replay gives the balances; market-data has counted the same; nobody holds shares of a resolved market |
| Events | The audit log has every published event once, and one for each deposit, withdrawal, trade, market and member by the state they are in, whether or not one was published; its chain holds; no consumer has set one aside |
| Members | Three of four got in, twice; Keycloak's tokens have everybody who has joined, and the last role |
| Requests | Every one got one answer in the end, none a `500` and no refusal but the expected ones |
| Services | None ended by itself or called for a person in its log; one that is asked to stop does so within 20 s |

A storm in which little happens would pass all of this, so it also fails when a part of it broke off, when the broker or the
database was not restarted, or when there were too few deposits, payouts, trades, refunds or resolved markets.

What it does is random, so a failure may not come back in the next run; the logs of the services stay in `logs/`.

## In parts

```bash
./run.sh up                    # the containers
./run.sh start                 # the services
./run.sh flows                 # all steps, as often as you like: each time with new people
./run.sh flows sharing         # one step, with the steps it needs before it
./run.sh storm 60              # a minute of the storm; the steps can be run again after it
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
