variable "cluster_name" {
  description = "Name of the k3d cluster, without the k3d- prefix."
  type        = string
  default     = "tahaqquq"

  validation {
    condition     = can(regex("^tahaqquq[a-z0-9-]*$", var.cluster_name))
    error_message = "This project only manages clusters whose name starts with tahaqquq."
  }
}

variable "kubeconfig" {
  description = "Path of the kubeconfig file that k3d writes to."
  type        = string
  default     = "~/.kube/config"
}

variable "image_tag" {
  description = "Tag of the tahaqquq-api and tahaqquq-web images. Use a new tag for every build: the same tag again is no change."
  type        = string
  default     = "local"
}
