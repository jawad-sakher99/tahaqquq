locals {
  # The context is always named, never the current one, so another cluster in the same file is out of reach.
  context = "k3d-${var.cluster_name}"
  infra   = "${path.module}/.."

  # Terraform does not look inside a local chart. Its hash goes into the release description, so an edited template is a change.
  chart_hash = {
    for name in ["tahaqquq", "local-services"] : name => sha1(join("", [
      for file in sort(fileset("${local.infra}/helm/${name}", "**")) : filesha1("${local.infra}/helm/${name}/${file}")
    ]))
  }
}

provider "kubernetes" {
  config_path    = pathexpand(var.kubeconfig)
  config_context = local.context
}

provider "helm" {
  kubernetes = {
    config_path    = pathexpand(var.kubeconfig)
    config_context = local.context
  }
}

# A context can be edited by hand and KUBE_HOST can redirect it. The node names say which cluster really answers.
data "kubernetes_nodes" "cluster" {
  lifecycle {
    postcondition {
      condition     = length(self.nodes) > 0 && alltrue([for node in self.nodes : startswith(node.metadata[0].name, "${local.context}-")])
      error_message = "The cluster behind the context ${local.context} is not the k3d cluster ${var.cluster_name}. Nothing was changed."
    }
  }
}

resource "kubernetes_namespace_v1" "this" {
  for_each = { app = "tahaqquq", ops = "tahaqquq-ops" }

  metadata {
    name = each.value
    labels = {
      # Refuses pods that run as root or ask for extra rights.
      "pod-security.kubernetes.io/enforce" = "restricted"
    }
  }

  # Everything else lives in these namespaces, so the check above comes before every change.
  depends_on = [data.kubernetes_nodes.cluster]
}
