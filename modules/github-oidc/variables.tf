variable "identity_name" {
  type        = string
  description = "Name of the user-assigned managed identity the GitHub Actions jobs log in as."
}

variable "resource_group_name" {
  type        = string
  description = "Existing resource group for the identity."
}

variable "location" {
  type        = string
  description = "Azure region of the identity."
}

variable "github_owner" {
  type        = string
  description = "GitHub organization of the repositories, for example RSO-ekipa10."
}

variable "github_owner_id" {
  type        = number
  description = "Numeric ID of the GitHub organization; part of the immutable OIDC subject."
}

variable "repositories" {
  type = map(object({
    repository_id = number
    environment   = string
  }))
  description = "Repository name => its numeric ID and the GitHub environment of the job that logs in. One federated credential each."

  validation {
    condition     = length(var.repositories) <= 20
    error_message = "A user-assigned managed identity can hold at most 20 federated identity credentials."
  }

  validation {
    condition     = alltrue([for name, repo in var.repositories : repo.repository_id > 0 && length(trimspace(repo.environment)) > 0])
    error_message = "Each repository needs a positive repository_id and a non-empty environment."
  }
}

variable "role_assignments" {
  type = map(object({
    scope   = string
    role    = optional(string)
    role_id = optional(string)
  }))
  default     = {}
  description = "Azure roles of the identity, keyed by a short label: the scope (resource ID) and either the name of a built-in role or the ID of a custom one."

  validation {
    condition     = alltrue([for assignment in var.role_assignments : (assignment.role == null) != (assignment.role_id == null)])
    error_message = "Each role assignment needs either role (the name of a built-in role) or role_id (the ID of a custom one)."
  }
}

variable "tags" {
  type        = map(string)
  default     = {}
  description = "Tags of the identity."
}
