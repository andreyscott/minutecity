#!/usr/bin/env bash
# =============================================================================
# deploy.sh — Build and deploy the 15-Minute City backend to Google Cloud Run
# =============================================================================
# Prerequisites:
#   - gcloud CLI installed and authenticated: gcloud auth login
#   - Docker installed and running
#   - Google Cloud project with the following APIs enabled:
#     * Cloud Run API
#     * Artifact Registry API
#     * Cloud Build API (optional, for remote builds)
#   - A local .osm.pbf file in backend/data/ (download from geofabrik.de)
#     before building if you want PBF data bundled into the image.
#
# Usage:
#   chmod +x deploy/deploy.sh
#   export GCP_PROJECT_ID=<YOUR_PROJECT_ID>
#   export GCP_REGION=us-central1          # or your preferred region
#   ./deploy/deploy.sh
# =============================================================================

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration — replace placeholders or set as environment variables
# ---------------------------------------------------------------------------
GCP_PROJECT_ID="${GCP_PROJECT_ID:-<YOUR_GCP_PROJECT_ID>}"
GCP_REGION="${GCP_REGION:-us-central1}"
REPO_NAME="${REPO_NAME:-minutecity}"
IMAGE_NAME="${IMAGE_NAME:-minutecity-backend}"
SERVICE_NAME="${SERVICE_NAME:-minutecity-backend}"
IMAGE_TAG="${IMAGE_TAG:-latest}"

# Artifact Registry hostname
AR_HOST="${GCP_REGION}-docker.pkg.dev"
FULL_IMAGE="${AR_HOST}/${GCP_PROJECT_ID}/${REPO_NAME}/${IMAGE_NAME}:${IMAGE_TAG}"

# Cloud Run settings
# 2Gi is the minimum recommended to load regional .osm.pbf files into RAM.
# Increase to 4Gi for national-scale extracts (e.g. great-britain-latest.osm.pbf).
MEMORY="${MEMORY:-2Gi}"
CPU="${CPU:-1}"
MAX_INSTANCES="${MAX_INSTANCES:-10}"
PORT="${PORT:-8000}"

# Path to the PBF file inside the container (matches Dockerfile)
PBF_FILE_PATH="${PBF_FILE_PATH:-data/greater-london-latest.osm.pbf}"

# Frontend URL (set after frontend is deployed, for CORS)
CORS_ORIGINS="${CORS_ORIGINS:-https://<YOUR_FRONTEND_URL>}"

# ---------------------------------------------------------------------------
# Validate
# ---------------------------------------------------------------------------
if [[ "$GCP_PROJECT_ID" == "<YOUR_GCP_PROJECT_ID>" ]]; then
  echo "❌  ERROR: Please set GCP_PROJECT_ID before running this script."
  echo "   export GCP_PROJECT_ID=my-project-id"
  exit 1
fi

echo "==================================================================="
echo "  15-Minute City — Google Cloud Run Deployment"
echo "  Project : $GCP_PROJECT_ID"
echo "  Region  : $GCP_REGION"
echo "  Image   : $FULL_IMAGE"
echo "  Service : $SERVICE_NAME"
echo "==================================================================="

# ---------------------------------------------------------------------------
# Step 1: Configure gcloud project
# ---------------------------------------------------------------------------
echo ""
echo "▶ Step 1/5: Setting gcloud project..."
gcloud config set project "$GCP_PROJECT_ID"

# ---------------------------------------------------------------------------
# Step 2: Enable required APIs
# ---------------------------------------------------------------------------
echo ""
echo "▶ Step 2/5: Enabling Cloud APIs..."
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  --project="$GCP_PROJECT_ID"

# ---------------------------------------------------------------------------
# Step 3: Create Artifact Registry repository (idempotent)
# ---------------------------------------------------------------------------
echo ""
echo "▶ Step 3/5: Creating Artifact Registry repository (if not exists)..."
gcloud artifacts repositories describe "$REPO_NAME" \
  --location="$GCP_REGION" \
  --project="$GCP_PROJECT_ID" \
  2>/dev/null \
|| gcloud artifacts repositories create "$REPO_NAME" \
    --repository-format=docker \
    --location="$GCP_REGION" \
    --description="15-Minute City Community Analyzer images" \
    --project="$GCP_PROJECT_ID"

# Configure Docker to authenticate with Artifact Registry
echo ""
echo "▶ Configuring Docker auth for Artifact Registry..."
gcloud auth configure-docker "${AR_HOST}" --quiet

# ---------------------------------------------------------------------------
# Step 4: Build and push Docker image
# ---------------------------------------------------------------------------
echo ""
echo "▶ Step 4/5: Building Docker image..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"

docker build \
  --platform linux/amd64 \
  -t "$FULL_IMAGE" \
  "${REPO_ROOT}/backend"

echo ""
echo "▶ Pushing image to Artifact Registry..."
docker push "$FULL_IMAGE"
echo "✅  Image pushed: $FULL_IMAGE"

# ---------------------------------------------------------------------------
# Step 5: Deploy to Cloud Run
# ---------------------------------------------------------------------------
echo ""
echo "▶ Step 5/5: Deploying to Cloud Run..."
gcloud run deploy "$SERVICE_NAME" \
  --image="$FULL_IMAGE" \
  --platform=managed \
  --region="$GCP_REGION" \
  --allow-unauthenticated \
  --port="$PORT" \
  --memory="$MEMORY" \
  --cpu="$CPU" \
  --max-instances="$MAX_INSTANCES" \
  --set-env-vars="CORS_ORIGINS=${CORS_ORIGINS},LOG_LEVEL=INFO,PBF_FILE_PATH=${PBF_FILE_PATH}" \
  --project="$GCP_PROJECT_ID"

# ---------------------------------------------------------------------------
# Done — print the service URL
# ---------------------------------------------------------------------------
SERVICE_URL=$(gcloud run services describe "$SERVICE_NAME" \
  --region="$GCP_REGION" \
  --project="$GCP_PROJECT_ID" \
  --format="value(status.url)")

echo ""
echo "==================================================================="
echo "  ✅  Deployment complete!"
echo "  Backend URL : $SERVICE_URL"
echo "  API docs    : $SERVICE_URL/docs"
echo "  Health      : $SERVICE_URL/health"
echo ""
echo "  Next step: Add the backend URL to your frontend environment:"
echo "  NEXT_PUBLIC_API_URL=$SERVICE_URL"
echo "==================================================================="
