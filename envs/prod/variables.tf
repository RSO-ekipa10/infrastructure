variable "subscription_id" {
  type        = string
  description = "Azure subscription ID of the project (an identifier, not a secret). Set it each session after az account set: export TF_VAR_subscription_id=\"$(az account show --query id -o tsv)\" (README.md, \"Every session\")."

  validation {
    condition     = can(regex("^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$", var.subscription_id))
    error_message = "subscription_id must be a GUID, as az account show prints it."
  }
}

variable "dockerhub_username" {
  type        = string
  description = "Docker Hub namespace the pipelines push images to (not a secret). No default: export TF_VAR_dockerhub_username=<namespace> each session."

  validation {
    condition     = can(regex("^[a-z0-9]{4,30}$", var.dockerhub_username))
    error_message = "dockerhub_username must be a Docker Hub namespace of 4 to 30 lowercase letters and digits, without a slash."
  }
}

variable "release_app_client_id" {
  type        = string
  description = "Client ID of the GitHub App that writes released versions into the repository deployments (an identifier, not its key; the App's settings page shows it). Export TF_VAR_release_app_client_id each session."

  validation {
    condition     = can(regex("^Iv[A-Za-z0-9.]{10,}$", var.release_app_client_id))
    error_message = "release_app_client_id must be the App's client ID, which starts with Iv."
  }
}

variable "release_app_id" {
  type        = number
  description = "App ID of the same GitHub App; the ruleset of the repository deployments names it. Export TF_VAR_release_app_id each session."

  validation {
    condition     = var.release_app_id > 0 && floor(var.release_app_id) == var.release_app_id
    error_message = "release_app_id must be the App ID, a positive whole number (the client ID starts with letters)."
  }
}

variable "github_owner" {
  type        = string
  default     = "RSO-ekipa10"
  description = "GitHub organization this configuration manages."
}
