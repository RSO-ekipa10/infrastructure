# Azure: the Azure CLI login (az login) of whoever runs Terraform. The subscription comes from
# TF_VAR_subscription_id, never from a file.
provider "azurerm" {
  features {}

  subscription_id = var.subscription_id
  use_cli         = true

  # azurerm 5.x registers no resource providers on its own; registering one is a deliberate
  # step (az provider register) and never a side effect of a plan.
  resource_provider_registrations = "none"
}

# GitHub: the token comes from the GITHUB_TOKEN environment variable, an organization owner's
# token with the admin:org and repo scopes (README.md, "Every session"). Never in a file.
provider "github" {
  owner = var.github_owner
}
