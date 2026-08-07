# Deployment Guide — Google Cloud Run

## 15-Minute City Community Analyzer — Backend Deployment

This guide walks you through deploying the FastAPI backend as a containerized service on **Google Cloud Run** (free tier: 2 million requests/month, 360,000 GB-seconds of memory).

---

## Prerequisites

| Tool | Install |
|------|---------|
| [Google Cloud CLI (`gcloud`)](https://cloud.google.com/sdk/docs/install) | Required |
| [Docker Desktop](https://www.docker.com/products/docker-desktop/) | Required |
| A Google Cloud project | [Create one](https://console.cloud.google.com/projectcreate) |

---

## One-Command Deploy

```bash
export GCP_PROJECT_ID=your-project-id
export GCP_REGION=us-central1
./deploy/deploy.sh
```

---

## Step-by-Step Guide

### Step 1 — Create a GCP Project

1. Go to [console.cloud.google.com](https://console.cloud.google.com)
2. Click **"Select a project"** → **"New Project"**
3. Name it `minutecity` (or any name)
4. Note the **Project ID** (e.g., `minutecity-123456`)

### Step 2 — Enable Required APIs

```bash
gcloud config set project YOUR_PROJECT_ID

gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com
```

### Step 3 — Create Artifact Registry Repository

```bash
gcloud artifacts repositories create minutecity \
  --repository-format=docker \
  --location=us-central1 \
  --description="15-Minute City images"
```

### Step 4 — Authenticate Docker with Artifact Registry

```bash
gcloud auth configure-docker us-central1-docker.pkg.dev
```

### Step 5 — Build and Push the Docker Image

```bash
# From the repo root
docker build \
  --platform linux/amd64 \
  -t us-central1-docker.pkg.dev/YOUR_PROJECT_ID/minutecity/minutecity-backend:latest \
  ./backend

docker push us-central1-docker.pkg.dev/YOUR_PROJECT_ID/minutecity/minutecity-backend:latest
```

### Step 6 — Deploy to Cloud Run

```bash
gcloud run deploy minutecity-backend \
  --image=us-central1-docker.pkg.dev/YOUR_PROJECT_ID/minutecity/minutecity-backend:latest \
  --platform=managed \
  --region=us-central1 \
  --allow-unauthenticated \
  --port=8000 \
  --memory=1Gi \
  --cpu=1 \
  --max-instances=10 \
  --timeout=120 \
  --set-env-vars="CORS_ORIGINS=https://YOUR_FRONTEND_URL,OSMNX_USE_CACHE=1,LOG_LEVEL=INFO"
```

Cloud Run will print the service URL, e.g.:
```
Service URL: https://minutecity-backend-abc123-uc.a.run.app
```

### Step 7 — Test the Deployment

```bash
SERVICE_URL=https://minutecity-backend-abc123-uc.a.run.app

# Health check
curl $SERVICE_URL/health
# → {"status":"ok"}

# Run an analysis (London hospitals, small bbox)
curl -X POST $SERVICE_URL/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "bbox": [-0.1276, 51.5074, -0.0776, 51.5274],
    "amenity": "hospital"
  }'
```

### Step 8 — Connect Frontend

Add the backend URL to the frontend environment:

```bash
# frontend/.env.local
NEXT_PUBLIC_API_URL=https://minutecity-backend-abc123-uc.a.run.app
NEXT_PUBLIC_MAPBOX_TOKEN=pk.eyJ1Ijoi...
```

---

## CI/CD with GitHub Actions

The workflow at `.github/workflows/deploy-gcr.yml` automatically builds and deploys on every push to `main` that changes files under `backend/`.

### Required GitHub Secrets

| Secret | Value |
|--------|-------|
| `GCP_PROJECT_ID` | Your GCP project ID |
| `GCP_WORKLOAD_IDENTITY_PROVIDER` | Workload Identity provider resource name |
| `GCP_SERVICE_ACCOUNT` | Service account email |
| `FRONTEND_URL` | Your deployed frontend URL (for CORS) |

### Setting Up Workload Identity Federation (Recommended — No Long-Lived Keys)

```bash
# Create a service account for CI/CD
gcloud iam service-accounts create github-actions-sa \
  --display-name="GitHub Actions — minutecity"

# Grant Cloud Run and Artifact Registry permissions
gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:github-actions-sa@YOUR_PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/run.admin"

gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:github-actions-sa@YOUR_PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/artifactregistry.writer"

gcloud projects add-iam-policy-binding YOUR_PROJECT_ID \
  --member="serviceAccount:github-actions-sa@YOUR_PROJECT_ID.iam.gserviceaccount.com" \
  --role="roles/iam.serviceAccountUser"

# Create Workload Identity Pool for GitHub
gcloud iam workload-identity-pools create github-pool \
  --location=global \
  --display-name="GitHub Actions Pool"

gcloud iam workload-identity-pools providers create-oidc github-provider \
  --workload-identity-pool=github-pool \
  --location=global \
  --issuer-uri="https://token.actions.githubusercontent.com" \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository" \
  --display-name="GitHub Provider"

# Allow the GitHub repo to impersonate the service account
gcloud iam service-accounts add-iam-policy-binding \
  github-actions-sa@YOUR_PROJECT_ID.iam.gserviceaccount.com \
  --role="roles/iam.workloadIdentityUser" \
  --member="principalSet://iam.googleapis.com/projects/YOUR_PROJECT_NUMBER/locations/global/workloadIdentityPools/github-pool/attribute.repository/YOUR_GITHUB_ORG/minutecity"
```

Add the generated provider resource name and service account email to GitHub Secrets.

---

## Cost Estimate (Free Tier)

| Resource | Free Tier | Typical Hackathon Usage |
|----------|-----------|------------------------|
| Cloud Run requests | 2M req/month | ~1K req |
| Cloud Run compute | 360K GB-seconds | ~10K GB-seconds |
| Artifact Registry | 0.5 GB storage | ~0.3 GB |
| **Total** | **$0** | **$0** |

> The service scales to **zero instances** when idle, so you pay nothing when no one is using it.

---

## Troubleshooting

| Issue | Fix |
|-------|-----|
| `PERMISSION_DENIED` on deploy | Run `gcloud auth login` and ensure your account has `roles/run.admin` |
| Container fails health check | Check logs: `gcloud run services logs read minutecity-backend` |
| Overpass API timeout in Cloud Run | OSMnx requests can take 30s+; Cloud Run timeout is set to 120s |
| CORS errors from frontend | Update `CORS_ORIGINS` env var to include your frontend URL exactly |
| `exec format error` | Rebuild with `--platform linux/amd64` (required for Apple Silicon Macs) |
