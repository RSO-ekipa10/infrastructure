# GitHub organization settings.
#
# The team creates repositories by hand; Terraform never creates, deletes or archives one, and
# adopts existing settings with import blocks. Credentials (DOCKERHUB_TOKEN, database passwords,
# API keys) stay out, because everything Terraform manages lands in its state. The two
# organization secrets below are identifiers, secrets only so the public deploy logs mask them
# (README.md, "Secrets and identifiers").
#
# First plan: "15 to import, 108 to add, 14 to change, 0 to destroy" (README.md, "First apply").
# The only "~" lines allowed in it are named above github_repository.service.

data "github_organization" "this" {
  name         = var.github_owner
  summary_only = true # only the numeric ID is needed, not the member and repository lists
}

data "github_repository" "deploy" {
  for_each = local.deploy_repositories

  full_name = "${var.github_owner}/${each.key}"
}

# ---------------------------------------------------------------------------------------------
# azure/login values, visible to the deploying repositories only: the client ID as the
# variable vars.AZURE_CLIENT_ID, tenant and subscription as the secrets
# secrets.AZURE_TENANT_ID and secrets.AZURE_SUBSCRIPTION_ID, read from Azure at plan time.

resource "github_actions_organization_variable" "azure_client_id" {
  variable_name           = "AZURE_CLIENT_ID"
  value                   = module.deploy_identity.client_id
  visibility              = "selected"
  selected_repository_ids = [for repo in data.github_repository.deploy : repo.repo_id]
}

locals {
  azure_login_secrets = {
    AZURE_TENANT_ID       = data.azurerm_client_config.current.tenant_id
    AZURE_SUBSCRIPTION_ID = data.azurerm_client_config.current.subscription_id
  }
}

resource "github_actions_organization_secret" "azure_login" {
  for_each = toset(keys(local.azure_login_secrets))

  secret_name = each.key
  value       = local.azure_login_secrets[each.key] # kept in the remote state (README.md, "Secrets and identifiers")
  visibility  = "selected"                          # the repositories are set by the resource below
}

# selected_repository_ids on the secret itself is deprecated in provider 6.13.
resource "github_actions_organization_secret_repositories" "azure_login" {
  for_each = toset(keys(local.azure_login_secrets))

  secret_name             = github_actions_organization_secret.azure_login[each.key].secret_name
  selected_repository_ids = [for repo in data.github_repository.deploy : repo.repo_id]
}

# Docker Hub namespace of the image tags (vars.DOCKERHUB_USERNAME in every pipeline). Its token
# stays the hand-made organization secret DOCKERHUB_TOKEN, outside Terraform.
resource "github_actions_organization_variable" "dockerhub_username" {
  variable_name = "DOCKERHUB_USERNAME"
  value         = var.dockerhub_username
  visibility    = "all"
}

# DOCKERHUB_USERNAME was set by hand before the first pushes (every push to main builds an image
# and needs it), so the apply adopts it; the value and visibility above are the ones set by hand.
import {
  to = github_actions_organization_variable.dockerhub_username
  id = "DOCKERHUB_USERNAME"
}

# AZURE_CLIENT_ID made by hand would make the create fail with "409 Already exists"; then
# uncomment this block so the apply adopts it:
#
# import {
#   to = github_actions_organization_variable.azure_client_id
#   id = "AZURE_CLIENT_ID"
# }
#
# Organization secrets need no import: creating an existing one overwrites it. Once the pipelines
# read the new names, delete by hand any organization VARIABLE AZURE_TENANT_ID or
# AZURE_SUBSCRIPTION_ID and the organization SECRET DOCKERHUB_USERNAME (other objects than the
# ones above, not managed here).

# ---------------------------------------------------------------------------------------------
# Write access for the team devs (both members). A CODEOWNERS entry only counts for someone with
# write access; without it the code-owner rule of a ruleset could never be met. Only the team's
# access to .github is managed, not that repository's settings.

data "github_team" "devs" {
  slug         = "devs"
  summary_only = true # only the ID is needed
}

resource "github_team_repository" "devs" {
  # One entry per service repository; it must exist on GitHub before the plan.
  for_each = toset([
    ".github", "markets", "trading", "market-data", "market-maker", "broker", "observability",
    "tenants", "payments", "audit", "payment-provider", "identity", "gateway", "database", "web", "audit-export",
    "infrastructure",
  ])

  team_id    = data.github_team.devs.id
  repository = each.key
  permission = "push"
}

# ---------------------------------------------------------------------------------------------
# The deploying repositories. The team creates them by hand (gh repo create --public); Terraform
# adopts them with one for_each import and never creates or deletes one. Every value below is
# what GitHub reports for such a repository, except the description and security_and_analysis,
# which this configuration sets.
#
# Allowed "~" lines in the first plan, per repository: description (empty -> "Chance: <name>"),
# archive_on_destroy and ignore_vulnerability_alerts_during_read (Terraform-only, nothing changes
# on GitHub) and security_and_analysis (secret scanning and push protection, disabled -> enabled).
# Any other "~" is drift: write GitHub's value here instead of accepting it.
#
# The federated credentials name each repository by its numeric ID, which
# data.github_repository.deploy reads at plan time: plan only after all of them exist, and never
# delete and re-create one after the apply without planning and applying again.

import {
  for_each = local.deploy_repositories

  to = github_repository.service[each.key]
  id = each.key
}

resource "github_repository" "service" {
  #checkov:skip=CKV_GIT_1: public on purpose (graded code; rulesets and environments need public repositories on GitHub Free)
  for_each = local.deploy_repositories

  name        = each.key
  description = "Chance: ${each.key}"
  visibility  = "public"

  has_issues      = true
  has_projects    = true
  has_wiki        = true # GitHub's default for gh repo create
  has_discussions = false

  allow_merge_commit     = true
  allow_squash_merge     = true
  allow_rebase_merge     = true
  allow_auto_merge       = false
  allow_update_branch    = false
  delete_branch_on_merge = false

  merge_commit_title          = "MERGE_MESSAGE"
  merge_commit_message        = "PR_TITLE"
  squash_merge_commit_title   = "COMMIT_OR_PR_TITLE"
  squash_merge_commit_message = "COMMIT_MESSAGES"

  # Free on public repositories: GitHub alerts on a leaked token and refuses a push that holds
  # one, web edits and clones without our hooks included. No advanced_security block (refused on
  # public repositories). GitHub returns these settings only to a token with admin on the
  # repository; with less, every plan shows a diff here.
  security_and_analysis {
    secret_scanning {
      status = "enabled"
    }
    secret_scanning_push_protection {
      status = "enabled"
    }
  }

  # Second net behind prevent_destroy: a destroy archives the repository (undone by hand) instead
  # of deleting it. To stop managing one, use a removed block with destroy = false.
  archive_on_destroy = true

  lifecycle {
    prevent_destroy = true
  }
}

# Dependabot alerts, which the security updates below need. GitHub usually has them on for a
# public repository; set here so it never depends on that (an idempotent switch).
resource "github_repository_vulnerability_alerts" "service" {
  for_each = local.deploy_repositories

  repository = github_repository.service[each.key].name
  enabled    = true
}

# Dependabot pull requests for dependencies with a known vulnerability; they pass the same
# ruleset as any other pull request.
resource "github_repository_dependabot_security_updates" "service" {
  for_each = local.deploy_repositories

  repository = github_repository.service[each.key].name
  enabled    = true

  depends_on = [github_repository_vulnerability_alerts.service]
}

# Environment production of each repository: deploys only from main, no reviewers, so every
# change on main deploys by itself (ADR-011, ADR-025). Its deployment history is evidence and is
# never deleted. Created here, not imported: the re-created repositories have none.
resource "github_repository_environment" "production" {
  for_each = local.deploy_repositories

  repository          = github_repository.service[each.key].name
  environment         = each.value
  can_admins_bypass   = true
  prevent_self_review = false

  deployment_branch_policy {
    protected_branches     = false
    custom_branch_policies = true
  }

  lifecycle {
    prevent_destroy = true
  }
}

resource "github_repository_environment_deployment_policy" "production_main" {
  for_each = local.deploy_repositories

  repository     = github_repository.service[each.key].name
  environment    = github_repository_environment.production[each.key].environment
  branch_pattern = "main"
}

# Ruleset on the default branch of each repository (rulesets are free on public repositories),
# active from the apply: main changes only through a pull request whose "pipeline / test",
# reported by GitHub Actions, passed (ADR-025). No review is required (team decision
# 2026-12-03), so a pull request merges as soon as its check is green. No bypass actors.

resource "github_repository_ruleset" "service_default_branch" {
  for_each = local.deploy_repositories

  name        = "protect-default-branch"
  repository  = github_repository.service[each.key].name
  target      = "branch"
  enforcement = "active"

  conditions {
    ref_name {
      include = ["~DEFAULT_BRANCH"]
      exclude = []
    }
  }

  rules {
    deletion         = true # the branch cannot be deleted
    non_fast_forward = true # no force pushes

    pull_request {
      required_approving_review_count   = 0
      require_code_owner_review         = false
      dismiss_stale_reviews_on_push     = false
      require_last_push_approval        = false
      required_review_thread_resolution = false
    }

    required_status_checks {
      strict_required_status_checks_policy = false
      do_not_enforce_on_create             = true

      required_check {
        context        = "pipeline / test" # job "test" of the shared pipeline, called from the job "pipeline"
        integration_id = 15368             # the GitHub Actions app (gh api apps/github-actions --jq .id); nothing else can report it
      }
    }
  }

  depends_on = [github_team_repository.devs]
}
