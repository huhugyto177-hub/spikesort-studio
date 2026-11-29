"""Recurrent identifier for good units.

An Elman RNN reads the mean waveform one sample at a time, then a linear
readout combines the final hidden state with a few scalar features.
Every weight, bias, and scaler is written next to the annotations so the
same file can be loaded later as the product.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import core

ANN = Path(__file__).resolve().parents[2] / "annotations"
WEIGHTS = ANN / "identifier_rnn.npz"
CARD = ANN / "identifier_rnn.json"
TEACHER = ANN / "teacher.json"

HIDDEN = 16
SEQ_LEN = 32
FEATURES = ("log10_spikes", "firing_rate_hz", "isi_violation", "snr", "snr_missing")
GOOD_THRESHOLD = 0.62
NOISE_THRESHOLD = 0.38
KIND = "elman-rnn"


def _teacher():
    if not TEACHER.exists():
        return {"labels": {}}
    return json.loads(TEACHER.read_text(encoding="utf-8"))


def _mean_waveform(sorting_id: str, unit_id: str):
    loaded, _ms = core._load_unit_waveforms(sorting_id, unit_id, 48, abs(hash(unit_id)) % 10000)
    if loaded is None or len(loaded) < 3:
        return None
    mean = np.nan_to_num(np.asarray(loaded, dtype=np.float64).mean(axis=0))
    if mean.size < 4:
        return None
    idx = np.linspace(0, mean.size - 1, SEQ_LEN).astype(int)
    return mean[idx]


def _resample_wave(wave):
    wave = np.nan_to_num(np.asarray(wave, dtype=np.float64).ravel())
    if wave.size < 4:
        return None
    idx = np.linspace(0, wave.size - 1, SEQ_LEN).astype(int)
    return wave[idx]


def _features(sorting_id: str, unit_id: str):
    sorting = core.SORTINGS[sorting_id]
    times = np.asarray(sorting.spike_trains.get(unit_id, []), dtype=np.float64)
    rec = core.RECORDINGS.get(sorting.recording_id)
    duration = float(rec.duration_s) if rec and rec.duration_s else 0.0
    rate = float(len(times) / duration) if duration else 0.0
    isi = core._isi_histogram(times)
    snr = getattr(sorting, "qc_snr", {}).get(unit_id)
    snr_missing = 1.0 if snr is None else 0.0
    return np.array([
        np.log10(max(len(times), 1)),
        rate,
        float(isi["violation_ratio"]),
        0.0 if snr is None else float(snr),
        snr_missing,
    ], dtype=np.float64)


def collect_examples(sorting_id: str, labels: dict | None = None):
    """Labeled units that have a mean waveform. Target is 1 for good, 0 otherwise."""
    if sorting_id not in core.SORTINGS:
        raise ValueError(f"unknown sorting_id {sorting_id}")
    labels = labels if labels is not None else _teacher().get("labels") or {}
    rows = []
    for unit_id, label in labels.items():
        if unit_id not in core.SORTINGS[sorting_id].spike_trains:
            continue
        wave = _mean_waveform(sorting_id, unit_id)
        if wave is None:
            continue
        rows.append({
            "unit_id": unit_id,
            "label": label,
            "y": 1.0 if label == "good" else 0.0,
            "sequence": wave,
            "features": _features(sorting_id, unit_id),
        })
    return rows


def _init(rng):
    scale = 0.15
    return {
        "Wxh": rng.normal(scale=scale, size=(HIDDEN, 1)),
        "Whh": rng.normal(scale=scale, size=(HIDDEN, HIDDEN)),
        "bh": np.zeros(HIDDEN),
        "Why": rng.normal(scale=scale, size=HIDDEN),
        "Wfy": rng.normal(scale=scale, size=len(FEATURES)),
        "by": np.zeros(1),
    }


def _forward(seq, feat, p):
    h = np.zeros(HIDDEN)
    states = []
    pre = []
    for value in seq:
        z = p["Wxh"][:, 0] * float(value) + p["Whh"] @ h + p["bh"]
        h = np.tanh(z)
        pre.append(z)
        states.append(h.copy())
    logit = float(states[-1] @ p["Why"] + feat @ p["Wfy"] + p["by"][0])
    logit = float(np.clip(logit, -20, 20))
    prob = 1.0 / (1.0 + np.exp(-logit))
    return prob, logit, states, pre


def _train_arrays(sequences, features, targets, steps=400, lr=0.05, l2=0.02, seed=7, params=None):
    rng = np.random.default_rng(seed)
    if params is None:
        p = _init(rng)
    else:
        p = {key: np.array(value, dtype=np.float64, copy=True) for key, value in params.items()}
    x = np.asarray(sequences, dtype=np.float64)
    f = np.asarray(features, dtype=np.float64)
    y = np.asarray(targets, dtype=np.float64)
    x_mean = x.mean()
    x_std = float(x.std()) or 1.0
    f_mean = f.mean(axis=0)
    f_std = np.where(f.std(axis=0) < 1e-8, 1.0, f.std(axis=0))
    x = (x - x_mean) / x_std
    f = (f - f_mean) / f_std
    n = len(y)
    loss = 0.0
    for _step in range(steps):
        grads = {k: np.zeros_like(v) for k, v in p.items()}
        loss = 0.0
        for i in range(n):
            prob, logit, states, pre = _forward(x[i], f[i], p)
            loss += -(y[i] * np.log(prob + 1e-9) + (1 - y[i]) * np.log(1 - prob + 1e-9))
            dlogit = (prob - y[i]) / n
            grads["Why"] += dlogit * states[-1]
            grads["Wfy"] += dlogit * f[i]
            grads["by"] += dlogit
            dh = dlogit * p["Why"]
            for t in range(len(states) - 1, -1, -1):
                dz = dh * (1 - np.tanh(pre[t]) ** 2)
                grads["bh"] += dz
                grads["Wxh"][:, 0] += dz * float(x[i, t])
                h_prev = states[t - 1] if t else np.zeros(HIDDEN)
                grads["Whh"] += np.outer(dz, h_prev)
                dh = p["Whh"].T @ dz
        loss = float(loss / n)
        for key in p:
            p[key] -= lr * (grads[key] + l2 * p[key])
    return p, {
        "x_mean": float(x_mean), "x_std": float(x_std),
        "f_mean": f_mean, "f_std": f_std, "loss": loss,
    }


def _held_out(sequences, features, targets):
    n = len(targets)
    if n < 4:
        return None
    correct = 0
    for hold in range(n):
        idx = [i for i in range(n) if i != hold]
        params, scale = _train_arrays(
            [sequences[i] for i in idx],
            [features[i] for i in idx],
            [targets[i] for i in idx],
            steps=120, lr=0.05, l2=0.02, seed=hold + 3,
        )
        seq = (sequences[hold] - scale["x_mean"]) / scale["x_std"]
        feat = (features[hold] - scale["f_mean"]) / scale["f_std"]
        prob, *_ = _forward(seq, feat, params)
        pred = "good" if prob >= GOOD_THRESHOLD else ("noise" if prob <= NOISE_THRESHOLD else "mua")
        truth = "good" if targets[hold] >= 0.5 else "other"
        correct += int((pred == "good") == (truth == "good"))
    return correct / n


def train_identifier(sorting_id: str):
    rows = collect_examples(sorting_id)
    if len(rows) < 4:
        raise ValueError(
            "Need at least 4 labeled units with waveforms. "
            "Finish the channel review so annotations/teacher.json has labels, then open that file."
        )
    sequences = [r["sequence"] for r in rows]
    features = [r["features"] for r in rows]
    targets = [r["y"] for r in rows]
    params, scale = _train_arrays(sequences, features, targets)
    held = _held_out(sequences, features, targets)
    ANN.mkdir(parents=True, exist_ok=True)
    np.savez(
        WEIGHTS,
        Wxh=params["Wxh"], Whh=params["Whh"], bh=params["bh"],
        Why=params["Why"], Wfy=params["Wfy"], by=params["by"],
        x_mean=np.array([scale["x_mean"]]), x_std=np.array([scale["x_std"]]),
        f_mean=scale["f_mean"], f_std=scale["f_std"],
    )
    card = {
        "kind": KIND,
        "version": 1,
        "file": str(WEIGHTS),
        "hidden": HIDDEN,
        "sequence": "mean_waveform",
        "sequence_length": SEQ_LEN,
        "features": list(FEATURES),
        "activation": "tanh",
        "readout": "sigmoid",
        "loss": "binary_cross_entropy",
        "learning_rate": 0.05,
        "regularization": 0.02,
        "steps": 400,
        "seed": 7,
        "good_threshold": GOOD_THRESHOLD,
        "noise_threshold": NOISE_THRESHOLD,
        "n": len(rows),
        "n_good": int(sum(targets)),
        "held_out_good_agreement": None if held is None else round(float(held), 4),
        "train_loss": round(float(scale["loss"]), 6),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "sorting_id": sorting_id,
        "parameter_arrays": ["Wxh", "Whh", "bh", "Why", "Wfy", "by", "x_mean", "x_std", "f_mean", "f_std"],
    }
    CARD.write_text(json.dumps(card, indent=2), encoding="utf-8")
    core.audit("train_identifier", {"sorting_id": sorting_id, "n": len(rows)}, str(CARD))
    return card


def apply_teacher(sorting_id: str):
    """Copy reviewed labels onto a sorting. These stay ahead of any model."""
    labels = _teacher().get("labels") or {}
    sorting = core.SORTINGS[sorting_id]
    kept = 0
    for unit_id, label in labels.items():
        if unit_id in sorting.spike_trains and label in ("good", "mua", "noise", "artifact", "unsure"):
            sorting.labels[unit_id] = label
            kept += 1
    return kept


def load_identifier():
    active = list_identifiers().get("active")
    if active:
        named = load_named(active)
        if named is not None:
            return named
    if not WEIGHTS.exists() or not CARD.exists():
        return None
    card = json.loads(CARD.read_text(encoding="utf-8"))
    blob = np.load(WEIGHTS)
    params = {name: blob[name] for name in ("Wxh", "Whh", "bh", "Why", "Wfy", "by")}
    scale = {
        "x_mean": float(blob["x_mean"][0]),
        "x_std": float(blob["x_std"][0]) or 1.0,
        "f_mean": blob["f_mean"],
        "f_std": blob["f_std"],
    }
    return {"card": card, "params": params, "scale": scale}


def predict_unit(sorting_id: str, unit_id: str, model=None):
    model = model or load_identifier()
    if model is None:
        raise ValueError("No saved identifier. Train it first.")
    wave = _mean_waveform(sorting_id, unit_id)
    if wave is None:
        return {"unit_id": unit_id, "label": "mua", "probability_good": None, "reason": "no waveform"}
    scale = model["scale"]
    seq = (wave - scale["x_mean"]) / scale["x_std"]
    feat = (_features(sorting_id, unit_id) - scale["f_mean"]) / scale["f_std"]
    prob, *_ = _forward(seq, feat, model["params"])
    card = model["card"]
    if prob >= card.get("good_threshold", GOOD_THRESHOLD):
        label = "good"
    elif prob <= card.get("noise_threshold", NOISE_THRESHOLD):
        label = "noise"
    else:
        label = "mua"
    return {"unit_id": unit_id, "label": label, "probability_good": round(float(prob), 4)}


def apply_identifier(sorting_id: str, respect_teacher: bool = True):
    """Label every unit. Teacher labels in annotations/teacher.json stay as written."""
    model = load_identifier()
    if model is None:
        raise ValueError("No saved identifier. Train it first.")
    teacher = _teacher().get("labels") or {} if respect_teacher else {}
    sorting = core.SORTINGS[sorting_id]
    applied = {}
    for unit_id in sorting.unit_ids:
        try:
            result = predict_unit(sorting_id, unit_id, model)
            probability = result["probability_good"]
            model_label = result["label"]
        except Exception:
            probability = None
            model_label = None
        if unit_id in teacher:
            sorting.labels[unit_id] = teacher[unit_id]
            applied[unit_id] = {
                "label": teacher[unit_id], "source": "teacher",
                "probability_good": probability, "model_label": model_label,
            }
            continue
        label = model_label or "mua"
        sorting.labels[unit_id] = label
        applied[unit_id] = {"label": label, "source": "rnn", "probability_good": probability}
    core.audit("apply_identifier", {"sorting_id": sorting_id}, f"{len(applied)} units")
    return {
        "sorting_id": sorting_id,
        "n": len(applied),
        "n_manual": sum(1 for item in applied.values() if item["source"] == "teacher"),
        "labels": {u: v["label"] for u, v in applied.items()},
        "detail": applied,
    }


LIB = ANN / "identifiers"
INDEX = LIB / "index.json"


def _slug(name: str) -> str:
    text = "".join(ch if ch.isalnum() or ch in "-_ " else "_" for ch in str(name)).strip()
    return text or "identifier"


def list_identifiers():
    if not INDEX.exists():
        return {"active": None, "names": []}
    return json.loads(INDEX.read_text(encoding="utf-8"))


def _write_index(active, names):
    LIB.mkdir(parents=True, exist_ok=True)
    ordered = []
    for name in names:
        if name and name not in ordered:
            ordered.append(name)
    INDEX.write_text(json.dumps({"active": active, "names": ordered}, indent=2), encoding="utf-8")


def _paths(name: str):
    slug = _slug(name)
    return LIB / f"{slug}.npz", LIB / f"{slug}.json", slug


def _save_bundle(name, params, scale, card, examples=None):
    weights, card_path, slug = _paths(name)
    LIB.mkdir(parents=True, exist_ok=True)
    payload = {
        "Wxh": params["Wxh"], "Whh": params["Whh"], "bh": params["bh"],
        "Why": params["Why"], "Wfy": params["Wfy"], "by": params["by"],
        "x_mean": np.array([scale["x_mean"]]),
        "x_std": np.array([scale["x_std"] or 1.0]),
        "f_mean": np.asarray(scale["f_mean"], dtype=np.float64),
        "f_std": np.asarray(scale["f_std"], dtype=np.float64),
    }
    sequences = None if not examples else examples.get("sequences")
    if sequences is not None and len(sequences):
        payload["sequences"] = np.asarray(sequences, dtype=np.float64)
        payload["features"] = np.asarray(examples["features"], dtype=np.float64)
        payload["targets"] = np.asarray(examples["targets"], dtype=np.float64)
        payload["example_channels"] = np.array(list(examples["channels"]), dtype=object)
        payload["example_units"] = np.array(list(examples["units"]), dtype=object)
    np.savez(weights, **payload)
    stored = dict(card)
    stored["name"] = slug
    stored["file"] = str(weights)
    card_path.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    mirror = {key: payload[key] for key in ("Wxh", "Whh", "bh", "Why", "Wfy", "by", "x_mean", "x_std", "f_mean", "f_std")}
    np.savez(WEIGHTS, **mirror)
    CARD.write_text(json.dumps(stored, indent=2), encoding="utf-8")
    catalog = list_identifiers()
    names = list(catalog.get("names") or [])
    if slug not in names:
        names.append(slug)
    _write_index(slug, names)
    return stored


def load_named(name: str):
    weights, card_path, slug = _paths(name)
    if not weights.exists() or not card_path.exists():
        return None
    card = json.loads(card_path.read_text(encoding="utf-8"))
    blob = np.load(weights, allow_pickle=True)
    params = {key: blob[key] for key in ("Wxh", "Whh", "bh", "Why", "Wfy", "by")}
    scale = {
        "x_mean": float(np.asarray(blob["x_mean"]).reshape(-1)[0]),
        "x_std": float(np.asarray(blob["x_std"]).reshape(-1)[0]) or 1.0,
        "f_mean": np.asarray(blob["f_mean"], dtype=np.float64),
        "f_std": np.asarray(blob["f_std"], dtype=np.float64),
    }
    examples = None
    if "sequences" in blob.files:
        examples = {
            "sequences": blob["sequences"],
            "features": blob["features"],
            "targets": blob["targets"],
            "channels": [str(v) for v in blob["example_channels"]],
            "units": [str(v) for v in blob["example_units"]],
        }
    return {"card": card, "params": params, "scale": scale, "examples": examples, "name": slug}


def active_name():
    return list_identifiers().get("active") or "identifier"


def channels_used(name=None):
    model = load_named(name or active_name())
    if model is None:
        return []
    return list(model["card"].get("channels") or [])


def activate(name: str):
    model = load_named(name)
    if model is None:
        raise ValueError(f"No identifier named {name}")
    return _save_bundle(name, model["params"], model["scale"], model["card"], model.get("examples"))


def save_as(name: str):
    current = load_named(active_name())
    if current is None and WEIGHTS.exists() and CARD.exists():
        current = load_identifier()
        current["examples"] = None
    if current is None or "params" not in current:
        raise ValueError("Update the identifier from a channel before saving a name")
    return _save_bundle(name, current["params"], current["scale"], current["card"], current.get("examples"))


def _channel_examples(sorting_id: str, channel: str, per_unit: int = 200):
    sorting = core.SORTINGS[sorting_id]
    sequences, features, targets, channels, units = [], [], [], [], []
    for unit_id in list(sorting.unit_ids):
        if core._channel_of(sorting, unit_id) != channel:
            continue
        loaded, _ms = core._load_unit_waveforms(sorting_id, unit_id, per_unit, abs(hash(unit_id)) % 10000)
        if loaded is None or len(loaded) == 0:
            continue
        feat = _features(sorting_id, unit_id)
        target = 1.0 if sorting.labels.get(unit_id) == "good" else 0.0
        for wave in loaded[:per_unit]:
            seq = _resample_wave(wave)
            if seq is None:
                continue
            sequences.append(seq)
            features.append(feat)
            targets.append(target)
            channels.append(channel)
            units.append(unit_id)
    return sequences, features, targets, channels, units


def _fit_and_store(name, sequences, features, targets, channels, units, sorting_id, params=None, steps=60):
    if len(sequences) < 4:
        raise ValueError("Need at least 4 waveforms on the channels included in this identifier")
    trained, scale = _train_arrays(sequences, features, targets, steps=steps, params=params)
    card = {
        "kind": KIND,
        "version": 1,
        "hidden": HIDDEN,
        "sequence": "waveform",
        "sequence_length": SEQ_LEN,
        "features": list(FEATURES),
        "activation": "tanh",
        "readout": "sigmoid",
        "loss": "binary_cross_entropy",
        "learning_rate": 0.05,
        "regularization": 0.02,
        "steps": steps,
        "good_threshold": GOOD_THRESHOLD,
        "noise_threshold": NOISE_THRESHOLD,
        "n": len(sequences),
        "n_good": int(sum(targets)),
        "train_loss": round(float(scale["loss"]), 6),
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "sorting_id": sorting_id,
        "channels": sorted({str(c) for c in channels}),
        "parameter_arrays": ["Wxh", "Whh", "bh", "Why", "Wfy", "by", "x_mean", "x_std", "f_mean", "f_std"],
    }
    examples = {
        "sequences": sequences, "features": features, "targets": targets,
        "channels": channels, "units": units,
    }
    return _save_bundle(name, trained, scale, card, examples)


def include_channel(sorting_id: str, channel: str, name: str | None = None):
    """Add every waveform and label on this channel, then update the saved weights."""
    name = _slug(name or active_name())
    sequences, features, targets, channels, units = _channel_examples(sorting_id, channel)
    model = load_named(name)
    params = model["params"] if model else None
    if model and model.get("examples"):
        previous = model["examples"]
        for seq, feat, target, saved_channel, unit_id in zip(
            previous["sequences"], previous["features"], previous["targets"],
            previous["channels"], previous["units"],
        ):
            if str(saved_channel) == channel:
                continue
            sequences.append(np.asarray(seq, dtype=np.float64))
            features.append(np.asarray(feat, dtype=np.float64))
            targets.append(float(target))
            channels.append(str(saved_channel))
            units.append(str(unit_id))
    card = _fit_and_store(name, sequences, features, targets, channels, units, sorting_id, params=params, steps=60)
    core.audit("include_channel", {"sorting_id": sorting_id, "channel": channel, "name": name}, card["file"])
    return card


def exclude_channel(channel: str, name: str | None = None):
    name = _slug(name or active_name())
    model = load_named(name)
    if model is None:
        raise ValueError("No saved identifier by that name")
    if not model.get("examples"):
        card = dict(model["card"])
        card["channels"] = [c for c in card.get("channels", []) if c != channel]
        return _save_bundle(name, model["params"], model["scale"], card, None)
    kept = [
        row for row in zip(
            model["examples"]["sequences"], model["examples"]["features"], model["examples"]["targets"],
            model["examples"]["channels"], model["examples"]["units"],
        ) if str(row[3]) != channel
    ]
    if len(kept) < 4:
        card = dict(model["card"])
        card["channels"] = [c for c in card.get("channels", []) if c != channel]
        examples = {
            "sequences": [row[0] for row in kept],
            "features": [row[1] for row in kept],
            "targets": [row[2] for row in kept],
            "channels": [row[3] for row in kept],
            "units": [row[4] for row in kept],
        } if kept else None
        return _save_bundle(name, model["params"], model["scale"], card, examples)
    sequences, features, targets, channels, units = map(list, zip(*kept))
    return _fit_and_store(
        name, sequences, features, targets, channels, units,
        model["card"].get("sorting_id"), params=model["params"], steps=40,
    )
