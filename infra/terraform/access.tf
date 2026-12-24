# Sign-in for Grafana, Prometheus and Mailpit:
#   Traefik asks oauth2-proxy about every request, oauth2-proxy sends new visitors to Dex, and only the operators group gets through.
# Dex is the local OpenID Connect provider. With a real one, only the oauth2-proxy settings change.
locals {
  # Browsers send *.localhost to this computer. The app stays on plain localhost, so it never receives the cookie of these tools.
  ops_domain = "tahaqquq.localhost"
  ops_port   = 28080
  ops_url    = { for name in ["auth", "id", "grafana", "prometheus", "mail"] : name => "http://${name}.${local.ops_domain}:${local.ops_port}" }
  ops_ns     = kubernetes_namespace_v1.this["ops"].metadata[0].name

  operators = "tahaqquq-operators"
  # The member can sign in but belongs to another group, which shows that the group decides.
  users = {
    operator = { groups = [local.operators] }
    member   = { groups = ["tahaqquq-members"] }
  }

  # An ingress with this annotation asks for a sign-in. If the middleware is missing, Traefik serves nothing.
  protected_ingress = {
    "traefik.ingress.kubernetes.io/router.middlewares" = "${local.ops_ns}-sign-in@kubernetescrd"
  }

  dex_config = yamlencode({
    issuer           = "${local.ops_url.id}/dex"
    storage          = { type = "memory" }
    web              = { http = "0.0.0.0:5556" }
    oauth2           = { skipApprovalScreen = true }
    enablePasswordDB = true
    staticPasswords = [for name, user in local.users : {
      email    = "${name}@tahaqquq.example"
      username = name
      userID   = random_uuid.user[name].result
      hash     = random_password.user[name].bcrypt_hash
      groups   = user.groups
    }]
    staticClients = [{
      id           = "oauth2-proxy"
      name         = "Tahaqquq internal tools"
      secret       = random_password.oauth_client.result
      redirectURIs = ["${local.ops_url.auth}/oauth2/callback"]
    }]
  })

  oauth2_proxy_config = {
    provider = "oidc"
    # The browser uses the public address of Dex. The pod cannot reach that one, so its own calls go to the service.
    oidc_issuer_url     = "${local.ops_url.id}/dex"
    skip_oidc_discovery = true
    login_url           = "${local.ops_url.id}/dex/auth"
    redeem_url          = "http://dex.${local.ops_ns}.svc.cluster.local:5556/dex/token"
    oidc_jwks_url       = "http://dex.${local.ops_ns}.svc.cluster.local:5556/dex/keys"
    redirect_url        = "${local.ops_url.auth}/oauth2/callback"
    scope               = "openid email profile groups"

    # The default, "force", makes Dex ask for consent at every sign-in.
    approval_prompt       = "auto"
    code_challenge_method = "S256"
    allowed_groups        = [local.operators]
    # Any address, because the group decides.
    email_domains = ["*"]

    # Traefik only asks for a verdict: 202 lets the request through, anything else goes back to the browser.
    upstreams            = ["static://202"]
    reverse_proxy        = true
    trusted_proxy_ips    = ["10.42.0.0/16"] # The pod network of k3s, where Traefik runs.
    set_xauthrequest     = true
    skip_provider_button = true

    cookie_domains    = [".${local.ops_domain}"]
    whitelist_domains = [".${local.ops_domain}:${local.ops_port}"]
    # Browsers accept secure cookies on *.localhost without HTTPS.
    cookie_secure   = true
    cookie_samesite = "lax"
    # Someone who leaves the group keeps access for this long at most.
    cookie_expire = "8h"
  }
}

resource "random_password" "user" {
  for_each = local.users
  length   = 24
  special  = false
}

resource "random_uuid" "user" {
  for_each = local.users
}

resource "random_password" "oauth_client" {
  length  = 40
  special = false
}

resource "random_password" "cookie" {
  # oauth2-proxy needs exactly 16, 24 or 32 bytes.
  length  = 32
  special = false
}

resource "kubernetes_secret_v1" "dex" {
  metadata {
    name      = "dex-config"
    namespace = local.ops_ns
  }

  data = { "config.yaml" = local.dex_config }
}

resource "helm_release" "dex" {
  name        = "dex"
  namespace   = local.ops_ns
  repository  = "oci://ghcr.io/dexidp/helm-charts"
  chart       = "dex"
  version     = "0.26.0"
  max_history = 5
  timeout     = 1800

  values = [yamlencode({
    configSecret = { create = false, name = kubernetes_secret_v1.dex.metadata[0].name }
    # Rights in the cluster are only for Dex's Kubernetes storage.
    rbac = { create = false }
    # The hash covers long random secrets, so it gives nothing away. A changed config needs a new pod.
    podAnnotations = { "checksum/config" = nonsensitive(sha256(local.dex_config)) }

    podSecurityContext = { runAsNonRoot = true, runAsUser = 1001, runAsGroup = 1001, seccompProfile = { type = "RuntimeDefault" } }
    securityContext    = { allowPrivilegeEscalation = false, readOnlyRootFilesystem = true, capabilities = { drop = ["ALL"] } }
    # Dex writes its rendered config there at start.
    volumes      = [{ name = "tmp", emptyDir = { sizeLimit = "16Mi" } }]
    volumeMounts = [{ name = "tmp", mountPath = "/tmp" }]

    ingress = {
      enabled   = true
      className = "traefik"
      hosts     = [{ host = "id.${local.ops_domain}", paths = [{ path = "/dex", pathType = "Prefix" }] }]
    }
    resources = {
      requests = { cpu = "10m", memory = "32Mi" }
      limits   = { memory = "128Mi" }
    }
  })]
}

resource "kubernetes_secret_v1" "oauth2_proxy" {
  metadata {
    name      = "oauth2-proxy"
    namespace = local.ops_ns
  }

  data = {
    client-id     = "oauth2-proxy"
    client-secret = random_password.oauth_client.result
    cookie-secret = random_password.cookie.result
  }
}

resource "helm_release" "oauth2_proxy" {
  name        = "oauth2-proxy"
  namespace   = local.ops_ns
  repository  = "https://oauth2-proxy.github.io/manifests"
  chart       = "oauth2-proxy"
  version     = "10.7.4"
  max_history = 5
  timeout     = 1800

  values = [yamlencode({
    config = {
      existingSecret = kubernetes_secret_v1.oauth2_proxy.metadata[0].name
      configFile     = join("\n", [for key, value in local.oauth2_proxy_config : "${key} = ${jsonencode(value)}"])
    }
    serviceAccount = { automountServiceAccountToken = false }
    # Kubernetes would add OAUTH2_PROXY_* variables for the service, and those are settings.
    enableServiceLinks = false
    metrics            = { enabled = false }

    ingress = {
      enabled   = true
      className = "traefik"
      pathType  = "Prefix"
      hosts     = ["auth.${local.ops_domain}"]
    }
    # Part of the release, because Terraform can only plan this type once the cluster knows it.
    extraObjects = [{
      apiVersion = "traefik.io/v1alpha1"
      kind       = "Middleware"
      metadata   = { name = "sign-in", namespace = local.ops_ns }
      spec = {
        forwardAuth = {
          address = "http://oauth2-proxy.${local.ops_ns}.svc.cluster.local/"
          # Replaces whatever the browser sent under this name. Grafana trusts it.
          authResponseHeaders = ["X-Auth-Request-Email"]
        }
      }
    }]
    resources = {
      requests = { cpu = "10m", memory = "32Mi" }
      limits   = { memory = "128Mi" }
    }
  })]
}

# Without these, any pod could go around the sign-in, or send Grafana a made-up user name.
locals {
  ops_ingress = {
    prometheus   = { port = 9090, from = ["grafana", "traefik"] }
    grafana      = { port = 3000, from = ["traefik"] }
    oauth2-proxy = { port = 4180, from = ["traefik"] }
    dex          = { port = 5556, from = ["traefik", "oauth2-proxy"] }
  }
}

resource "kubernetes_network_policy_v1" "ops" {
  for_each = local.ops_ingress

  metadata {
    name      = each.key
    namespace = local.ops_ns
  }

  spec {
    pod_selector {
      match_labels = { "app.kubernetes.io/name" = each.key }
    }
    policy_types = ["Ingress"]

    ingress {
      dynamic "from" {
        for_each = each.value.from
        content {
          # Traefik lives in kube-system, everyone else in this namespace.
          dynamic "namespace_selector" {
            for_each = from.value == "traefik" ? ["kube-system"] : []
            content {
              match_labels = { "kubernetes.io/metadata.name" = namespace_selector.value }
            }
          }
          pod_selector {
            match_labels = { "app.kubernetes.io/name" = from.value }
          }
        }
      }
      ports {
        port     = each.value.port
        protocol = "TCP"
      }
    }
  }
}
