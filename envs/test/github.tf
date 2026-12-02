# GitHub settings of the TEST organization (var.github_owner, tmp-tmppp).
#
# What envs/prod writes into RSO-ekipa10, adapted to the repositories create_test_repos.sh makes
# (README.md, "Test organization"). Terraform never creates, deletes or archives a repository.
# Owned elsewhere, never here:
#   - each repository's environment production and its branch policy main: the script creates
#     them and keeps them on every run;
#   - the organization variables DOCKERHUB_USERNAME and PUBLIC_HOST and the secrets ACME_EMAIL,
#     DOCKERHUB_TOKEN and <SERVICE>_ENV: set by hand with gh (the script prints the commands);
#     credentials never go into a state.
#
# First plan: "14 to import, 83 to add, 14 to change, 0 to destroy" with two members in
# devs_members (README.md, "Test organization"). The only "~" lines allowed in it are named above
# github_repository.service.

data "github_organization" "this" {
  name         = var.github_owner
  summary_only = true # only the numeric ID is needed
}

data "github_repository" "deploy" {
  for_each = local.deploy_repositories

  full_name = "${var.github_owner}/${each.key}"
}

# ---------------------------------------------------------------------------------------------
# azure/login values for the deploying repositories, under the names envs/prod uses, so the
# shared pipeline stays the same. The client ID is the test identity's; tenant and subscription
# are prod's.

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

resource "github_actions_organization_secret_repositories" "azure_login" {
  for_each = toset(keys(local.azure_login_secrets))

  secret_name             = github_actions_organization_secret.azure_login[each.key].secret_name
  selected_repository_ids = [for repo in data.github_repository.deploy : repo.repo_id]
}

# An AZURE_CLIENT_ID made by hand in the test organization makes the create fail with
# "409 Already exists". Then uncomment this block so the apply adopts it:
#
# import {
#   to = github_actions_organization_variable.azure_client_id
#   id = "AZURE_CLIENT_ID"
# }

# ---------------------------------------------------------------------------------------------
# Team devs. A new organization has no teams, so here Terraform CREATES it (in RSO-ekipa10 it was
# made by hand and envs/prod only reads it). Both members are maintainers: GitHub makes the
# creator of a team its maintainer anyway, so the role never flips, and either can manage the
# team. A member who is not in the organization yet gets an invitation and stays "pending" until
# accepting it.

resource "github_team" "devs" {
  name        = "devs"
  description = "Chance team: write access to the project repositories"
  privacy     = "closed" # visible to organization members, GitHub's default for a new team
}

resource "github_team_membership" "devs" {
  for_each = toset(var.devs_members)

  team_id  = github_team.devs.id
  username = each.key
  role     = "maintainer"
}

locals {
  # envs/prod's repositories plus infrastructure, which create_test_repos.sh makes in the test
  # organization (it does not exist in RSO-ekipa10 yet).
  team_repositories = setunion(keys(local.deploy_repositories), [".github", "audit-export", "infrastructure"])
}

# Write access, so both members count as code owners (CODEOWNERS names them by user name).
resource "github_team_repository" "devs" {
  for_each = local.team_repositories

  team_id    = github_team.devs.id
  repository = each.key
  permission = "push"
}

# ---------------------------------------------------------------------------------------------
# The service repositories made by create_test_repos.sh, adopted like markets in envs/prod but all
# fourteen in one block, since the script gives each the same settings. Every value is what the
# script produces (GitHub's defaults, wiki off, its description), except security_and_analysis,
# which is turned on here.
#
# Allowed "~" lines in the first plan, per repository: archive_on_destroy and
# ignore_vulnerability_alerts_during_read (Terraform-only, nothing changes on GitHub) and
# security_and_analysis (secret scanning and push protection, when they are off). Any other "~"
# is drift: write GitHub's value here instead of accepting it.

import {
  for_each = local.deploy_repositories

  to = github_repository.service[each.key]
  id = each.key
}

resource "github_repository" "service" {
  #checkov:skip=CKV_GIT_1: public on purpose (graded code; rulesets and environments need public repositories on GitHub Free)
  for_each = local.deploy_repositories

  name        = each.key
  description = "Chance: ${each.key} (test organization)" # the exact text create_test_repos.sh sets
  visibility  = "public"

  has_issues      = true
  has_projects    = true
  has_wiki        = false # the script passes --disable-wiki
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

  # Free on public repositories; GitHub returns it only to a token with admin on the repository.
  security_and_analysis {
    secret_scanning {
      status = "enabled"
    }
    secret_scanning_push_protection {
      status = "enabled"
    }
  }

  # Second net as in envs/prod: a destroy archives instead of deleting. To stop managing these
  # repositories, use a removed block with destroy = false (README.md, "Test organization",
  # moving to RSO-ekipa10), never terraform destroy with this block in place.
  archive_on_destroy = true

  lifecycle {
    prevent_destroy = true
  }
}

# Dependabot alerts, which the security updates below need. GitHub turns them on by default, but
# a new organization is not checked, so they are set here (an idempotent switch).
resource "github_repository_vulnerability_alerts" "service" {
  for_each = local.deploy_repositories

  repository = github_repository.service[each.key].name
  enabled    = true
}

resource "github_repository_dependabot_security_updates" "service" {
  for_each = local.deploy_repositories

  repository = github_repository.service[each.key].name
  enabled    = true

  depends_on = [github_repository_vulnerability_alerts.service]
}

# envs/prod's markets ruleset on the default branch of every service repository. With
# ruleset_enforcement = "active" (the default) main changes only through a pull request whose
# "pipeline / test", reported by GitHub Actions, passed; so the script pushes main before the
# first apply. Code-owner review for the paths in each CODEOWNERS file. No bypass actors.

resource "github_repository_ruleset" "service_default_branch" {
  for_each = local.deploy_repositories

  name        = "protect-default-branch"
  repository  = github_repository.service[each.key].name
  target      = "branch"
  enforcement = var.ruleset_enforcement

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
      dismiss_stale_reviews_on_push     = true
      require_last_push_approval        = false
      required_review_thread_resolution = false
    }

    required_status_checks {
      strict_required_status_checks_policy = false
      do_not_enforce_on_create             = true

      required_check {
        context        = "pipeline / test" # job "test" of the shared pipeline, called from the job "pipeline"
        integration_id = 15368             # the GitHub Actions app (gh api apps/github-actions --jq .id)
      }
    }
  }

  # Both code owners need write access before the code-owner rule can be met.
  depends_on = [github_team_repository.devs, github_team_membership.devs]
}
