# NEXT STEP, disabled: adopt the hand-made resource group rso-rg and cluster rso-cluster.
#
# Values read from Azure on 2026-11-04 (az aks show, az aks maintenanceconfiguration list; read
# only). The commented code validates with azurerm 5.12. To turn it on, in its own pull request:
#
#  1. Start the cluster: reading it fetches its user credential, which fails while it is
#     stopped (az aks show -g rso-rg -n rso-cluster --query powerState.code -o tsv must print
#     Running). Every running hour costs credit.
#  2. Uncomment everything below this header.
#  3. Plan and read every line:
#       terraform -chdir=envs/prod plan -out=plan.tfplan
#     Target: "2 to import, 0 to add, 0 to change, 0 to destroy". A "~" line is a value that
#     differs from Azure: write Azure's value here, never accept the change.
#     min_count and max_count below are the decided range (ADR-063), not what the hand-made
#     cluster started with: adopt only after the autoscaler command of the README ("Scaling the
#     cluster") has run, or they show as "~".
#     STOP on "must be replaced", "forces replacement", "-/+" or "destroy" for rso-rg or
#     rso-cluster: that deletes the cluster and everything on it.
#     Look at: both maintenance windows (a missing block here DELETES that window in Azure),
#     node_provisioning_profile (see ignore_changes), and that no storage_profile or
#     load_balancer_profile line shows up.
#     auto_scaler_profile, advanced networking, the load balancer profile and the storage
#     profile are left to Azure. If the plan shows a "~" on one of them, drop that block here or
#     put that exact attribute path into ignore_changes; never accept the change.
#  4. Apply the reviewed plan (an import-only apply writes the state and changes nothing in
#     Azure); the next plan must say "No changes".
#     From then on every plan refreshes the cluster and the provider reads its user credential
#     each time. If that fails while the cluster is stopped (point 1, to be confirmed at the
#     adoption), plan while it runs, or use -refresh=false only for changes that do not touch
#     rso-rg or rso-cluster (such a plan does not see drift).
#  5. Then, in another pull request, point azure.tf at the managed resources:
#     data.azurerm_resource_group.rso becomes azurerm_resource_group.rso, local.rso_cluster_id
#     becomes azurerm_kubernetes_cluster.rso.id, and both data sources go. That plan must show no
#     change; if it wants to replace the role assignment (the same ID spelled differently), keep
#     the data sources.
#
# After the import the state holds the cluster credential (kube_config) in plain text: whoever
# can read the state container can administer the cluster.

# import {
#   to = azurerm_resource_group.rso
#   id = "/subscriptions/${var.subscription_id}/resourceGroups/rso-rg"
# }
#
# import {
#   to = azurerm_kubernetes_cluster.rso
#   id = "/subscriptions/${var.subscription_id}/resourceGroups/rso-rg/providers/Microsoft.ContainerService/managedClusters/rso-cluster"
# }
#
# resource "azurerm_resource_group" "rso" {
#   name     = "rso-rg"
#   location = "denmarkeast"
#
#   lifecycle {
#     prevent_destroy = true
#   }
# }
#
# resource "azurerm_kubernetes_cluster" "rso" {
#   name                = "rso-cluster"
#   location            = azurerm_resource_group.rso.location
#   resource_group_name = azurerm_resource_group.rso.name
#   dns_prefix          = "rso-cluster-dns"                  # forces a new cluster when changed
#   node_resource_group = "MC_rso-rg_rso-cluster_italynorth" # exactly as Azure has it; forces a new cluster when changed
#   sku_tier            = "Free"
#   support_plan        = "KubernetesOfficial"
#
#   # Spelled out: azurerm 5.x defaults may differ from the hand-made cluster.
#   oidc_issuer_enabled               = true # true -> false forces a new cluster
#   workload_identity_enabled         = true
#   role_based_access_control_enabled = true # forces a new cluster when changed
#   local_account_disabled            = false
#   run_command_enabled               = true
#   azure_policy_enabled              = false
#   cost_analysis_enabled             = false
#   image_cleaner_enabled             = true
#   image_cleaner_interval_hours      = 168
#   automatic_upgrade_channel         = "patch"
#   node_os_upgrade_channel           = "NodeImage"
#   # No kubernetes_version: the patch channel moves it and Azure reports it.
#
#   default_node_pool {
#     name                         = "agentpool" # a rename forces a new cluster
#     vm_size                      = "Standard_DS2_v2"
#     auto_scaling_enabled         = true
#     min_count                    = 1 # ADR-063: one node holds the stack; Azure has this once the README's autoscaler command ran
#     max_count                    = 2 # ADR-063: a second node only while Pods are Pending
#     node_count                   = 1 # owned by the autoscaler, see ignore_changes
#     os_disk_type                 = "Managed"
#     os_disk_size_gb              = 128 # a change rotates the nodes
#     max_pods                     = 110 # a change rotates the nodes
#     os_sku                       = "Ubuntu"
#     type                         = "VirtualMachineScaleSets"
#     kubelet_disk_type            = "OS"
#     scale_down_mode              = "Delete"
#     node_public_ip_enabled       = false
#     only_critical_addons_enabled = false
#     # No temporary_name_for_rotation during the import: it is Terraform-only and would turn the
#     # import into an update. It comes with the change that rotates the nodes.
#
#     upgrade_settings {
#       max_surge = "10%"
#     }
#   }
#
#   identity {
#     type = "SystemAssigned"
#   }
#
#   node_provisioning_profile {
#     mode = "Manual" # an "Auto" (node auto-provisioning) cluster cannot be stopped and started
#   }
#
#   # KEDA as the AKS add-on, for the consumers that scale on their backlog (ADR-063). It may be
#   # on only for the scaling demo, so the README's commands switch it and ignore_changes below
#   # keeps a plan from switching it back.
#   workload_autoscaler_profile {
#     keda_enabled = true
#   }
#
#   # Azure has both upgrade windows (aksManagedAutoUpgradeSchedule and
#   # aksManagedNodeOSUpgradeSchedule: weekly, Sunday 00:00 UTC, 8 hours). The provider reads them
#   # into the state, so a block missing here makes the apply DELETE that window. No start_date:
#   # Azure sets it (Optional and Computed in the provider).
#   maintenance_window_auto_upgrade {
#     frequency   = "Weekly"
#     interval    = 1
#     day_of_week = "Sunday"
#     duration    = 8
#     start_time  = "00:00"
#     utc_offset  = "+00:00"
#   }
#
#   maintenance_window_node_os {
#     frequency   = "Weekly"
#     interval    = 1
#     day_of_week = "Sunday"
#     duration    = 8
#     start_time  = "00:00"
#     utc_offset  = "+00:00"
#   }
#
#   network_profile {
#     network_plugin      = "azure"
#     network_plugin_mode = "overlay"
#     network_data_plane  = "azure"
#     load_balancer_sku   = "standard"
#     outbound_type       = "loadBalancer"
#     pod_cidr            = "10.244.0.0/16"
#     service_cidr        = "10.0.0.0/16"
#     dns_service_ip      = "10.0.0.10"
#     ip_versions         = ["IPv4"]
#     # No network_policy: Azure reports "none" (NetworkPolicies are not enforced); choosing an
#     # engine later reimages the nodes or forces a new cluster.
#     # No load_balancer_profile: Azure reports idle timeout and outbound ports as null, and the
#     # provider defaults (30 minutes) would show as an update. Azure's managed outbound IP count
#     # is 1 already.
#   }
#
#   # No storage_profile: azurerm 5.12 never reads it back, so after the import every plan would
#   # show "+ storage_profile" (an in-place cluster update). Azure has the disk, file and snapshot
#   # drivers on and the blob driver off (az aks show).
#
#   lifecycle {
#     prevent_destroy = true
#     ignore_changes = [
#       default_node_pool[0].node_count,                 # the autoscaler changes it
#       node_provisioning_profile[0].default_node_pools, # Azure reports null in Manual mode; the provider default "Auto" would show as "~"
#       workload_autoscaler_profile,                     # KEDA is switched by hand (README), on or off
#     ]
#   }
# }
