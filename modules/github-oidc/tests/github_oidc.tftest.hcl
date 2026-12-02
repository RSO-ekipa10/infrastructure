# Plan-only runs against a mock provider: nothing is created in Azure and no login is needed.
#   terraform init -backend=false && terraform test

mock_provider "azurerm" {}

variables {
  identity_name       = "test-identity"
  resource_group_name = "test-rg"
  location            = "denmarkeast"
  github_owner        = "RSO-ekipa10"
  github_owner_id     = 111
  repositories = {
    markets = {
      repository_id = 222
      environment   = "production"
    }
  }
}

run "credential_uses_the_id_based_subject" {
  command = plan

  assert {
    condition     = azurerm_federated_identity_credential.repo["markets"].subject == "repo:RSO-ekipa10@111/markets@222:environment:production"
    error_message = "Subject must be the immutable ID-based form ending with the environment."
  }

  assert {
    condition     = azurerm_federated_identity_credential.repo["markets"].issuer == "https://token.actions.githubusercontent.com"
    error_message = "Issuer must be GitHub Actions."
  }

  assert {
    condition     = azurerm_federated_identity_credential.repo["markets"].name == "github-markets-production"
    error_message = "Credential name must hold the repository and the environment."
  }
}

run "assigns_no_role_by_default" {
  command = plan

  assert {
    condition     = length(azurerm_role_assignment.this) == 0
    error_message = "No role may be assigned unless one is requested."
  }
}

run "refuses_more_than_20_repositories" {
  command = plan

  variables {
    repositories = {
      for i in range(21) : "repo${i}" => {
        repository_id = i + 1
        environment   = "production"
      }
    }
  }

  expect_failures = [var.repositories]
}

run "refuses_an_empty_environment" {
  command = plan

  variables {
    repositories = {
      markets = {
        repository_id = 222
        environment   = " "
      }
    }
  }

  expect_failures = [var.repositories]
}
