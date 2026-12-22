# User-assigned managed identity for GitHub Actions jobs, logged in with OIDC. There is no client
# secret anywhere (each job gets a short-lived token) and no Entra ID app registration.

locals {
  # The organization uses the immutable, ID-based subject:
  #   gh api repos/<owner>/<repo>/actions/oidc/customization/sub  ->  "use_immutable_subject": true
  # with the prefix "repo:<owner>@<ownerId>/<repo>@<repoId>"; a job with `environment: <env>`
  # appends ":environment:<env>". A renamed, or deleted and re-created, repository of the same
  # name gets a new ID and cannot log in.
  subjects = {
    for name, repo in var.repositories :
    name => "repo:${var.github_owner}@${var.github_owner_id}/${name}@${repo.repository_id}:environment:${repo.environment}"
  }
}

resource "azurerm_user_assigned_identity" "this" {
  name                = var.identity_name
  resource_group_name = var.resource_group_name
  location            = var.location
  tags                = var.tags
}

resource "azurerm_federated_identity_credential" "repo" {
  for_each = var.repositories

  name                      = "github-${each.key}-${each.value.environment}"
  user_assigned_identity_id = azurerm_user_assigned_identity.this.id
  issuer                    = "https://token.actions.githubusercontent.com"
  audience                  = ["api://AzureADTokenExchange"]
  subject                   = local.subjects[each.key]
}

resource "azurerm_role_assignment" "this" {
  for_each = var.role_assignments

  scope                = each.value.scope
  role_definition_name = each.value.role
  role_definition_id   = each.value.role_id
  principal_id         = azurerm_user_assigned_identity.this.principal_id
  # A new identity may not be replicated yet; giving the type skips the directory lookup.
  principal_type = "ServicePrincipal"
}
