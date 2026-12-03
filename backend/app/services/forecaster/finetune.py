"""Fine-tune the Kronos predictor on our own daily bars.

The pretrained tokenizer is frozen; only the predictor is trained, with the
model's own next-token cross-entropy. Windows are z-normalised per sample the
same way `KronosPredictor.predict` normalises its input, so training and
inference see the same distribution.
"""
from __future__ import annotations

import json
import logging
import math
import random
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

PRICE_COLUMNS = ["open", "high", "low", "close", "volume", "amount"]
CLIP = 5.0


@dataclass(frozen=True)
class FineTuneConfig:
    corpus_dir: str
    output_dir: str
    model_size: str = "small"
    lookback: int = 90
    predict: int = 10
    batch_size: int = 16
    lr: float = 2e-4
    weight_decay: float = 0.01
    grad_clip: float = 3.0
    steps: int = 500
    eval_every: int = 100
    max_files: int = 200
    train_end: Optional[str] = None
    device: Optional[str] = None
    seed: int = 19


CORPUS_COLUMNS = ["timestamps", "open", "high", "low", "close", "volume", "amount"]


def to_corpus_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Convert a DataService OHLCV frame into the Kronos CSV shape."""
    out = frame.reset_index()
    out = out.rename(columns={out.columns[0]: "timestamps"})
    out = out.rename(
        columns={
            "Open": "open", "High": "high", "Low": "low",
            "Close": "close", "Volume": "volume",
        }
    )
    out["timestamps"] = pd.to_datetime(out["timestamps"])
    price = out[["open", "high", "low", "close"]].astype(float).mean(axis=1)
    out["amount"] = out["volume"].astype(float) * price
    return out[CORPUS_COLUMNS].dropna()


def _time_features(index: pd.DatetimeIndex) -> np.ndarray:
    return np.stack(
        [
            index.minute.astype(np.float32),
            index.hour.astype(np.float32),
            index.weekday.astype(np.float32),
            index.day.astype(np.float32),
            index.month.astype(np.float32),
        ],
        axis=1,
    )


def load_corpus(corpus_dir: str, max_files: int, seed: int = 19, train_end: Optional[str] = None) -> List[Tuple[str, np.ndarray, np.ndarray]]:
    files = sorted(Path(corpus_dir).glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"no corpus CSVs in {corpus_dir}")
    rng = random.Random(seed)
    rng.shuffle(files)
    frames = []
    for path in files[: max(1, int(max_files))]:
        try:
            frame = pd.read_csv(path, parse_dates=["timestamps"]).sort_values("timestamps")
            if train_end:
                frame = frame[frame["timestamps"] < pd.Timestamp(train_end)]
        except Exception as exc:
            logger.warning("skipping %s: %s", path.name, exc)
            continue
        if len(frame) < 120:
            continue
        features = frame[PRICE_COLUMNS].astype(np.float32).to_numpy()
        stamps = _time_features(pd.DatetimeIndex(frame["timestamps"]))
        if not np.isfinite(features).all():
            continue
        frames.append((path.stem, features, stamps))
    if not frames:
        raise ValueError("corpus has no usable files")
    return frames


class WindowSampler:
    """Samples normalised (features, timestamps) windows across tickers."""

    def __init__(self, corpus, lookback: int, predict: int, seed: int = 19) -> None:
        self.corpus = corpus
        self.window = lookback + predict
        if self.window < 16:
            raise ValueError("lookback + predict must be at least 16")
        self.rng = np.random.default_rng(seed)

    @property
    def file_count(self) -> int:
        return len(self.corpus)

    def _normalise(self, features: np.ndarray) -> np.ndarray:
        mean = features.mean(axis=0)
        std = features.std(axis=0)
        return np.clip((features - mean) / (std + 1e-5), -CLIP, CLIP)

    def sample(self, batch_size: int):
        xs, stamps = [], []
        for _ in range(batch_size):
            file_index = int(self.rng.integers(self.file_count))
            _, features, stamps_arr = self.corpus[file_index]
            max_start = len(features) - self.window
            start = int(self.rng.integers(0, max_start + 1))
            window = features[start:start + self.window]
            xs.append(self._normalise(window))
            stamps.append(stamps_arr[start:start + self.window])
        return (
            np.stack(xs).astype(np.float32),
            np.stack(stamps).astype(np.float32),
        )

    def sample_eval(self, batch_size: int) -> Tuple[np.ndarray, np.ndarray]:
        """Deterministic windows spread evenly across the corpus."""
        xs, stamps = [], []
        for index in range(batch_size):
            file_index = index % self.file_count
            _, features, stamps_arr = self.corpus[file_index]
            max_start = len(features) - self.window
            fraction = ((index * 7919) % 1000) / 1000.0
            start = int(max_start * fraction)
            window = features[start:start + self.window]
            xs.append(self._normalise(window))
            stamps.append(stamps_arr[start:start + self.window])
        return (
            np.stack(xs).astype(np.float32),
            np.stack(stamps).astype(np.float32),
        )


def _device(requested: Optional[str]):
    import torch

    if requested:
        return torch.device(requested)
    if torch.backends.mps.is_available():
        return torch.device("mps")
    if torch.cuda.is_available():
        return torch.device("cuda:0")
    return torch.device("cpu")


def finetune(config: FineTuneConfig) -> Dict[str, object]:
    import torch

    from app.services.forecaster.kronos import MODEL_IDS, TOKENIZER_ID
    from app.services.forecaster._vendor.kronos import Kronos, KronosTokenizer

    output = Path(config.output_dir)
    output.mkdir(parents=True, exist_ok=True)

    seed = int(config.seed)
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)

    device = _device(config.device)
    logger.info("fine-tuning on %s", device)

    tokenizer = KronosTokenizer.from_pretrained(TOKENIZER_ID)
    tokenizer.eval()
    for parameter in tokenizer.parameters():
        parameter.requires_grad = False

    model = Kronos.from_pretrained(MODEL_IDS[config.model_size])
    try:
        model.to(device)
    except Exception as exc:
        logger.warning("device %s unavailable (%s); falling back to CPU", device, exc)
        device = torch.device("cpu")
        model.to(device)
    model.train()

    corpus = load_corpus(config.corpus_dir, config.max_files, seed, config.train_end)
    sampler = WindowSampler(corpus, config.lookback, config.predict, seed)
    logger.info(
        "corpus: %d tickers, window=%d, device=%s",
        sampler.file_count, sampler.window, device,
    )

    optimizer = torch.optim.AdamW(
        model.parameters(), lr=config.lr, weight_decay=config.weight_decay
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=max(1, config.steps), eta_min=config.lr * 0.05
    )

    def batch_loss(x_np, stamp_np, training: bool) -> float:
        # The tokenizer stays on CPU (frozen); only tokens go to the device.
        x_cpu = torch.from_numpy(x_np)
        stamp = torch.from_numpy(stamp_np).to(device)
        with torch.no_grad():
            s1, s2 = tokenizer.encode(x_cpu, half=True)
        s1 = s1.to(device)
        s2 = s2.to(device)
        s1_in, s2_in = s1[:, :-1], s2[:, :-1]
        s1_out, s2_out = s1[:, 1:], s2[:, 1:]
        logits_s1, logits_s2 = model(s1_in, s2_in, stamp[:, :-1, :])
        loss, s1_loss, s2_loss = model.head.compute_loss(
            logits_s1, logits_s2, s1_out, s2_out
        )
        return loss, float(s1_loss.detach()), float(s2_loss.detach())

    best_val = math.inf
    history = []
    started = time.time()

    for step in range(1, config.steps + 1):
        x_np, stamp_np = sampler.sample(config.batch_size)
        loss, s1_loss, s2_loss = batch_loss(x_np, stamp_np, training=True)
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=config.grad_clip)
        optimizer.step()
        scheduler.step()

        if step % 10 == 0 or step == 1:
            print(
                f"step {step}/{config.steps} loss={float(loss.detach()):.4f} "
                f"s1={s1_loss:.4f} s2={s2_loss:.4f} lr={scheduler.get_last_lr()[0]:.2e}",
                flush=True,
            )

        if step % config.eval_every == 0 or step == config.steps:
            model.eval()
            with torch.no_grad():
                val_losses = []
                for _ in range(4):
                    x_val, stamp_val = sampler.sample_eval(config.batch_size)
                    value, _, _ = batch_loss(x_val, stamp_val, training=False)
                    val_losses.append(float(value))
            model.train()
            val_loss = float(np.mean(val_losses))
            history.append({"step": step, "train_loss": float(loss), "val_loss": val_loss})
            print(f"  eval step {step}: val_loss={val_loss:.4f}", flush=True)
            if val_loss < best_val:
                best_val = val_loss
                torch.save(model.state_dict(), output / "model.pt")
                meta = {
                    "base_model": MODEL_IDS[config.model_size],
                    "tokenizer": TOKENIZER_ID,
                    "config": asdict(config),
                    "step": step,
                    "val_loss": val_loss,
                    "tickers": [name for name, _, _ in corpus],
                    "device": str(device),
                    "elapsed_s": round(time.time() - started, 1),
                }
                (output / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")

    result = {
        "output": str(output),
        "steps": config.steps,
        "best_val_loss": best_val,
        "device": str(device),
        "tickers": sampler.file_count,
        "elapsed_s": round(time.time() - started, 1),
        "history": history,
    }
    (output / "history.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result
