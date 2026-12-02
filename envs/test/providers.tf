# Azure: the Azure CLI login (az login) of whoever runs Terraform, in the same subscription as
# envs/prod; the subscription comes from TF_VAR_subscription_id.
provider "azurerm" {
  features {}

  subscription_id = var.subscription_id
  use_cli         = true

  # As in envs/prod: a plan never registers a resource provider.
  resource_provider_registrations = "none"
}

# GitHub: only the TEST organization (var.github_owner refuses RSO-ekipa10). Token from
# GITHUB_TOKEN, of an owner of the test organization with admin:org and repo. Never in a file.
provider "github" {
  owner = var.github_owner
}
