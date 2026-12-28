# The audit export (repository audit-export): one HTTP function outside the cluster, on the plan Flex
# Consumption. It costs something only while somebody exports, and scales to zero. It holds no data and no
# secret: it reads the log through the public gateway, with the token of the admin who asks.
#
# Terraform makes the empty app. Its code comes from the workflow "function" of deployments.

locals {
  audit_export = {
    name = "chance-audit-export" # also the address: https://<name>.azurewebsites.net

    # The page that may call it, and the gateway behind which it reads: the same address.
    application = "https://chance-ekipa10.denmarkeast.cloudapp.azure.com"

    # Capacity. An export holds its file in memory, so few at once on each instance (the function refuses more than
    # ten), and more instances instead. The subscription may use 15 instances of this size in a region.
    memory_mb    = 2048
    concurrency  = 8
    instances_at = 5
  }
}

# A group of its own: everything of the function goes with it, and nothing in it is near the cluster.
# Not the cluster's region, which has no Flex Consumption. This is the nearest of those that has, and that a policy of the
# subscription allows.
resource "azurerm_resource_group" "functions" {
  name     = "rso-functions-rg"
  location = "norwayeast"
}

# What the app may do in Azure. Made before the app, so its rights are there when it starts.
resource "azurerm_user_assigned_identity" "audit_export" {
  name                = local.audit_export.name
  resource_group_name = azurerm_resource_group.functions.name
  location            = azurerm_resource_group.functions.location
}

# The package of the running version and the host's own notes. No keys: only the identity gets in.
resource "azurerm_storage_account" "functions" {
  #checkov:skip=CKV_AZURE_206: one copy in one region is enough, a deployment makes the package again
  #checkov:skip=CKV_AZURE_33: the host uses no queues
  #checkov:skip=CKV_AZURE_59: the app and GitHub's runners reach it from outside; without keys only the app's identity gets in
  #checkov:skip=CKV2_AZURE_33: a private endpoint costs USD 7 a month and needs a network; there is nothing in it but public code
  #checkov:skip=CKV2_AZURE_38: nothing in it is worth getting back, a deployment makes it again
  #checkov:skip=CKV2_AZURE_1: Azure's own keys are enough for a package of public code

  name                            = "chancefunctions1318"
  resource_group_name             = azurerm_resource_group.functions.name
  location                        = azurerm_resource_group.functions.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  default_to_oauth_authentication = true
  allow_nested_items_to_be_public = false
}

resource "azurerm_storage_container" "audit_export" {
  #checkov:skip=CKV2_AZURE_21: only the app reads it, and it holds public code

  name                  = "audit-export"
  storage_account_id    = azurerm_storage_account.functions.id
  container_access_type = "private"
}

# Owner and not Contributor: the host takes leases and sets their owner.
resource "azurerm_role_assignment" "audit_export_storage" {
  scope                = azurerm_storage_account.functions.id
  role_definition_name = "Storage Blob Data Owner"
  principal_id         = azurerm_user_assigned_identity.audit_export.principal_id
  principal_type       = "ServicePrincipal"
}

# Duration, failures and the number of instances under load. The first 5 GB a month are free; the cap keeps a mistake
# from costing more.
resource "azurerm_log_analytics_workspace" "functions" {
  name                = "rso-functions-logs"
  resource_group_name = azurerm_resource_group.functions.name
  location            = azurerm_resource_group.functions.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  daily_quota_gb      = 0.15
}

resource "azurerm_application_insights" "audit_export" {
  name                         = local.audit_export.name
  resource_group_name          = azurerm_resource_group.functions.name
  location                     = azurerm_resource_group.functions.location
  workspace_id                 = azurerm_log_analytics_workspace.functions.id
  application_type             = "Node.JS"
  retention_in_days            = 30
  daily_data_cap_in_gb         = 0.15
  local_authentication_enabled = false
}

resource "azurerm_role_assignment" "audit_export_metrics" {
  scope                = azurerm_application_insights.audit_export.id
  role_definition_name = "Monitoring Metrics Publisher"
  principal_id         = azurerm_user_assigned_identity.audit_export.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_service_plan" "functions" {
  #checkov:skip=CKV_AZURE_212: scales to zero on purpose, nobody pays for an export nobody asks for
  #checkov:skip=CKV_AZURE_225: an export that fails is asked for again; a second zone would mean instances that always run

  name                = "rso-functions-plan"
  resource_group_name = azurerm_resource_group.functions.name
  location            = azurerm_resource_group.functions.location
  os_type             = "Linux"
  sku_name            = "FC1"
}

resource "azurerm_function_app_flex_consumption" "audit_export" {
  name                = local.audit_export.name
  resource_group_name = azurerm_resource_group.functions.name
  location            = azurerm_resource_group.functions.location
  service_plan_id     = azurerm_service_plan.functions.id

  runtime_name           = "node"
  runtime_version        = "24"
  instance_memory_in_mb  = local.audit_export.memory_mb
  http_concurrency       = local.audit_export.concurrency
  maximum_instance_count = local.audit_export.instances_at

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.functions.primary_blob_endpoint}${azurerm_storage_container.audit_export.name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.audit_export.id

  https_only                                     = true
  webdeploy_publish_basic_authentication_enabled = false # a new version comes with the login of deployments

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.audit_export.id]
  }

  site_config {
    minimum_tls_version                    = "1.2"
    application_insights_connection_string = azurerm_application_insights.audit_export.connection_string

    cors {
      allowed_origins = [local.audit_export.application]
    }
  }

  # None of them is a secret. The other settings of the function keep the defaults of its code.
  app_settings = {
    AUDIT_API_BASE_URL = local.audit_export.application
    # Empty on purpose: the provider adds a connection string here even with an identity, and with that the host
    # does not start (terraform-provider-azurerm #29993). Every plan wants to add it again, since an empty setting never
    # comes back into the state. Not in ignore_changes: the next real update would leave it out, and the string is back.
    AzureWebJobsStorage                       = ""
    AzureWebJobsStorage__accountName          = azurerm_storage_account.functions.name
    AzureWebJobsStorage__credential           = "managedidentity"
    AzureWebJobsStorage__clientId             = azurerm_user_assigned_identity.audit_export.client_id
    APPLICATIONINSIGHTS_AUTHENTICATION_STRING = "ClientId=${azurerm_user_assigned_identity.audit_export.client_id};Authorization=AAD"
  }

  depends_on = [azurerm_role_assignment.audit_export_storage, azurerm_role_assignment.audit_export_metrics]
}
