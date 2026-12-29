# infrastructure

Terraform for **Chance**. One root configuration (`envs/prod`) manages three things:

1. **Azure**: the identity that the workflows of the repository `deployments` log in as (OIDC, no
   stored secret) and its two roles on the AKS cluster: read it from inside, and start and stop it.
   No service repository logs in to Azure: Argo CD in the cluster fetches new versions itself.
2. **Azure Functions**: the app of the audit export, the one part that runs outside the cluster
   ([The audit export](#the-audit-export)).
3. **GitHub organization settings** (`RSO-ekipa10`): the Actions variables and secrets for the
   Azure login, the team's write access to the repositories, and the settings, `production`
   environment and branch ruleset of the service repositories.
   Settings change through pull requests instead of clicks on settings pages.

A second root configuration, `envs/test`, does the same for the test organization `tmp-tmppp`,
with its own state and its own deploy identity ([Test organization](#test-organization-tmp-tmppp)).

## What is managed, and what deliberately is not

| Managed here | Where |
|---|---|
| User-assigned managed identity `rso-github-deploy` in `rso-rg`, with one federated credential, for the environment `production` of `deployments` | `modules/github-oidc`, `envs/prod/azure.tf` |
| Role "Azure Kubernetes Service Cluster User Role" on `rso-cluster` for that identity | `envs/prod/azure.tf` |
| Custom role "RSO-ekipa10 cluster start and stop" (two actions, assignable in `rso-rg` only) and its assignment on `rso-cluster` to that identity | `envs/prod/azure.tf` |
| The function app `chance-audit-export` with its plan, storage account, identity and logs, in a group of its own, `rso-functions-rg`; and the role "Website Contributor" on that app for `rso-github-deploy` | `envs/prod/functions.tf`, `envs/prod/azure.tf` |
| Organization variables `AZURE_CLIENT_ID` (visible to `deployments`), `DOCKERHUB_USERNAME` and `RELEASE_APP_CLIENT_ID` (visible to all repositories; set by hand before the pipelines need them and adopted with `import` blocks) | `envs/prod/github.tf` |
| Organization secrets `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` (identifiers, visible to `deployments`; see [Secrets](#secrets-and-identifiers)) | `envs/prod/github.tf` |
| Write access ("push") of the team `devs` (both members) to the 19 repositories: the 14 services, `deployments`, `.github`, `audit-export`, `infrastructure` and `documentation` | `envs/prod/github.tf` |
| The 14 service repositories (`local.service_repositories`) and `deployments`: their settings (created by hand, adopted with one `for_each` import) with the description `Chance: <name>`, secret scanning and push protection on, Dependabot alerts and security updates, and a ruleset on the default branch; in `deployments` also the environments `production` and `stop-later` (a wait of four hours before the cluster goes off again), both with the deployment branch policy `main` | `envs/prod/github.tf` |
| For `.github`, `audit-export` and this repository only a ruleset on the default branch, each with the check of its own workflow; in `.github` also one that keeps the release tags (`v*`) from being moved or deleted. For `documentation`, which has no check, one that only refuses force pushes and deleting the branch | `envs/prod/github.tf` |
| Resource group `rso-rg` and cluster `rso-cluster`: made by hand, adopted on 26 December 2026 without a change, both with `prevent_destroy` | `envs/prod/cluster.tf` |
| A monthly budget of 40 on the whole subscription, in the currency of the bill. The owners get a mail at half of it, at all of it, and when Azure expects the month to pass it | `envs/prod/budget.tf` |

| Not managed here | Why |
|---|---|
| Starting and stopping the cluster | The workflow `cluster` of `deployments`. Terraform has no power-state setting, so a stopped cluster is no drift. |
| The GitHub App that releases versions | Made by hand (GitHub has no API for it): installed on `deployments` only, one permission, "Contents: read and write". Only its two identifiers come here as variables; its key is the organization secret `RELEASE_APP_KEY`. |
| The state storage (`rso-tfstate-rg`) | Made once by hand (bootstrap below) and protected by a `CanNotDelete` lock, so nothing in `envs/prod` can delete its own state. |
| Creating, deleting or archiving repositories | The team creates repositories by hand. Adopted repositories have `prevent_destroy` and, as a second net, `archive_on_destroy`. |
| The settings of the `.github` repository | Not adopted, only the team's access to it and its rulesets. Its security settings are turned on by hand ([First apply](#first-apply), point 8). |
| Credentials (`DOCKERHUB_TOKEN`, database passwords, ...) | See [Secrets](#secrets-and-identifiers). |
| Two-factor authentication for the organization | The API cannot change it; turned on by hand. |
| Kubernetes objects | Argo CD, from the repository `deployments`. The limits of the namespace `prod` belong to no service: Argo CD takes them from `cluster/` here ([Limits of the prod namespace](#limits-of-the-prod-namespace)). |

The rulesets are active from the first apply. Each requires a pull request whose check
`pipeline / test` (in `deployments`: `check`) passed (reported by the GitHub Actions app; nothing
else can report it) and blocks force pushes and deleting the default branch. Where a repository has
checks of its own beside the shared pipeline, those are required too (`local.further_checks`): the
integration tests of `markets`, `trading`, `market-data` and `market-maker`, trading's gRPC contract
(`proto`), and the chart rules of `broker`, `database`, `gateway` and `observability`. Whoever renames
such a job changes its name there first, or nothing can be merged. No review is required:
a pull request merges as soon as its checks are green. Only in `deployments` one actor may write to
`main` directly, the release App: what it writes has passed the tests of the service's repository.

**From the first apply on, every change to `main` of a service repository is a pull request
with a green `pipeline / test`.** So each repository's first commit is pushed to `main` before
the apply, and from then on its pipeline must pass: a committed lock file, passing tests and a
chart that lints.

## Layout

```
envs/prod/            root configuration for RSO-ekipa10 (prod is the only environment in Azure)
  versions.tf         Terraform and provider versions
  backend.tf          remote state in Azure Storage (partial configuration)
  backend.hcl.example copy to backend.hcl and set the storage account name
  providers.tf        azurerm (Azure CLI login) and github (GITHUB_TOKEN)
  variables.tf        subscription_id, dockerhub_username, release_app_*, github_owner
  azure.tf            the deploy identity, its cluster roles, the subscription guard
  github.tf           organization variables and secrets, team access, the settings,
                      environment and rulesets of the managed repositories
  cluster.tf          rso-rg and rso-cluster
  functions.tf        the function app of the audit export, all in rso-functions-rg
  budget.tf           the mail when a month gets expensive
  outputs.tf          client ID, principal ID, expected OIDC subjects
envs/test/            the same for the test organization tmp-tmppp: own state key, own identity,
                      reads rso-rg and rso-cluster only (see Test organization)
modules/github-oidc/  reusable: identity, one federated credential per repository, roles
  tests/              terraform test with a mock provider (plan only, no Azure access)
cluster/              prod-limits.yaml: ResourceQuota and LimitRange of the namespace prod
local/                what the services need on a development machine, and how to run them there
  e2e/                all services together, checked from the sign-up on
ansible/              playbook that installs the project's command-line tools on that machine
.tflint.hcl           TFLint with the azurerm ruleset
```

## Local development

Neither folder touches Azure, GitHub or the cluster.

- [`local/`](local/README.md): `docker compose up -d --wait --build` starts what the services depend on (PostgreSQL
  with a database and a login for each, NATS with JetStream, Keycloak with the realm of `identity`, a mail catcher,
  the mock payment provider), and one service or all seven run natively against it.
- [`local/e2e/`](local/e2e/README.md): `run.sh all` does that with all seven, goes through the main flows as people
  would, prints each check as PASS or FAIL and removes everything again.
- [`ansible/`](ansible/README.md): a playbook that installs the project's command-line tools on this machine at one
  set of versions. A dry run shows first what it would change.

## OIDC subject

The organization's repositories send the immutable, ID-based subject

```
repo:RSO-ekipa10@<organization ID>/<repository>@<repository ID>:environment:<environment>
```

so a renamed repository, or a new one with an old name, cannot log in. Terraform reads both IDs
from GitHub. To look at them by hand:

```bash
gh api orgs/RSO-ekipa10 --jq .id
gh api repos/RSO-ekipa10/markets --jq .id
gh api repos/RSO-ekipa10/markets/actions/oidc/customization/sub   # "use_immutable_subject": true
terraform -chdir=envs/prod output deploy_oidc_subjects             # after the first apply
```

When an `azure/login` step fails with `AADSTS700213`, compare the `subject claim` line of its
log with that output.

## Prerequisites

Terraform 1.17.x, Azure CLI, GitHub CLI. The playbook in [`ansible/`](ansible/README.md) installs the
first two.

Your Azure account needs Owner on the subscription, or at least on `rso-rg` and on `rso-functions-rg`,
the group of the audit export (Contributor plus
User Access Administrator or Role Based Access Control Administrator works too): Terraform
creates a managed identity with a federated credential (Contributor-level rights), a custom role
and two role assignments on the cluster (role-assignment rights). User Access Administrator alone fails at
apply. Reading and locking the state needs Storage Blob Data Contributor on the state account,
and the subscription guard in `envs/prod/azure.tf` needs Reader on `rso-tfstate-rg` (Owner on
the subscription covers both; bootstrap below). The teammate must be a member, or an invited
guest, of the subscription's directory; a guest signs in with
`az login --tenant <directory-domain>`.

The GitHub part needs an organization owner's token: organization variables and secrets, team
access and repository security settings are owner or admin operations.

## One-time bootstrap: the state storage

Run once, by the subscription owner. Account name: `rsotfstate1318` (3-24 lowercase letters and
digits, globally unique; if the check below prints `false`, pick another number and use it in
`backend.hcl` and `envs/prod/azure.tf`).

```bash
az provider register --namespace Microsoft.Storage --wait
az storage account check-name -n rsotfstate1318 --query nameAvailable    # must print true

az group create -n rso-tfstate-rg -l denmarkeast
az storage account create -n rsotfstate1318 -g rso-tfstate-rg -l denmarkeast \
  --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
  --allow-blob-public-access false --allow-shared-key-access false
SA_ID=$(az storage account show -n rsotfstate1318 -g rso-tfstate-rg --query id -o tsv)

# Data access with Entra ID for each member, by object ID: no directory lookup, so it works for
# guest and restricted university accounts too. The object ID is in the portal under
# Microsoft Entra ID > Users > <member> > Object ID (or `az ad signed-in-user show --query id -o tsv`).
az role assignment create --assignee-object-id <member-object-id> --assignee-principal-type User \
  --role "Storage Blob Data Contributor" --scope "$SA_ID"
# The control-plane roles of Prerequisites for the teammate (run by the subscription owner):
az role assignment create --assignee-object-id <teammate-object-id> --assignee-principal-type User \
  --role Owner --scope "$(az group show -n rso-rg --query id -o tsv)"
az role assignment create --assignee-object-id <teammate-object-id> --assignee-principal-type User \
  --role Reader --scope "$(az group show -n rso-tfstate-rg --query id -o tsv)"
# The group of the audit export comes with the first apply, by the subscription owner; after it the same for that one:
az role assignment create --assignee-object-id <teammate-object-id> --assignee-principal-type User \
  --role Owner --scope "$(az group show -n rso-functions-rg --query id -o tsv)"
# Roles take a few minutes to apply, then:
az storage container create --account-name rsotfstate1318 -n tfstate --auth-mode login

# Recovery net for the state: blob versions, 7 days of blob and container soft delete.
az storage account blob-service-properties update --account-name rsotfstate1318 -g rso-tfstate-rg \
  --enable-versioning true --enable-delete-retention true --delete-retention-days 7 \
  --enable-container-delete-retention true --container-delete-retention-days 7

# Nobody deletes the state account or its group by mistake (free; blob writes and the state lock
# keep working). CanNotDelete, never ReadOnly.
az lock create --name keep-tfstate --resource-group rso-tfstate-rg --lock-type CanNotDelete
```

For a teammate who should only plan, use Reader on `rso-rg` instead of Owner; either role is an
Azure change the subscription owner decides on. The lock does not protect the data (deleting a
blob or the container is a data operation); the soft delete settings cover that. If the account
exists already, run only the last two commands.

Then, in each working copy:

```bash
cp envs/prod/backend.hcl.example envs/prod/backend.hcl    # backend.hcl is ignored by Git
# set storage_account_name = "rsotfstate1318"
```

There are no storage keys or SAS tokens: shared-key access is off and the backend logs in with
Entra ID (`use_azuread_auth`). State locking is automatic (a blob lease).

## Every session

```bash
az login
az account list --query "[].{name:name, id:id}" -o table   # both members' subscriptions are called "Azure for Students"; take the project one by ID (ask the owner)
az account set --subscription <project subscription ID>
az storage account show -n rsotfstate1318 -g rso-tfstate-rg --query name -o tsv   # must print rsotfstate1318, otherwise this is the wrong subscription
export TF_VAR_subscription_id="$(az account show --query id -o tsv)"
export TF_VAR_dockerhub_username="<docker-hub-namespace>"
export TF_VAR_release_app_id="<App ID>"                   # both on the settings page of the release App
export TF_VAR_release_app_client_id="<Client ID>"

# The github provider needs admin:org (organization Actions variables and secrets, team access)
# and repo (gh always has repo):
gh auth refresh -h github.com -s admin:org
export GITHUB_TOKEN="$(gh auth token)"

terraform -chdir=envs/prod init -backend-config=backend.hcl
```

The token and the IDs exist only as environment variables of the shell, never in a file.
Terraform checks the subscription as well: the plan stops with "Wrong subscription" when
`rsotfstate1318` is not in `rso-tfstate-rg` of the current subscription.

At the end of the session:

```bash
# Drop admin:org from the stored gh login again.
unset GITHUB_TOKEN
gh auth refresh -h github.com -r admin:org
```

## First apply

In this order:

1. The pipeline side is ready: the shared workflow in `.github` (on `main`) and the callers read
   `vars.DOCKERHUB_USERNAME`, `secrets.DOCKERHUB_TOKEN`, `vars.RELEASE_APP_CLIENT_ID` and
   `secrets.RELEASE_APP_KEY`. The release App exists and is installed on `deployments`.
2. The state storage exists (bootstrap above).
3. All 19 repositories exist (created by hand), and each of the 14 services and `deployments` has
   its first commit on `main` (at least its workflows and `.github/CODEOWNERS`) before its ruleset
   exists. After the apply `main` takes changes only through pull requests with a green check. The
   federated credential names `deployments` by its numeric ID (`modules/github-oidc`), which
   `data.github_repository.deploy` reads at plan time: plan only after it exists, and never delete
   and re-create it after the apply without planning and applying again.
4. Set up the session (above, with the values the hand-made variables `DOCKERHUB_USERNAME` and
   `RELEASE_APP_CLIENT_ID` have) and plan:
   `terraform -chdir=envs/prod plan -out=plan.tfplan`
5. At the first apply the plan said `17 to import, 75 to add, 15 to change, 0 to destroy`. For a new start it says more:
   what has been added since comes on top (the audit export, the environment `stop-later`, more rulesets), and
   `rso-rg` and `rso-cluster`, if they exist, need `import` blocks first, or the plan wants to make them. What it was made of:
   - import: `github_repository.managed["<repository>"]` (15), and with no change
     `github_actions_organization_variable.dockerhub_username` and `.release_app_client_id`;
   - add, Azure (5): the identity, its federated credential, its two roles on the cluster
     (`module.deploy_identity...`), the custom role;
   - add, organization (5): the variable `AZURE_CLIENT_ID`, the secrets `AZURE_TENANT_ID` and
     `AZURE_SUBSCRIPTION_ID` and their repository access;
   - add, team access, one for each repository;
   - add, per managed repository (3 x 15): Dependabot alerts, Dependabot security updates, the
     ruleset;
   - add, for `deployments` (4): the environments `production` and `stop-later`, each with its branch policy `main`;
   - change: each `github_repository.managed` with exactly `description`, `archive_on_destroy`,
     `ignore_vulnerability_alerts_during_read` (Terraform-only values) and
     `security_and_analysis` (secret scanning and push protection turned on). Any other `~` line
     is drift: write GitHub's value into `github.tf` instead of accepting it.
   Team access that was granted by hand before the apply shows as an add; creating it again
   changes nothing on GitHub.
6. Review and apply as in the routine below.
7. Check the result (names and statuses only):
   ```bash
   gh api repos/RSO-ekipa10/markets/codeowners/errors              # expect "errors": []
   gh api repos/RSO-ekipa10/markets --jq .security_and_analysis    # secret scanning and push protection "enabled"
   gh api orgs/RSO-ekipa10/actions/secrets --jq '.secrets[].name'
   gh api repos/RSO-ekipa10/markets/rulesets --jq '.[] | [.name, .enforcement] | @tsv'
   gh api repos/RSO-ekipa10/deployments/environments --jq '.environments[].name'   # production, stop-later
   ```
8. By hand (not in Terraform):
   - `.github` repository, Settings > Advanced Security: turn on secret scanning, push
     protection and Dependabot security updates (free on public repositories);
   - organization settings: require two-factor authentication;
   - delete the hand-made leftovers once the pipelines read the new names: the organization
     variables `AZURE_TENANT_ID` / `AZURE_SUBSCRIPTION_ID` and the organization secret
     `DOCKERHUB_USERNAME`, if they exist.

## Routine: plan, review, apply

1. Make a branch, change the code and run the checks CI runs:
   ```bash
   terraform fmt -recursive
   terraform -chdir=envs/prod validate
   terraform -chdir=modules/github-oidc test
   tflint --recursive
   ```
2. Plan and save the plan: `terraform -chdir=envs/prod plan -out=plan.tfplan`
3. Read it. Find `Plan: X to add, Y to change, Z to destroy` (and `N to import`). Stop on any
   destroy or replacement (`-/+`, `must be replaced`) you did not intend, and never apply a plan
   that replaces `rso-cluster`, `rso-rg`, the deploy identity or its role assignment, or that
   changes `AZURE_SUBSCRIPTION_ID` / `AZURE_TENANT_ID` (a `~` on
   `github_actions_organization_secret.azure_login`: the plan hides the value, so a change there
   means another subscription or tenant).
4. Open a pull request with only the `Plan:` line and the changed resource addresses with their
   actions in its description, never attribute values: the plan shows IDs (role assignment
   scope, resource IDs) in plain text, and this repository is public.
   ```bash
   terraform -chdir=envs/prod show -no-color plan.tfplan | grep -E '^(  # |Plan:)'
   ```
   The other member reviews the values by planning the branch locally.
5. After the approval apply exactly the reviewed plan, then merge right away so `main` matches
   what runs:
   `terraform -chdir=envs/prod apply plan.tfplan`
6. Delete `plan.tfplan` (it holds values in plain text; Git ignores it) and end the session
   (above).

If the plan says the state is locked, someone else is running Terraform: wait, never force the
unlock.

## Scaling the cluster

Decided in ADR-063: the node pool's autoscaler runs between one and two nodes, so a second node
exists only while Pods are Pending. KEDA scales audit, which reads events and should follow its
backlog; the HorizontalPodAutoscaler stays for market-data only.

The pool's range, the autoscaler's settings and the network engine are in `envs/prod/cluster.tf`, so
a change of them is a pull request and a plan. Stopping and starting the cluster keeps all of it.

They were set by hand before the adoption. A cluster made anew needs the same, in this order:

```bash
az aks nodepool update --resource-group rso-rg --cluster-name rso-cluster --name agentpool --disable-cluster-autoscaler
az aks nodepool scale --resource-group rso-rg --cluster-name rso-cluster --name agentpool --node-count 1
az aks nodepool update --resource-group rso-rg --cluster-name rso-cluster --name agentpool \
  --enable-cluster-autoscaler --min-count 1 --max-count 2
az aks update --resource-group rso-rg --name rso-cluster --cluster-autoscaler-profile skip-nodes-with-system-pods=false
az aks update --resource-group rso-rg --name rso-cluster --network-dataplane cilium --network-policy cilium
```

- A lower minimum alone removes no node: the autoscaler leaves every node with a system Pod alone, and
  each has some. So the pool goes to one node by hand, and the profile lifts that rule.
- The network engine comes last, with one node: it sets the nodes up anew and takes one more for that
  time, and the quota of 4 vCPU has room for two. Until then no NetworkPolicy was enforced at all.
- `--network-dataplane cilium` alone is refused; it needs the policy engine named too.

**What it does.** With every service but market-data and the monitoring, one node has 99 % of its CPU
requested and 58 % of its memory, and part of the Pods wait. The second node was ready
after about a minute and a half. So count on two nodes while the application is on: the CPU requests decide, not
the memory (the services use 30 to 40 MiB each).

Cost: about USD 0.14 an hour for each node (Standard_DS2_v2). The autoscaler removes the second one
once it has not been needed for about ten minutes.

**What was taken off to fit one node.** All Pods together reserved 2147m of the 1900m one node gives,
and used about 200m on each of two. Two parts of AKS that nothing here uses are off in `cluster.tf`:

- workload identity (200m): it lets Pods log in to Azure, and no Pod does. The jobs of `deployments`
  log in with their own federated credential, which does not need it. The OIDC issuer stays: turning
  that off would mean a new cluster.
- the image cleaner (100m): it removes unused images once a week. The kubelet does that itself when
  the disk is 85 % full.

**KEDA on.**

```bash
az aks update --resource-group rso-rg --name rso-cluster --enable-keda
kubectl get pods -n kube-system -o wide | grep -i keda
kubectl describe nodes | grep -A 12 'Allocated resources'
```

The add-on has no charge of its own, but its six Pods in `kube-system` reserve CPU and memory that
cannot be changed: 420m, a fifth of what a node gives (KEDA 2.17.3, read on 2026-12-26). So it is on
only to show the scaling, which audit's README describes. Terraform leaves it alone
(`ignore_changes`).

Two operators run, and only the leading one answers the metrics server. It took that server more than
three minutes to find it; until then `kubectl get hpa -n prod` says `<unknown>` and nothing scales.

**KEDA off.** In this order:

1. audit's ScaledObject off: `keda.enabled` false in its values, deployed.
2. `az aks update --resource-group rso-rg --name rso-cluster --disable-keda`

The other way round, audit's release still holds an object whose kind is gone, and its next
upgrade fails.

KEDA reads the consumers' lag from the broker's monitoring port 8222, so the broker's
NetworkPolicy has to admit `kube-system` there.

## Updates of the cluster

Azure brings patches of Kubernetes and new node images by itself, on Sundays from 0:00 to 8:00 UTC (`envs/prod/cluster.tf`).
It cannot do that while the cluster is off, and it is off every night. So once a month let it run through a Sunday: set the
repository variable `KEEP_RUNNING_UNTIL` of `deployments` to that Sunday and start the cluster on Saturday evening. Stop it
when the updates are in; otherwise it goes off on Sunday night. That is 12 to 24 hours of one node, or two while it changes
them.

An update takes one more node before it lets one go, and the quota of 4 vCPU has room for two. With two nodes running the
third is refused and the update fails, without a word to anybody. So on Saturday evening `kubectl get nodes` has to show
one node. With the whole application on it shows two, and what does not fit into one has to go for the weekend: in
`deployments`, because Argo CD brings back what is scaled down by hand. On Monday compare the two versions with those
from before. What runs now:

```bash
az aks show --resource-group rso-rg --name rso-cluster --query currentKubernetesVersion --output tsv
az aks nodepool list --resource-group rso-rg --cluster-name rso-cluster --query '[].nodeImageVersion' --output tsv
```

The name of the node image ends with the date it was made.

## The audit export

The export of the audit log is a function on the plan Flex Consumption (ADR-038): it is used now and
then, only reads, and costs something only while it runs, so it needs no room in the cluster.
`envs/prod/functions.tf` makes the empty app. Its code comes from the repository `audit-export`
through the workflow `function` of `deployments`.

- **No secret.** The function reads the log through the public gateway with the token of the admin
  who asks. Its package and the host's notes are in a storage account without keys, which only the
  app's own identity may read; the logs take that identity too. A new version comes with the login of
  `deployments`; publishing passwords are off.
- **What it costs.** The time an export takes, and nothing in between. The logs stop at 0.15 GB a day,
  less than what is free in a month. `maximum_instance_count` is the ceiling for a flood of requests.
- **Capacity** (`local.audit_export`): instances of 2 GB, eight exports at once on each, five instances
  at most. An export holds its file in memory, and the function itself refuses more than ten at once.
- **Before the first apply**, once, by the subscription owner, since Terraform registers no resource
  providers:
  ```bash
  for p in Microsoft.Web Microsoft.App Microsoft.Insights Microsoft.OperationalInsights; do az provider register --namespace "$p" --wait; done
  ```
- **Every plan shows one change**, `+ "AzureWebJobsStorage" = null` in the app's settings. The setting is empty on
  purpose, and an empty one never comes back into the state. To apply something else without it, name that with `-target`.
- **All of it away:** first take its address out of `deployments` and wait until the page offers no export any
  more. Then take `functions.tf` and the role in `azure.tf` out, plan, apply. In the other order the page would go on
  sending the tokens of admins to a host name that somebody else may be able to take. Nothing in the cluster depends on it.

## Limits of the prod namespace

All services and all organizations share the namespace `prod`. `cluster/prod-limits.yaml` caps what
the namespace may take together (ResourceQuota) and gives a container that asks for nothing small
defaults (LimitRange), so a wrong replica count or a forgotten request cannot starve the ingress,
the monitoring or the node itself. It also refuses a second public address and more than four disks,
both of which cost money.

Argo CD applies the folder before anything runs in the namespace, at the commit that
`platform.limits` in `apps/values.yaml` of `deployments` names. After a change here, a pull request
there moves that commit. What is used and allowed:

```bash
kubectl describe resourcequota,limitrange -n prod
```

Where the numbers come from, with every service scaled to its maximum (ADR-063):

| In `prod` | Pods | CPU requests | Memory requests | Memory limits |
|---|---|---|---|---|
| PostgreSQL | 1 | 50m | 384Mi | 768Mi |
| NATS with its exporter | 1 | 60m | 112Mi | 288Mi |
| Keycloak | 1 | 100m | 768Mi | 1Gi |
| tenants, payments, market-maker | 3 | 75m | 288Mi | 768Mi |
| audit, markets, trading, two each | 6 | 150m | 576Mi | 1536Mi |
| market-data, two | 2 | 50m | 256Mi | 768Mi |
| payment-provider, web | 2 | 35m | 80Mi | 256Mi |
| **Together** | **16** | **520m** | **2464Mi** | **5408Mi** |
| Canaries of tenants, payments, audit and web, each with its judge | +4 | +125m | +368Mi | +960Mi |
| The rolling updates after them | +4 | +85m | +304Mi | +832Mi |
| Twelve smoke tests, the setup and the backup of the database | +14 | +140m | +288Mi | +640Mi |
| **At the worst moment of a start that brings new versions of everything** | **38** | **870m** | **3424Mi** | **7840Mi** |
| **Quota** | **40** | **1500m** | **3584Mi** | **8Gi** |

A Pod over the quota is not created: its Deployment says so (`kubectl describe replicaset -n prod`,
"exceeded quota") and the version is taken back. So raise the numbers here before a new
service, a canary or a third replica, not after. The quota stays below one node's room (2 vCPU and 7 GiB,
less what AKS reserves), because the gateway and the monitoring live in namespaces of their own.

## Adding the next service repository

1. Create the repository by hand (`gh repo create RSO-ekipa10/<repo> --public`).
2. Push its first commit to `main` (at least `.github/workflows/ci-cd.yml` and
   `.github/CODEOWNERS`) before any ruleset exists for it.
3. Add its name to `local.service_repositories` in `envs/prod/github.tf`. The plan imports its
   settings and adds its Dependabot settings and its ruleset, which is active from the apply, so
   its pipeline must pass from then on. It gets no login to Azure.
4. Add its name to `github_team_repository.devs` in `envs/prod/github.tf`, so both members have
   write access.
5. After the apply `gh api repos/RSO-ekipa10/<repo>/codeowners/errors` must show `"errors": []`.
6. Add it to `apps/values.yaml` of `deployments` and make `RELEASE_APP_KEY` visible to it.

## Test organization (tmp-tmppp)

`tmp-tmppp` is the team's test organization: a copy of the project's public repositories with
the same shared pipeline (`tmp-tmppp/.github`), for trying pipeline and settings changes away
from RSO-ekipa10. `envs/test` is a second root configuration that gives it what `envs/prod`
gives RSO-ekipa10. Its state has its own key (`test.terraform.tfstate`, same storage account and
container), so it never reads, locks or changes the state or the objects of `envs/prod`.

| | `envs/prod` (RSO-ekipa10) | `envs/test` (tmp-tmppp) |
|---|---|---|
| State key | `prod.terraform.tfstate` | `test.terraform.tfstate` |
| Deploy identity | `rso-github-deploy`, for `deployments` only | `rso-github-deploy-test`, one federated credential for each of the same 14 repositories in tmp-tmppp (environment `production`) |
| Role on `rso-cluster` | Cluster User | the same |
| `rso-rg`, `rso-cluster` | managed in `cluster.tf` | read only, never imported: one object, one state |
| `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` | written | written: the test identity's client ID, the same tenant and subscription |
| `DOCKERHUB_USERNAME` | set by hand first, adopted by Terraform | set by hand, like `PUBLIC_HOST`, `ACME_EMAIL` and the secrets (the repository script prints the commands) |
| Team `devs` | made by hand, read; write access to the 19 repositories | created by Terraform with both members (`TF_VAR_devs_members`) as maintainers; write access to 17 of them, without `deployments` and `documentation` |
| Repository settings | the 14 services and `deployments` adopted with one `for_each` import: wiki on and the description `Chance: <name>` | all 14 service repositories adopted with one `for_each` import: wiki off and the description the script sets |
| Environment `production` and its policy `main` | created by Terraform | owned by the repository script, not by Terraform (one owner per object) |
| Ruleset on the default branch | the 14 services and `deployments`, always active, no review required | all 14 service repositories; enforcement from `ruleset_enforcement` (default `active`), with a code-owner review |
| Dependabot alerts | turned on (`github_repository_vulnerability_alerts`) | turned on (`github_repository_vulnerability_alerts`), because the security updates need them |

Shared with `envs/prod` on purpose: the cluster, its namespaces and Helm release names, and the
Docker Hub namespace. **Only one organization may run deploy jobs at a time**, or each overwrites
the other's releases and image tags. Both identities are cluster admins in effect.

### Order of steps

1. Whoever runs Terraform owns tmp-tmppp, both members are in the organization, and the state
   storage exists ([bootstrap](#one-time-bootstrap-the-state-storage)).
2. **Repositories first.** Run the team's repository script (`create_test_repos.sh`) without
   arguments (a dry run), then with `--apply`. It creates the repositories and, for the 14
   service repositories, the environment `production` limited to `main`, and pushes `main`: the
   first commits must be on `main` before the rulesets exist. Then set the variables and secrets
   it prints, by hand.
3. Read-only checks:
   ```bash
   gh api repos/tmp-tmppp/markets/actions/oidc/customization/sub   # "use_immutable_subject": true, as in RSO-ekipa10
   gh api orgs/tmp-tmppp/members --jq '.[].login'                 # both members
   gh api orgs/tmp-tmppp/repos --paginate --jq '.[].name' | sort  # the 14 service repositories, .github, audit-export, infrastructure
   for r in markets trading market-data market-maker broker observability tenants payments audit payment-provider identity gateway database web; do
     gh api "repos/tmp-tmppp/$r/branches/main" --jq .name > /dev/null 2>&1 || echo "$r: no main"
   done                                                          # must print nothing
   ```
   A repository without `main` stops you: commit in its folder, run the script again and check
   again. The rulesets of the apply allow changes to `main` only through pull requests, so such a
   repository could never get its first commit by a push.
   If `use_immutable_subject` is not `true`, stop as well: the federated credentials expect the
   ID-based subject ([OIDC subject](#oidc-subject)), and every `azure/login` would fail with
   `AADSTS700213`.
4. The session of [Every session](#every-session) (without its `TF_VAR_dockerhub_username` and
   `envs/prod` init lines), with a tmp-tmppp owner's token, plus:
   ```bash
   cp envs/test/backend.hcl.example envs/test/backend.hcl   # set storage_account_name; the key stays test.terraform.tfstate
   export TF_VAR_devs_members='["<member-1>","<member-2>"]'  # GitHub user names, without @
   terraform -chdir=envs/test init -backend-config=backend.hcl
   terraform -chdir=envs/test state list                     # before the first apply: prints nothing
   ```
   Never copy `envs/prod/backend.hcl` here: with prod's key the test plan runs against prod's
   state (it would replace prod's deploy identity and destroy its repository settings). `state
   list` prints nothing before the first apply and only test addresses later; an address that only
   prod has, such as `github_repository_environment.production` or
   `github_actions_organization_variable.dockerhub_username`, means the backend points at prod:
   stop, fix `backend.hcl` and run `init -reconfigure`.
5. Plan: `terraform -chdir=envs/test plan -out=plan.tfplan`. With two members it must say
   **`14 to import, 83 to add, 14 to change, 0 to destroy`**:
   - import: `github_repository.service["<repository>"]`, 14;
   - add, Azure (16): the identity, its 14 federated credentials, its role on the cluster;
   - add, organization (5): `AZURE_CLIENT_ID`, the secrets `AZURE_TENANT_ID` and
     `AZURE_SUBSCRIPTION_ID` and their repository access;
   - add, team (20): the team, 2 memberships, access to 17 repositories;
   - add, per service repository (3 x 14): Dependabot alerts, Dependabot security updates, the ruleset;
   - change: each `github_repository.service` with exactly `archive_on_destroy`,
     `ignore_vulnerability_alerts_during_read` (Terraform-only values) and `security_and_analysis`
     (secret scanning and push protection, when they are off). Any other `~` line is drift:
     write GitHub's value into `envs/test/github.tf` instead of accepting it.
   Stop on any destroy or replacement and on any address not in this list.
6. Review as in the [routine](#routine-plan-review-apply), apply exactly that plan with
   `terraform -chdir=envs/test apply plan.tfplan`, and delete `envs/test/plan.tfplan`.
7. Check (names and statuses only):
   ```bash
   gh api orgs/tmp-tmppp/actions/secrets --jq '.secrets[].name'
   gh api orgs/tmp-tmppp/actions/variables --jq '.variables[].name'
   gh api repos/tmp-tmppp/markets/rulesets --jq '.[] | [.name, .enforcement] | @tsv'
   gh api repos/tmp-tmppp/markets/codeowners/errors              # expect "errors": []
   terraform -chdir=envs/test output deploy_oidc_subjects
   ```

After the apply, `main` of each service repository takes changes only through a pull request
with a green `pipeline / test`, and the script's push of `main` is rejected for those
repositories. To pause the rulesets without deleting them, set the default of
`ruleset_enforcement` in `envs/test/variables.tf` to `disabled` in a pull request, then plan and
apply (a `TF_VAR_` for one session is undone by the next plan). A new service repository goes
into `local.deploy_repositories` of `envs/test/azure.tf` and into the script's list (one identity
holds at most 20 credentials, so 6 more fit).

### Retiring the test organization

When the test organization is no longer needed:

1. The callers of the shared pipeline point at `RSO-ekipa10/.github` and `envs/prod` is set up
   as in [First apply](#first-apply). Nothing of `envs/test` carries over: the prod identity, its
   credentials and the RSO-ekipa10 settings are separate objects.
2. Stop the test organization's deploy jobs before the first prod deploy (shared cluster).
3. Retire `envs/test` in a pull request, before the test organization is deleted (once it is
   gone, the GitHub deletes fail):
   - in `envs/test/github.tf`, delete the `github_repository.service` block and its `import`
     block, add the block below, and write `each.key` instead of
     `github_repository.service[each.key].name` (three places). The repositories stay as they are.
     ```hcl
     removed {
       from = github_repository.service
       lifecycle {
         destroy = false
       }
     }
     ```
   - `terraform -chdir=envs/test plan -out=plan.tfplan`: 0 to add, 0 to change, 0 to destroy,
     with the 14 repositories listed as no longer managed by Terraform. Apply that plan; no
     repository is left in this state.
   - `terraform -chdir=envs/test plan -destroy -out=destroy.tfplan`: with two members, 83 to
     destroy. Every address must belong to `envs/test`: the test identity, its credentials and
     role assignment, the tmp-tmppp variable, secrets, team, team access, alerts, security
     updates and rulesets. Stop on anything else.
   - `terraform -chdir=envs/test apply destroy.tfplan`. It deletes the test identity, so the
     public test repositories can no longer log in to Azure.
4. Delete `envs/test`, its step in `.github/workflows/terraform.yml`, its entry in
   `.github/dependabot.yml` and this section; then delete the state blob
   (`az storage blob delete --account-name rsotfstate1318 -c tfstate -n test.terraform.tfstate --auth-mode login`).
   With blob versioning on (bootstrap), the deleted state stays as earlier versions of the blob,
   with the tenant, subscription and identity IDs in them: list them with `az storage blob list
   --account-name rsotfstate1318 -c tfstate --include v --prefix test.terraform.tfstate
   --auth-mode login` and delete each with `az storage blob delete ... --version-id <id>`.
   Delete or archive the test organization by hand if the team wants.

### Costs of the test setup

The identity, its federated credentials and its role assignment are free; the state blob is a
few kilobytes (well under USD 0.01 a month, in the existing account); the GitHub variables,
secrets, team, rulesets, secret scanning, push protection and Dependabot are free on public
repositories. Plan and apply are free and work while the cluster is stopped (they read only its
ID). A deploy from the test organization needs the cluster running, which costs what it costs for
prod: about USD 0.14 an hour per DS2_v2 node with one or two nodes (autoscaler 1 to 2), plus
disk, IP and load balancer (ADR-039, Sweden Central list
price; the cluster's own region is not checked). The test organization adds no cluster cost of
its own, and only one of the two organizations deploys at a time.

## Secrets and identifiers

Terraform writes every value it manages into the state file, so credentials stay out of
Terraform entirely: the Docker Hub token is an organization secret set by hand
(`gh secret set`), and application secrets go the same way (or, later, Azure Key Vault with
workload identity).

The tenant and subscription IDs are identifiers, not credentials: without a federated credential
that matches a repository's subject they give no access. They are organization secrets only so
GitHub masks them in the logs of the public repositories. Their values come from Azure at plan
time and are never written to a file, but they are in the remote state: encrypted at rest by
Azure Storage, readable only with Storage Blob Data Contributor on the state account (the two
members), and locked with a blob lease during every run. A plan shows them as
`(sensitive value)`. The client ID and the Docker Hub namespace are plain organization
variables.

The Azure login needs no secret at all: GitHub issues a short-lived OIDC token per job, and
Azure trusts it through the federated credential.

## Continuous integration

`.github/workflows/terraform.yml` runs on every pull request and every push to `main`:
`terraform fmt -check`, `init -backend=false` and `validate`, the module tests (mock provider),
TFLint with the azurerm ruleset, Checkov (Terraform and workflow policies), and kubeconform, which
holds `cluster/` against the Kubernetes schemas. Of `local/` it lints the scripts and sees that the
programs load, that the compose files fit together and that the broker takes its settings; the run
itself needs the code of seven services and stays on a laptop. The job has
read-only access to the repository and no cloud credentials. Actions are pinned to full commit
SHAs and the providers to the versions in `envs/prod/.terraform.lock.hcl`. What Checkov finds and we
want so is skipped inline, each with its reason: the public repositories in `github.tf`, and what a
small cluster and a small function do without in `cluster.tf` and `functions.tf`. There are no global
skips.

There is no plan job yet. Plan-on-pull-request needs two things first: a separate, read-only
plan identity (Reader on `rso-rg` and `rso-tfstate-rg`, the cluster user role, Storage Blob
Data Contributor on the state container, its own federated credential for this repository) and
a GitHub token for the github provider stored as a secret. Until then a member plans locally
and pastes the summary into the pull request.

### Tool versions

Dependabot proposes new versions of the providers (the lock files), the pinned actions, the images of
`local/compose.yaml` and the two packages of `ansible/requirements.txt`, once a week and one pull
request for each of these. It does not see the tool versions: Terraform (`TERRAFORM_VERSION` in
`terraform.yml`, `required_version` in the `versions.tf` files), TFLint (`TFLINT_VERSION`), the
TFLint azurerm ruleset (`.tflint.hcl`), Checkov (`CHECKOV_VERSION`), kubeconform and actionlint (`KUBECONFORM_IMAGE`, `ACTIONLINT_IMAGE`, the
same images as in the shared service pipeline). Bump them by hand, monthly: look up the latest release
(`gh release view -R hashicorp/terraform`, `-R terraform-linters/tflint`,
`-R terraform-linters/tflint-ruleset-azurerm`, `-R bridgecrewio/checkov`), change the line and
let the pull request's `terraform` check pass. Pull the matching local Docker images
(`hashicorp/terraform:<version>`, `ghcr.io/terraform-linters/tflint:<version>`) at the same
time.

Two files repeat versions that are decided elsewhere and change there first: `local/compose.yaml`
(PostgreSQL from `database`, NATS from `broker`, Mailpit from `identity`) and
`ansible/vars/versions.yml` (Terraform and kubeconform from here, Helm from the shared service
pipeline, Node.js from the services). A pull request for `local/compose.yaml` therefore waits until
the other repository has the version. The next major version of PostgreSQL is not proposed at all: its
data has to be moved with a dump and a restore, so `database` begins.

## Costs

| Item | Cost |
|---|---|
| State storage account and container | well under USD 0.10 a month |
| Managed identity, federated credential, custom role, role assignments, resource lock | free |
| The cluster | by the hour while it is on; the workflow `cluster` of `deployments` turns it off four hours after a start and every night. What stays while it is off: its disks (about USD 2 a month) and perhaps its load balancer and public addresses, to be read from the bill |
| GitHub variables, secrets, team access, environment, ruleset, secret scanning, push protection, Dependabot security updates (public repositories, GitHub Free) | free |
| Running plan and apply | free by themselves, but a plan that refreshes the cluster needs it running (`envs/prod/cluster.tf`) |
| A second node ([Scaling the cluster](#scaling-the-cluster)) | about USD 0.14 an hour, only while the autoscaler keeps it |
| The KEDA add-on | no charge of its own; its Pods take room on the node |
| The monthly budget | free |

The budget only tells, and a day or two late. What keeps the bill small is the cluster being off.

## Next steps

- Point `envs/prod/azure.tf` at the adopted cluster instead of the two data sources. The plan must show
  no change; if it wants to replace the role assignments (the same ID spelled differently), the data
  sources stay.
- The read-only plan identity and plan-on-pull-request.
- The key of the release App in an environment limited to `main` instead of an organization secret. Today a workflow on any
  pushed branch of a service can read it, so everybody who may push there is trusted with `deployments`.
