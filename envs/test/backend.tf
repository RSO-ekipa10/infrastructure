# State of the TEST organization: the storage account and container of envs/prod under its own
# key (test.terraform.tfstate), so this configuration never reads or locks prod's state.
# Partial configuration, the names are in backend.hcl (from backend.hcl.example):
#   terraform -chdir=envs/test init -backend-config=backend.hcl
# Entra ID login only (az login); there are no storage account keys or SAS tokens.
terraform {
  backend "azurerm" {
    use_azuread_auth = true
  }
}
