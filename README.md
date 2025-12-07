# LogAI Backend

🤖 Python backend server for LogAI - handles log scanning, clustering, and AI analysis.

## 🚀 Live URL

https://logai-backend.onrender.com

## 📡 API Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/health` | GET | Health check |
| `/scan` | POST | Scan logs and cluster errors |
| `/analyze` | POST | AI analysis of error cluster |
| `/generate-patch` | POST | Generate code fix patches |

## 🔧 Environment Variables

| Variable | Description | Required |
|----------|-------------|----------|
| `GEMINI_API_KEY` | Google Gemini API key | Yes |
| `SUPABASE_URL` | Supabase project URL | Yes |
| `SUPABASE_KEY` | Supabase anon key | Yes |
| `PORT` | Server port (default: 8080) | No |

## 🏃 Running Locally

```bash
# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run server
python server.py
```

## 🐳 Docker

```bash
docker build -t logai-backend .
docker run -p 8080:8080 -e GEMINI_API_KEY=your_key logai-backend
```

## 🌐 Deploy on Render

1. Fork this repo
2. Create new Web Service on [render.com](https://render.com)
3. Connect your repo
4. Add environment variables
5. Deploy!

## 📄 License

MIT

