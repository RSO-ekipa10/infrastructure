config {
  # Also lint the local module through its call in envs/prod.
  call_module_type = "local"
}

plugin "terraform" {
  enabled = true
  preset  = "recommended"
}

# Dependabot cannot see this version: bump it by hand, monthly, with TFLINT_VERSION in
# .github/workflows/terraform.yml (README.md, "Tool versions").
plugin "azurerm" {
  enabled = true
  version = "0.33.0"
  source  = "github.com/terraform-linters/tflint-ruleset-azurerm"
}
