# Remote state in Azure Storage, locked with a blob lease. It lives in its own resource group
# (rso-tfstate-rg), so deleting rso-rg can never take the state with it.
# Partial configuration, the names are in backend.hcl (from backend.hcl.example):
#   terraform -chdir=envs/prod init -backend-config=backend.hcl
# Entra ID login only (az login); there are no storage account keys or SAS tokens.
terraform {
  backend "azurerm" {
    use_azuread_auth = true
  }
}
