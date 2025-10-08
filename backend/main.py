# backend/main.py
import os, io
from dotenv import load_dotenv
from fastapi import FastAPI, UploadFile, File, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Dict
from PIL import Image
import numpy as np
import joblib

load_dotenv()

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173", "http://127.0.0.1:5173",
        "http://localhost:3000", "http://127.0.0.1:3000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# ----- Local models -----
CLASSIFIER_PATH = os.getenv("CONCERN_CLF_PATH", "models/concern_classifier.pkl")
KMEANS_PATH     = os.getenv("KMEANS_PATH",       "models/dinov2_kmeans.pkl")

clf = joblib.load(CLASSIFIER_PATH) if os.path.exists(CLASSIFIER_PATH) else None
CLASS_LABELS = list(getattr(clf, "classes_", [])) if clf is not None else []

kmeans = joblib.load(KMEANS_PATH) if (clf is None and os.path.exists(KMEANS_PATH)) else None

# Map cluster index -> concern label (edit this for your project)
CLUSTER_LABELS: Dict[int, str] = {
    0: "acne",
    1: "wrinkles",
    2: "dark_spots",
    3: "redness",
}

def get_embedding(img: Image.Image) -> np.ndarray:
    """TODO: replace with your real embedding (e.g., DINOv2)."""
    arr = np.array(img.resize((224, 224))).astype(np.float32) / 255.0
    return arr.mean(axis=(0, 1)).reshape(1, -1)

def softmax_neg_dist(dists: np.ndarray, temp: float = 1.0) -> np.ndarray:
    logits = -dists / max(temp, 1e-6)
    logits -= logits.max()
    exps = np.exp(logits)
    return exps / exps.sum()

class ConcernScore(BaseModel):
    label: str
    confidence: float

class AnalyzeResponse(BaseModel):
    skin_concerns: List[ConcernScore]
    top_concerns: List[str]

@app.get("/")
def health():
    return {"status": "ok", "message": "PrincessGlow backend (local) running."}

@app.post("/analyze_skin", response_model=AnalyzeResponse)
async def analyze_skin(file: UploadFile = File(...)):
    # 1) Load image
    try:
        img = Image.open(io.BytesIO(await file.read())).convert("RGB")
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid image: {e}")

    # 2) Embed
    emb = get_embedding(img)  # shape (1, d)

    # 3) Predict → probabilities
    if clf is not None:
        if not hasattr(clf, "predict_proba"):
            raise HTTPException(status_code=500, detail="Classifier has no predict_proba().")
        probs = clf.predict_proba(emb)[0]  # (num_classes,)
        probs = np.clip(probs, 0, 1)
        s = probs.sum()
        if s > 0:
            probs = probs / s
        scores = [{"label": lbl, "confidence": float(p)} for lbl, p in zip(CLASS_LABELS, probs)]
    elif kmeans is not None:
        dists = kmeans.transform(emb)[0]       # distances to centers
        probs = softmax_neg_dist(dists)        # pseudo-probs
        agg: Dict[str, float] = {}
        for idx, p in enumerate(probs):
            lbl = CLUSTER_LABELS.get(idx, f"cluster_{idx}")
            agg[lbl] = agg.get(lbl, 0.0) + float(p)
        total = sum(agg.values())
        if total > 0:
            for k in list(agg.keys()):
                agg[k] /= total
        scores = [{"label": k, "confidence": v} for k, v in agg.items()]
    else:
        # Temporary mock so your UI works even without model files
        scores = [
            {"label": "acne",        "confidence": 0.62},
            {"label": "wrinkles",    "confidence": 0.18},
            {"label": "dark_spots",  "confidence": 0.12},
            {"label": "redness",     "confidence": 0.08},
        ]

    scores_sorted = sorted(scores, key=lambda x: x["confidence"], reverse=True)
    top = [s["label"] for s in scores_sorted[:3]]
    return {"skin_concerns": scores_sorted, "top_concerns": top}

# Optional: keep the route but disable it cleanly
from fastapi import status
@app.post("/generate_routine", status_code=status.HTTP_501_NOT_IMPLEMENTED)
def generate_routine_disabled():
    return {"detail": "Routine generation is disabled (no LLM access)."}
