# Azure: the identity the jobs of the repository deployments log in as. Argo CD in the cluster brings
# in new versions of the services by itself, so no service repository logs in to Azure.
#
# rso-rg and rso-cluster are managed in cluster.tf; here they are only read (data sources).

locals {
  # Repository whose jobs log in to Azure => GitHub environment of those jobs. It must exist on
  # GitHub before the plan: its secrets are made visible to it by repository ID.
  deploy_repositories = {
    deployments = "production"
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

# No built-in role covers just this: the next bigger one, Azure Kubernetes Service Contributor Role,
# may also change and delete the cluster. Reading the power state comes with the cluster user role.
# The name has to be unique in the whole directory, not only in this subscription.
resource "azurerm_role_definition" "cluster_power" {
  name        = "RSO-ekipa10 cluster start and stop"
  scope       = data.azurerm_resource_group.rso.id
  description = "Start and stop the clusters of rso-rg, nothing else."

  permissions {
    actions = [
      "Microsoft.ContainerService/managedClusters/start/action",
      "Microsoft.ContainerService/managedClusters/stop/action",
    ]
  }

  assignable_scopes = [data.azurerm_resource_group.rso.id]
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
    # Enough to fetch a kubeconfig. Without Entra ID integration and with local accounts on, this
    # role hands out the admin kubeconfig, so it is cluster admin in effect.
    # Accepted for now (team decision C, 2026-11-04), revisited after milestone M2; least
    # privilege needs Entra ID integration with Azure RBAC for Kubernetes.
    aks_cluster_user = {
      scope = local.rso_cluster_id
      role  = "Azure Kubernetes Service Cluster User Role"
    }
    aks_power = {
      scope   = local.rso_cluster_id
      role_id = azurerm_role_definition.cluster_power.role_definition_resource_id
    }
    # Brings new code to this one function app and may change its settings; no other app, no storage.
    audit_export = {
      scope = azurerm_function_app_flex_consumption.audit_export.id
      role  = "Website Contributor"
    }
  }

  tags = {
    project    = "chance"
    managed-by = "terraform"
  }
}
