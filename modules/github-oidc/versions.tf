terraform {
  required_version = ">= 1.17, < 2.0"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = ">= 5.0, < 6.0" # a range here; the root configuration pins the minor version
    }
  }
}
