terraform {
  required_version = ">= 1.17, < 2.0"

  # Same provider versions as envs/prod; keep the two lock files equal.
  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 5.12"
    }
    github = {
      source  = "integrations/github"
      version = "~> 6.13"
    }
  }
}
