"""
SGBanker — FastAPI backend entry point.
Run with: uvicorn main:app --reload --port 8000
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from routers.documents import router as documents_router
from routers.tabular import router as tabular_router

app = FastAPI(title="SGBanker API", version="1.0.0")

# Allow Streamlit frontend (port 8501) and any localhost origin
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501", "*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents_router)
app.include_router(tabular_router)


@app.get("/health")
def health():
    return {"status": "ok"}
