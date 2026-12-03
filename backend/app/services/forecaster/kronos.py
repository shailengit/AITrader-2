"""Kronos foundation-model provider, behind an explicit feature flag.

The model code is vendored (MIT, see `_vendor/kronos/NOTICE.md`); imports of
torch and the model are lazy so the rest of the app never pays for them. We call
`predict` once per sample because the library averages multiple samples
internally, which would hide the distribution this surface exists to show.
"""
from __future__ import annotations

import hashlib
import importlib.util
import os
import time
from pathlib import Path
from typing import List, Optional, Tuple

import pandas as pd

from app.services.forecaster.base import ForecastResult
from app.services.forecaster.paths import summarize_paths

ENABLED_ENV = "ENABLE_KRONOS"
MODEL_PATH_ENV = "KRONOS_MODEL_PATH"
MODEL_IDS = {
    "mini": "NeoQuasar/Kronos-mini",
    "small": "NeoQuasar/Kronos-small",
    "base": "NeoQuasar/Kronos-base",
}
TOKENIZER_ID = "NeoQuasar/Kronos-Tokenizer-base"
CONTEXTS = {"mini": 2048, "small": 512, "base": 512}
MIN_BARS = 64

_MODELS: dict = {}


def kronos_enabled() -> bool:
    return os.getenv(ENABLED_ENV, "").strip().lower() in {"1", "true", "yes", "on"}


def availability() -> Tuple[bool, str]:
    if not kronos_enabled():
        return False, f"disabled (set {ENABLED_ENV}=1 to enable)"
    for module in ("torch", "einops", "huggingface_hub"):
        if importlib.util.find_spec(module) is None:
            return False, f"missing dependency: {module}"
    try:
        from app.services.forecaster._vendor import kronos as _vendor  # noqa: F401
    except Exception as exc:
        return False, f"vendor import failed: {exc}"
    return True, "ready"


def _checkpoint_path() -> Optional[str]:
    """A fine-tuned state dict, from a file or a directory containing model.pt."""
    raw = os.getenv(MODEL_PATH_ENV)
    if not raw:
        return None
    path = Path(raw)
    if path.is_dir():
        path = path / "model.pt"
    return str(path) if path.exists() else None


def _checkpoint_fingerprint(path: Optional[str]) -> str:
    """Cheap identity for a checkpoint file: path + size + mtime.

    It changes on retraining, so both the in-process model cache and the disk
    forecast cache can tell two weight sets apart without hashing 100 MB.
    """
    if not path:
        return "base"
    try:
        stat = os.stat(path)
        raw = f"{path}:{stat.st_size}:{stat.st_mtime_ns}"
        return hashlib.sha256(raw.encode()).hexdigest()[:16]
    except OSError:
        return "unreadable"


def _load(model_size: str, device: Optional[str]):
    checkpoint = _checkpoint_path()
    key = (model_size, device, checkpoint, _checkpoint_fingerprint(checkpoint))
    if key in _MODELS:
        return _MODELS[key]
    from app.services.forecaster._vendor.kronos import (
        Kronos,
        KronosPredictor,
        KronosTokenizer,
    )

    tokenizer = KronosTokenizer.from_pretrained(TOKENIZER_ID)
    model = Kronos.from_pretrained(MODEL_IDS[model_size])
    if checkpoint:
        import torch as _torch

        state = _torch.load(checkpoint, map_location="cpu")
        model.load_state_dict(state)
    predictor = KronosPredictor(
        model, tokenizer, device=device, max_context=CONTEXTS[model_size]
    )
    _MODELS[key] = predictor
    return predictor


class KronosProvider:
    name = "kronos"

    def __init__(self, model_size: str = "small", device: Optional[str] = None) -> None:
        if model_size not in MODEL_IDS:
            raise ValueError(f"unknown Kronos size: {model_size}")
        ok, reason = availability()
        if not ok:
            raise RuntimeError(reason)
        self.model_size = model_size
        self.device = device
        self.checkpoint = _checkpoint_path()

    def forecast(
        self,
        ticker: str,
        bars: pd.DataFrame,
        *,
        horizon: int = 20,
        sample_count: int = 5,
        seed: int = 19,
    ) -> ForecastResult:
        import torch

        if bars is None or len(bars) < MIN_BARS:
            raise ValueError(f"Kronos needs at least {MIN_BARS} bars")
        if horizon < 1:
            raise ValueError("horizon must be positive")

        started = time.perf_counter()
        predictor = _load(self.model_size, self.device)
        frame = bars.tail(predictor.max_context).copy()
        frame = frame.rename(
            columns={"Open": "open", "High": "high", "Low": "low",
                     "Close": "close", "Volume": "volume"}
        )
        frame = frame[["open", "high", "low", "close", "volume"]].dropna()
        if len(frame) < MIN_BARS:
            raise ValueError("not enough clean bars for Kronos")
        frame.index = pd.to_datetime(frame.index)
        frame.index.name = None

        x_timestamp = pd.Series(frame.index)
        last = frame.index[-1]
        y_timestamp = pd.Series(
            pd.bdate_range(last + pd.Timedelta(days=1), periods=horizon)
        )

        paths: List[List[float]] = []
        for index in range(sample_count):
            torch.manual_seed(seed + index)
            prediction = predictor.predict(
                df=frame,
                x_timestamp=x_timestamp,
                y_timestamp=y_timestamp,
                pred_len=horizon,
                T=1.0,
                top_k=0,
                top_p=0.9,
                sample_count=1,
                verbose=False,
            )
            paths.append([float(value) for value in prediction["close"].tolist()])

        return summarize_paths(
            paths,
            last_close=float(frame["close"].iloc[-1]),
            ticker=ticker.upper(),
            as_of=str(last.date()),
            model=f"kronos-{self.model_size}",
            horizon=horizon,
            device=str(predictor.device),
            latency_ms=int((time.perf_counter() - started) * 1000),
            meta={
                "sample_count": sample_count,
                "seed": seed,
                "context_bars": len(frame),
                "model_id": MODEL_IDS[self.model_size],
                "tokenizer_id": TOKENIZER_ID,
                "checkpoint": _checkpoint_path() or "",
            },
        )
