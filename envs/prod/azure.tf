# Azure: the identity the deploy jobs of the service repositories log in as.
#
# rso-rg and rso-cluster were made by hand and are only READ here (data sources); adopting them
# is prepared in imports.tf.

locals {
  # Repository whose deploy job logs in to Azure => GitHub environment of that job.
  # One line per service repository once it has a deploy job (README.md). A listed repository
  # must exist on GitHub before the plan: its secrets are made visible to it by repository ID.
  # audit-export is missing on purpose: an Azure Function deployed on its own, no AKS deploy job.
  deploy_repositories = {
    markets          = "production"
    trading          = "production"
    market-data      = "production"
    market-maker     = "production"
    broker           = "production"
    observability    = "production"
    tenants          = "production"
    payments         = "production"
    audit            = "production"
    payment-provider = "production"
    identity         = "production"
    gateway          = "production"
    database         = "production"
    web              = "production"
  }
}

# Wrong-subscription guard: both members have a subscription called "Azure for Students", each
# with an rso-rg and an rso-cluster. Only the project subscription holds the state storage
# account (a globally unique name, the one in backend.hcl). It sits on the client config because
# its tenant and subscription IDs end up in the GitHub secrets. The lookup lists names only; the
# azurerm_storage_account data source would put the account keys into the state. Needs Reader
# on rso-tfstate-rg (README.md, "Prerequisites").
data "azurerm_client_config" "current" {
  lifecycle {
    postcondition {
      condition     = length(data.azurerm_resources.state_account.resources) == 1
      error_message = "Wrong subscription: rso-tfstate-rg here holds no state storage account rsotfstate1318. Run az account set --subscription <project subscription> and export TF_VAR_subscription_id again (README.md, \"Every session\")."
    }
  }
}

data "azurerm_resources" "state_account" {
  resource_group_name = "rso-tfstate-rg"
  type                = "Microsoft.Storage/storageAccounts"
  name                = "rsotfstate1318"
}

data "azurerm_resource_group" "rso" {
  name = "rso-rg"
}

# The cluster ID from the generic resource list: the azurerm_kubernetes_cluster data source would
# also pull the cluster credential (kube_config) into the state and needs the cluster running.
data "azurerm_resources" "rso_cluster" {
  resource_group_name = data.azurerm_resource_group.rso.name
  type                = "Microsoft.ContainerService/managedClusters"
  name                = "rso-cluster"

  lifecycle {
    postcondition {
      condition     = length(self.resources) == 1
      error_message = "Expected exactly one AKS cluster rso-cluster in rso-rg."
    }
  }
}

locals {
  rso_cluster_id = one(data.azurerm_resources.rso_cluster.resources[*].id)
}

module "deploy_identity" {
  source = "../../modules/github-oidc"

  identity_name       = "rso-github-deploy"
  resource_group_name = data.azurerm_resource_group.rso.name
  location            = data.azurerm_resource_group.rso.location
  github_owner        = var.github_owner
  github_owner_id     = tonumber(data.github_organization.this.id)

  repositories = {
    for name, environment in local.deploy_repositories : name => {
      repository_id = data.github_repository.deploy[name].repo_id
      environment   = environment
    }
  }

  role_assignments = {
    # Enough to fetch a kubeconfig and run Helm. Without Entra ID integration and with local
    # accounts on, this role hands out the admin kubeconfig, so it is cluster admin in effect.
    # Accepted for now (team decision C, 2026-11-04), revisited after milestone M2; least
    # privilege needs Entra ID integration with Azure RBAC for Kubernetes.
    aks_cluster_user = {
      scope = local.rso_cluster_id
      role  = "Azure Kubernetes Service Cluster User Role"
    }
  }

  tags = {
    project    = "chance"
    managed-by = "terraform"
  }
}
