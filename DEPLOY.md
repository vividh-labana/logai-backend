# LogAI Backend Deployment Guide

The backend uses **Google Gemini** for AI analysis and can be deployed to any cloud platform.

---

## Option 1: Deploy to Render (FREE - Recommended)

### Step 1: Push to GitHub
```bash
cd logai/backend
git init
git add .
git commit -m "LogAI backend"
git remote add origin https://github.com/YOUR_USERNAME/logai-backend.git
git push -u origin main
```

### Step 2: Deploy on Render
1. Go to [render.com](https://render.com) and sign up (free)
2. Click "New" → "Web Service"
3. Connect your GitHub repo
4. Configure:
   - **Name**: `logai-backend`
   - **Runtime**: Python 3
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `python server.py`
5. Add Environment Variables:
   - `GEMINI_API_KEY` = your Gemini API key
6. Click "Create Web Service"

### Step 3: Update Dashboard
Update `dashboard/src/lib/supabase.ts`:
```typescript
const BACKEND_URL = 'https://logai-backend.onrender.com'
```

---

## Option 2: Deploy to Railway (FREE)

```bash
# Install Railway CLI
npm install -g @railway/cli
railway login

# Deploy
cd logai/backend
railway init
railway up

# Set environment variables
railway variables set GEMINI_API_KEY=your-api-key
```

---

## Option 3: Deploy to Fly.io (FREE)

```bash
# Install Fly CLI
curl -L https://fly.io/install.sh | sh
fly auth login

# Deploy
cd logai/backend
fly launch --name logai-backend

# Set secrets
fly secrets set GEMINI_API_KEY=your-api-key
```

---

## Option 4: Local Docker

```bash
# Build
docker build -t logai-backend .

# Run
docker run -p 8080:8080 -e GEMINI_API_KEY=your-api-key logai-backend

# Test
curl http://localhost:8080/health
```

---

## Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `PORT` | No | 8080 | Server port |
| `GEMINI_API_KEY` | Yes | - | Google Gemini API key |
| `GEMINI_MODEL` | No | gemini-2.0-flash | Gemini model to use |
| `SUPABASE_URL` | No | (built-in) | Supabase project URL |
| `SUPABASE_KEY` | No | (built-in) | Supabase anon key |
| `GITHUB_BASE_URL` | No | api.github.com | GitHub API URL |

---

## Quick Test

After deployment, test the health endpoint:

```bash
curl https://your-backend-url.com/health
```

Expected response:
```json
{"status": "healthy", "service": "logai-backend", "version": "1.0.0"}
```
