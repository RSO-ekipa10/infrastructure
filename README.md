# infrastructure

Terraform for **Chance**. One root configuration (`envs/prod`) manages two things:

1. **Azure**: the identity that the GitHub Actions deploy jobs log in as (OIDC, no stored
   secret) and its role on the AKS cluster.
2. **GitHub organization settings** (`RSO-ekipa10`): the Actions variables and secrets for the
   Azure login, the team's write access to the repositories, and the settings, `production`
   environment and branch ruleset of the service repositories.
   Settings change through reviewed pull requests instead of clicks on settings pages.

A second root configuration, `envs/test`, does the same for the test organization `tmp-tmppp`,
with its own state and its own deploy identity ([Test organization](#test-organization-tmp-tmppp)).

## What is managed, and what deliberately is not

| Managed here | Where |
|---|---|
| User-assigned managed identity `rso-github-deploy` in `rso-rg`, with one federated credential per deploying repository | `modules/github-oidc`, `envs/prod/azure.tf` |
| Role "Azure Kubernetes Service Cluster User Role" on `rso-cluster` for that identity | `envs/prod/azure.tf` |
| Organization variables `AZURE_CLIENT_ID` (visible to the deploying repositories) and `DOCKERHUB_USERNAME` (visible to all repositories) | `envs/prod/github.tf` |
| Organization secrets `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` (identifiers, visible to the deploying repositories; see [Secrets](#secrets-and-identifiers)) | `envs/prod/github.tf` |
| Write access ("push") of the team `devs` (both members) to `.github` and `markets` | `envs/prod/github.tf` |
| Repository `markets`: its settings (adopted with an `import` block) with secret scanning and push protection on, Dependabot security updates, its `production` environment with the deployment branch policy `main` (adopted), and a ruleset on its default branch | `envs/prod/github.tf` |

| Not managed here | Why |
|---|---|
| Resource group `rso-rg` and cluster `rso-cluster` | Made by hand and only read for now. Adopting them is prepared in `envs/prod/imports.tf`. |
| Starting and stopping the cluster | `az aks start` / `az aks stop`. Terraform has no power-state setting, so a stopped cluster is no drift. |
| The state storage (`rso-tfstate-rg`) | Made once by hand (bootstrap below) and protected by a `CanNotDelete` lock, so nothing in `envs/prod` can delete its own state. |
| Creating, deleting or archiving repositories | The team creates repositories by hand. Adopted repositories have `prevent_destroy` and, as a second net, `archive_on_destroy`. |
| The settings of the `.github` repository | Not adopted, only the team's access to it. Its security settings are turned on by hand ([First apply](#first-apply), point 8). |
| Credentials (`DOCKERHUB_TOKEN`, database passwords, ...) | See [Secrets](#secrets-and-identifiers). |
| Two-factor authentication for the organization | The API cannot change it; turned on by hand. |
| Kubernetes objects | Helm, from each service's pipeline. |

The ruleset on `markets` is active from the first apply. It requires a pull request whose check
`pipeline / test` passed (reported by the GitHub Actions app; nothing else can report it),
blocks force pushes and deleting the default branch, and requires a code-owner review. The
CODEOWNERS file of `markets` names `.github/` and `helm/`, so only pipeline and chart changes
need that review. A code owner counts only with write access, which the team `devs` gives both
members.

**From the first apply on, every pull request to `main` of `markets` needs a green
`pipeline / test`.** The first M1 pull request must pass already: a committed lock file,
passing tests and a chart that lints.

## Layout

```
envs/prod/            root configuration for RSO-ekipa10 (prod is the only environment in Azure)
  versions.tf         Terraform and provider versions
  backend.tf          remote state in Azure Storage (partial configuration)
  backend.hcl.example copy to backend.hcl and set the storage account name
  providers.tf        azurerm (Azure CLI login) and github (GITHUB_TOKEN)
  variables.tf        subscription_id, dockerhub_username, github_owner
  azure.tf            the deploy identity, its cluster role, the subscription guard
  github.tf           organization variables and secrets, team access, markets settings,
                      environment, ruleset
  imports.tf          disabled next step: adopt rso-rg and rso-cluster
  outputs.tf          client ID, principal ID, expected OIDC subjects
envs/test/            the same for the test organization tmp-tmppp: own state key, own identity,
                      reads rso-rg and rso-cluster only (see Test organization)
modules/github-oidc/  reusable: identity, one federated credential per repository, roles
  tests/              terraform test with a mock provider (plan only, no Azure access)
.tflint.hcl           TFLint with the azurerm ruleset
```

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

Terraform 1.17.x, Azure CLI, GitHub CLI.

Your Azure account needs Owner on the subscription, or at least on `rso-rg` (Contributor plus
User Access Administrator or Role Based Access Control Administrator works too): Terraform
creates a managed identity with federated credentials (Contributor-level rights) and a role
assignment on the cluster (role-assignment rights). User Access Administrator alone fails at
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

1. The pipeline side is ready: the shared workflow in `.github` (on `main`) and the caller in
   `markets` read `secrets.AZURE_TENANT_ID`, `secrets.AZURE_SUBSCRIPTION_ID`,
   `vars.AZURE_CLIENT_ID`, `vars.DOCKERHUB_USERNAME` and `secrets.DOCKERHUB_TOKEN`.
2. The state storage exists (bootstrap above).
3. The first commit of `markets` is on `main` (at least `.github/workflows/ci-cd.yml`,
   `.github/CODEOWNERS`, `.github/dependabot.yml`) before the ruleset exists. After the apply
   `main` takes changes only through pull requests with a green `pipeline / test`.
4. Set up the session (above) and plan:
   `terraform -chdir=envs/prod plan -out=plan.tfplan`
5. The plan must say **`3 to import, 13 to add, 2 to change, 0 to destroy`**:
   - import: `github_repository.markets`, `github_repository_environment.markets_production`,
     `github_repository_environment_deployment_policy.markets_production_main`;
   - add, Azure: the identity, its federated credential for `markets`, its role on the cluster
     (`module.deploy_identity...`);
   - add, GitHub: the variables `AZURE_CLIENT_ID` and `DOCKERHUB_USERNAME`, the secrets
     `AZURE_TENANT_ID` and `AZURE_SUBSCRIPTION_ID` with their repository access (2 + 2), the
     team access to `markets` and `.github` (2), Dependabot security updates for `markets`,
     the ruleset;
   - change: `github_repository.markets` with exactly `archive_on_destroy` and
     `ignore_vulnerability_alerts_during_read` (Terraform-only values) and
     `security_and_analysis` (secret scanning and push protection turned on), and
     `github_repository_environment.markets_production` with exactly `prevent_self_review`
     (Terraform-only; the same value is sent back). Any other `~` line is drift: write GitHub's
     value into `github.tf` instead of accepting it.
6. Review and apply as in the routine below.
7. Check the result (names and statuses only):
   ```bash
   gh api repos/RSO-ekipa10/markets/codeowners/errors              # expect "errors": []
   gh api repos/RSO-ekipa10/markets --jq .security_and_analysis    # secret scanning and push protection "enabled"
   gh api orgs/RSO-ekipa10/actions/secrets --jq '.secrets[].name'
   gh api repos/RSO-ekipa10/markets/rulesets --jq '.[] | [.name, .enforcement] | @tsv'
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

## Adding the next service repository

1. Create the repository by hand (public) with its `production` environment limited to `main`.
2. Push its first commit to `main` (at least `.github/workflows/ci-cd.yml` and
   `.github/CODEOWNERS`) before any ruleset exists for it.
3. Add a line to `local.deploy_repositories` in `envs/prod/azure.tf`:
   ```hcl
   deploy_repositories = {
     markets = "production"
     wallet  = "production"
   }
   ```
   The plan adds one federated credential and adds the repository to the visibility of
   `AZURE_CLIENT_ID` and both `AZURE_*` secrets.
4. Add its name to `github_team_repository.devs` in `envs/prod/github.tf`, so both members can
   be its code owners.
5. Optionally adopt its settings, environment and ruleset like `markets` in `github.tf`
   (`import` blocks; `gh api repos/RSO-ekipa10/<repo>/environments/production/deployment-branch-policies`
   lists the policy ID; copy the `#checkov:skip=CKV_GIT_1` line into its repository block). Its
   ruleset is active from its apply, so its pipeline must pass from then on.
6. After the apply `gh api repos/RSO-ekipa10/<repo>/codeowners/errors` must show `"errors": []`.

One identity holds at most 20 federated credentials; the module checks it.

## Test organization (tmp-tmppp)

`tmp-tmppp` is the team's test organization: a copy of the project's public repositories with
the same shared pipeline (`tmp-tmppp/.github`), for trying pipeline and settings changes away
from RSO-ekipa10. `envs/test` is a second root configuration that gives it what `envs/prod`
gives RSO-ekipa10. Its state has its own key (`test.terraform.tfstate`, same storage account and
container), so it never reads, locks or changes the state or the objects of `envs/prod`.

| | `envs/prod` (RSO-ekipa10) | `envs/test` (tmp-tmppp) |
|---|---|---|
| State key | `prod.terraform.tfstate` | `test.terraform.tfstate` |
| Deploy identity | `rso-github-deploy` | `rso-github-deploy-test`, one federated credential for each of the same 14 repositories in tmp-tmppp (environment `production`) |
| Role on `rso-cluster` | Cluster User | the same |
| `rso-rg`, `rso-cluster` | read; adoption prepared in `imports.tf` | read only, never imported: one object, one state |
| `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID` | written | written: the test identity's client ID, the same tenant and subscription |
| `DOCKERHUB_USERNAME` | written by Terraform | set by hand, like `PUBLIC_HOST`, `ACME_EMAIL` and the secrets (the repository script prints the commands) |
| Team `devs` | made by hand, read | created by Terraform with both members (`TF_VAR_devs_members`) as maintainers; write access to prod's 16 repositories plus `infrastructure` |
| Repository settings | `markets` adopted | all 14 service repositories adopted with one `for_each` import: wiki off and the description the script sets |
| Environment `production` and its policy `main` | adopted for `markets` | owned by the repository script, not by Terraform (one owner per object) |
| Ruleset on the default branch | `markets` | all 14 service repositories; enforcement from `ruleset_enforcement` (default `active`) |
| Dependabot alerts | GitHub's default | turned on (`github_repository_vulnerability_alerts`), because the security updates need them |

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
   list` prints nothing before the first apply and only test addresses later; an address such as
   `github_repository.markets` or `github_actions_organization_variable.dockerhub_username` means
   the backend points at prod: stop, fix `backend.hcl` and run `init -reconfigure`.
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
prod: about USD 0.14 an hour per DS2_v2 node with at least two nodes (autoscaler 2 to 5), so at
least about USD 0.28 an hour, plus disk, IP and load balancer (ADR-039, Sweden Central list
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
TFLint with the azurerm ruleset, and Checkov (Terraform and workflow policies). The job has
read-only access to the repository and no cloud credentials. Actions are pinned to full commit
SHAs and the providers to the versions in `envs/prod/.terraform.lock.hcl`. Checkov's one
expected finding, `CKV_GIT_1` (the repository is public), is skipped inline on that repository
with its reason; there are no global skips.

There is no plan job yet. Plan-on-pull-request needs two things first: a separate, read-only
plan identity (Reader on `rso-rg` and `rso-tfstate-rg`, the cluster user role, Storage Blob
Data Contributor on the state container, its own federated credential for this repository) and
a GitHub token for the github provider stored as a secret. Until then a member plans locally
and pastes the summary into the pull request.

### Tool versions

Dependabot can move only the providers (the lock file) and the pinned actions. It does not see
the tool versions: Terraform (`TERRAFORM_VERSION` in `terraform.yml`, `required_version` in the
`versions.tf` files), TFLint (`TFLINT_VERSION`), the TFLint azurerm ruleset (`.tflint.hcl`) and
Checkov (`CHECKOV_VERSION`). Bump them by hand, monthly: look up the latest release
(`gh release view -R hashicorp/terraform`, `-R terraform-linters/tflint`,
`-R terraform-linters/tflint-ruleset-azurerm`, `-R bridgecrewio/checkov`), change the line and
let the pull request's `terraform` check pass. Pull the matching local Docker images
(`hashicorp/terraform:<version>`, `ghcr.io/terraform-linters/tflint:<version>`) at the same
time.

## Costs

| Item | Cost |
|---|---|
| State storage account and container | well under USD 0.10 a month |
| Managed identity, federated credential, role assignments, resource lock | free |
| GitHub variables, secrets, team access, environment, ruleset, secret scanning, push protection, Dependabot security updates (public repositories, GitHub Free) | free |
| Running plan and apply | free; until the cluster is adopted the plan reads only the cluster's ID, which works while it is stopped |

## Next steps

- Adopt `rso-rg` and `rso-cluster` (`envs/prod/imports.tf`, needs the cluster running). After
  that every plan refreshes the cluster, and the provider reads its user credential on each
  refresh. If that read fails while the cluster is stopped (imports.tf point 1, to be confirmed
  at the adoption), plan while it runs, or use `-refresh=false` only for changes that do not
  touch `rso-rg` or `rso-cluster`; such a plan does not see drift. After the adoption the state
  holds the cluster credential, so only the two members may read it.
- A monthly budget alert on `rso-rg`.
- The read-only plan identity and plan-on-pull-request.
- Once this repository exists on GitHub: add it to `github_team_repository.devs` and give it a
  ruleset.
