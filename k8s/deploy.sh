#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

echo "==> Building ARM64 Docker images for Task 1..."
docker build -t hostel-mcp:latest -f task1-hostel-concierge/mcp_service/Dockerfile task1-hostel-concierge
docker build -t hostel-web:latest -f task1-hostel-concierge/agent_app/Dockerfile task1-hostel-concierge

echo "==> Importing images into k3s containerd..."
docker save hostel-mcp:latest | sudo k3s ctr images import -
docker save hostel-web:latest | sudo k3s ctr images import -

echo "==> Applying namespace..."
kubectl apply -f k8s/00-namespace.yaml

if ! kubectl -n nagp-agentic-ai get secret nagp-secrets >/dev/null 2>&1; then
  echo "==> Creating nagp-secrets..."
  MCP_SECRET="${HOSTEL_MCP_SECRET:-$(openssl rand -hex 24)}"
  N8N_KEY="${N8N_ENCRYPTION_KEY:-$(openssl rand -hex 24)}"
  kubectl -n nagp-agentic-ai create secret generic nagp-secrets \
    --from-literal=GEMINI_API_KEY="${GEMINI_API_KEY:-}" \
    --from-literal=HOSTEL_MCP_SECRET="$MCP_SECRET" \
    --from-literal=N8N_ENCRYPTION_KEY="$N8N_KEY"
else
  echo "==> Secret nagp-secrets already exists (leaving intact)."
fi

echo "==> Applying Task 1, n8n, and Ingress manifests..."
kubectl apply -f k8s/02-task1-mcp.yaml
kubectl apply -f k8s/03-task1-web.yaml
kubectl apply -f k8s/04-n8n.yaml
kubectl apply -f k8s/05-ingress.yaml

echo "==> Rolling out deployments..."
kubectl -n nagp-agentic-ai rollout status deployment/task1-mcp --timeout=120s
kubectl -n nagp-agentic-ai rollout status deployment/task1-web --timeout=120s
kubectl -n nagp-agentic-ai rollout status deployment/n8n --timeout=180s

echo "==> Status:"
kubectl -n nagp-agentic-ai get pods,svc,ingress,certificate
