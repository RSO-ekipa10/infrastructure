# GitHub organization settings.
#
# The team creates repositories by hand; Terraform never creates, deletes or archives one, and
# adopts existing settings with import blocks. Credentials (DOCKERHUB_TOKEN, database passwords,
# API keys) stay out, because everything Terraform manages lands in its state. The two
# organization secrets below are identifiers, secrets only so the public deploy logs mask them
# (README.md, "Secrets and identifiers").
#
# First plan: "3 to import, 13 to add, 2 to change, 0 to destroy" (README.md, "First apply").
# The only "~" lines allowed in it are named above the two resources they belong to.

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

# A variable that already exists makes the create fail with "409 Already exists". Then uncomment
# its block so the apply adopts it:
#
# import {
#   to = github_actions_organization_variable.azure_client_id
#   id = "AZURE_CLIENT_ID"
# }
# import {
#   to = github_actions_organization_variable.dockerhub_username
#   id = "DOCKERHUB_USERNAME"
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
  ])

  team_id    = data.github_team.devs.id
  repository = each.key
  permission = "push"
}

# ---------------------------------------------------------------------------------------------
# Repository markets (made by hand on 2026-11-04). Every value is what GitHub reports today,
# except security_and_analysis, which is turned on here. Allowed "~" lines in the first plan:
# archive_on_destroy and ignore_vulnerability_alerts_during_read (Terraform-only, nothing changes
# on GitHub) and security_and_analysis (disabled -> enabled). Any other "~" is drift: write
# GitHub's value here instead of accepting it.

import {
  to = github_repository.markets
  id = "markets"
}

resource "github_repository" "markets" {
  #checkov:skip=CKV_GIT_1: public on purpose (graded code; rulesets and environments need public repositories on GitHub Free)
  name       = "markets"
  visibility = "public"

  has_issues      = true
  has_projects    = true
  has_wiki        = true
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
  # of deleting it. To stop managing it, use a removed block with destroy = false.
  archive_on_destroy = true

  lifecycle {
    prevent_destroy = true
  }
}

# Dependabot pull requests for dependencies with a known vulnerability (alerts are on already);
# they pass the same ruleset as any other pull request.
resource "github_repository_dependabot_security_updates" "markets" {
  repository = github_repository.markets.name
  enabled    = true
}

# Environment production of markets (made by hand): main only, no reviewers, so every change on
# main deploys by itself. Its deployment history is evidence and is never deleted. Allowed "~" in
# the first plan: prevent_self_review (reported only when reviewers exist; the same value is sent).

import {
  to = github_repository_environment.markets_production
  id = "markets:production"
}

resource "github_repository_environment" "markets_production" {
  repository          = github_repository.markets.name
  environment         = "production"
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

import {
  to = github_repository_environment_deployment_policy.markets_production_main
  # repository:environment:policy ID, from
  # gh api repos/RSO-ekipa10/markets/environments/production/deployment-branch-policies
  id = "markets:production:65465026"
}

resource "github_repository_environment_deployment_policy" "markets_production_main" {
  repository     = github_repository.markets.name
  environment    = github_repository_environment.markets_production.environment
  branch_pattern = "main"
}

# Ruleset on the default branch of markets (rulesets are free on public repositories), active
# from the first apply: main changes only through a pull request whose "pipeline / test",
# reported by GitHub Actions, passed. So the first commit of markets is pushed before the first
# apply (README.md, "First apply"). Its CODEOWNERS names .github/ and helm/, so only pipeline and
# chart changes need a code-owner review. No bypass actors.

resource "github_repository_ruleset" "markets_default_branch" {
  name        = "protect-default-branch"
  repository  = github_repository.markets.name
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
      require_code_owner_review         = true
      dismiss_stale_reviews_on_push     = true # a push after the approval of a pipeline or chart change needs a new approval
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

  # The second code owner needs write access before the code-owner rule can be met.
  depends_on = [github_team_repository.devs]
}
