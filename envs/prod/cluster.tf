# The cluster and its resource group, made by hand and adopted (imports.tf). Every value is Azure's
# own, so a "~" on either of them in a plan is a change somebody made elsewhere. STOP on "must be
# replaced", "forces replacement", "-/+" or "destroy": that deletes the cluster and all that is on it.
#
# Each plan refreshes the cluster, and the provider reads its user credential for that, which Azure
# gives only while the cluster runs. While it is stopped: -refresh=false, for changes that touch
# neither of the two (such a plan sees no drift).
#
# The state holds that credential (kube_config) in plain text: whoever can read the state container
# can administer the cluster.

resource "azurerm_resource_group" "rso" {
  name     = "rso-rg"
  location = "denmarkeast"

  lifecycle {
    prevent_destroy = true
  }
}

resource "azurerm_kubernetes_cluster" "rso" {
  #checkov:skip=CKV_AZURE_4: logs belong into Loki inside the cluster; Azure Monitor is paid by the gigabyte
  #checkov:skip=CKV_AZURE_6: our own addresses change and the runners of GitHub need the API; it still takes a credential
  #checkov:skip=CKV_AZURE_115: a private API would shut out GitHub's runners and us, and means a new cluster
  #checkov:skip=CKV_AZURE_116: the policy add-on reserves room that one small node does not have; the charts are checked in their pipelines
  #checkov:skip=CKV_AZURE_117: Azure encrypts the disks with its own keys, which is enough for test data
  #checkov:skip=CKV_AZURE_141: without Entra integration the local account is the only way in
  #checkov:skip=CKV_AZURE_170: the paid tier costs USD 73 a month for an uptime promise, and the cluster is off most of the time
  #checkov:skip=CKV_AZURE_172: there is no Secrets Store driver; the Secrets come from the workflow of deployments
  #checkov:skip=CKV_AZURE_226: this size has room for 86 GiB of ephemeral disk, less than the 128 the nodes have
  #checkov:skip=CKV_AZURE_227: encryption at the host needs new nodes; test data only
  #checkov:skip=CKV_AZURE_232: one pool with one node, so the services run beside the system Pods

  name                = "rso-cluster"
  location            = azurerm_resource_group.rso.location
  resource_group_name = azurerm_resource_group.rso.name
  dns_prefix          = "rso-cluster-dns"                  # forces a new cluster when changed
  node_resource_group = "MC_rso-rg_rso-cluster_italynorth" # exactly as Azure has it; forces a new cluster when changed
  sku_tier            = "Free"
  support_plan        = "KubernetesOfficial"

  # Spelled out: azurerm 5.x defaults may differ from the hand-made cluster.
  oidc_issuer_enabled               = true  # true -> false forces a new cluster
  workload_identity_enabled         = false # no Pod logs in to Azure; its webhook reserved 200m of the processor
  role_based_access_control_enabled = true  # forces a new cluster when changed
  local_account_disabled            = false
  run_command_enabled               = true
  azure_policy_enabled              = false
  cost_analysis_enabled             = false
  image_cleaner_enabled             = false # the kubelet clears old images when the disk fills up; reserved 100m
  image_cleaner_interval_hours      = 168
  automatic_upgrade_channel         = "patch"
  node_os_upgrade_channel           = "NodeImage"
  # No kubernetes_version: the patch channel moves it and Azure reports it.

  default_node_pool {
    name                         = "agentpool" # a rename forces a new cluster
    vm_size                      = "Standard_DS2_v2"
    auto_scaling_enabled         = true
    min_count                    = 1 # ADR-063
    max_count                    = 2 # ADR-063; the quota of 4 vCPU allows no more
    node_count                   = 1 # owned by the autoscaler, see ignore_changes
    os_disk_type                 = "Managed"
    os_disk_size_gb              = 128 # a change rotates the nodes
    max_pods                     = 110 # a change rotates the nodes
    os_sku                       = "Ubuntu"
    type                         = "VirtualMachineScaleSets"
    kubelet_disk_type            = "OS"
    scale_down_mode              = "Delete"
    node_public_ip_enabled       = false
    only_critical_addons_enabled = false
    # No temporary_name_for_rotation during the import: it is Terraform-only and would turn the
    # import into an update. It comes with the change that rotates the nodes.

    upgrade_settings {
      max_surge = "10%"
    }
  }

  # Without the second line another node stays for good, since every node carries some system Pod.
  # The rest is Azure's default.
  auto_scaler_profile {
    skip_nodes_with_local_storage = false
    skip_nodes_with_system_pods   = false
  }

  identity {
    type = "SystemAssigned"
  }

  node_provisioning_profile {
    mode = "Manual" # an "Auto" (node auto-provisioning) cluster cannot be stopped and started
  }

  # Azure has both upgrade windows (aksManagedAutoUpgradeSchedule and
  # aksManagedNodeOSUpgradeSchedule: weekly, Sunday 00:00 UTC, 8 hours). The provider reads them
  # into the state, so a block missing here makes the apply DELETE that window. No start_date:
  # Azure sets it (Optional and Computed in the provider).
  maintenance_window_auto_upgrade {
    frequency   = "Weekly"
    interval    = 1
    day_of_week = "Sunday"
    duration    = 8
    start_time  = "00:00"
    utc_offset  = "+00:00"
  }

  maintenance_window_node_os {
    frequency   = "Weekly"
    interval    = 1
    day_of_week = "Sunday"
    duration    = 8
    start_time  = "00:00"
    utc_offset  = "+00:00"
  }

  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_data_plane  = "cilium"
    network_policy      = "cilium" # Azure refuses the Cilium data plane without it
    load_balancer_sku   = "standard"
    outbound_type       = "loadBalancer"
    pod_cidr            = "10.244.0.0/16"
    service_cidr        = "10.0.0.0/16"
    dns_service_ip      = "10.0.0.10"
    ip_versions         = ["IPv4"]
    # No load_balancer_profile: Azure reports idle timeout and outbound ports as null, and the
    # provider defaults (30 minutes) would show as an update. Azure's managed outbound IP count
    # is 1 already.
  }

  # No storage_profile: azurerm 5.12 never reads it back, so after the import every plan would
  # show "+ storage_profile" (an in-place cluster update). Azure has the disk, file and snapshot
  # drivers on and the blob driver off (az aks show).

  lifecycle {
    prevent_destroy = true
    ignore_changes = [
      default_node_pool[0].node_count,                 # the autoscaler changes it
      node_provisioning_profile[0].default_node_pools, # Azure reports null in Manual mode; the provider default "Auto" would show as "~"
      workload_autoscaler_profile,                     # KEDA may be on only for a demo and is switched by hand (README)
    ]
  }
}
