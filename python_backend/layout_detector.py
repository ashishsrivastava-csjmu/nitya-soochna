# Nitya Soochna (नित्य सूचना) - daily newspaper clipping service for institutions
# Copyright (C) 2025-2026 Ashish Kumar Srivastava, Central Library, Chhatrapati Shahu Ji Maharaj University, Kanpur
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# This program is free software: you can redistribute it and/or modify it under the terms of the
# GNU Affero General Public License as published by the Free Software Foundation, either version 3
# of the License, or (at your option) any later version. It is distributed WITHOUT ANY WARRANTY;
# see the LICENSE file for details.
"""YOLOv8 ONNX Layout Detector for Newspaper Broadsheets."""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any
import numpy as np

# Ensure ONNX Runtime is imported as early as possible
try:
    import onnxruntime as ort
except ImportError:
    ort = None

try:
    from PIL import Image
except ImportError:
    Image = None

MODEL_SIZE = 1024
SCORE_THRESHOLD = 0.25
IOU_THRESHOLD = 0.45

AMAR_UJALA_CLASSES = ["article", "ad"]
AMRIT_VICHAR_CLASSES = ["article", "brief", "ad", "notice", "page_header", "photo", "misc"]

_sessions: dict[str, Any] = {}


def get_session(model_path: Path) -> Any:
    if ort is None:
        raise RuntimeError("onnxruntime is not installed in Python environment")
    path_str = str(model_path.resolve())
    if path_str not in _sessions:
        _sessions[path_str] = ort.InferenceSession(path_str, providers=["CPUExecutionProvider"])
    return _sessions[path_str]


def iou(a: dict[str, float], b: dict[str, float]) -> float:
    x0 = max(a["x0"], b["x0"])
    y0 = max(a["y0"], b["y0"])
    x1 = min(a["x1"], b["x1"])
    y1 = min(a["y1"], b["y1"])
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area_a = (a["x1"] - a["x0"]) * (a["y1"] - a["y0"])
    area_b = (b["x1"] - b["x0"]) * (b["y1"] - b["y0"])
    return intersection / max(1.0, area_a + area_b - intersection)


def sigmoid(val: float) -> float:
    return 1.0 / (1.0 + math.exp(-val))


def nms(detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    kept: list[dict[str, Any]] = []
    by_class: dict[int, list[dict[str, Any]]] = {}

    for item in detections:
        cid = item["classId"]
        if cid not in by_class:
            by_class[cid] = []
        by_class[cid].append(item)

    for group in by_class.values():
        group.sort(key=lambda d: d["confidence"], reverse=True)
        while group:
            current = group.pop(0)
            kept.append(current)
            group = [item for item in group if iou(current["bbox"], item["bbox"]) <= IOU_THRESHOLD]

    kept.sort(key=lambda d: (d["bbox"]["y0"], d["bbox"]["x0"]))
    return kept


def detect_layout(
    pil_image: Image.Image,
    model_path: Path,
    class_names: list[str],
) -> list[dict[str, Any]]:
    if ort is None or Image is None:
        raise RuntimeError("onnxruntime and Pillow are required for layout detection")

    width, height = pil_image.size
    scale = MODEL_SIZE / max(width, height)
    resized_w = max(1, int(round(width * scale)))
    resized_h = max(1, int(round(height * scale)))
    pad_x = (MODEL_SIZE - resized_w) // 2
    pad_y = (MODEL_SIZE - resized_h) // 2

    # Resize and letterbox pad to 1024x1024 with gray fill (114, 114, 114)
    resized = pil_image.resize((resized_w, resized_h), Image.Resampling.BILINEAR)
    padded = Image.new("RGB", (MODEL_SIZE, MODEL_SIZE), (114, 114, 114))
    padded.paste(resized, (pad_x, pad_y))

    # Convert to CHW float32 normalized [0, 1]
    img_array = np.array(padded, dtype=np.float32) / 255.0
    img_array = np.transpose(img_array, (2, 0, 1))  # HWC -> CHW
    img_tensor = np.expand_dims(img_array, axis=0)   # 1, C, H, W

    session = get_session(model_path)
    input_name = session.get_inputs()[0].name
    output_name = session.get_outputs()[0].name
    outputs = session.run([output_name], {input_name: img_tensor})
    raw_out = outputs[0]  # Shape: (1, 4 + num_classes, num_candidates) or (1, num_candidates, 4 + num_classes)

    shape = raw_out.shape
    if len(shape) == 3 and shape[1] == 4 + len(class_names):
        channels_first = True
        num_candidates = shape[2]
        data = raw_out[0]
    else:
        channels_first = False
        num_candidates = shape[1]
        data = raw_out[0]

    def value_at(cand_idx: int, channel: int) -> float:
        if channels_first:
            return float(data[channel, cand_idx])
        return float(data[cand_idx, channel])

    detections: list[dict[str, Any]] = []
    for cand in range(num_candidates):
        cx = value_at(cand, 0)
        cy = value_at(cand, 1)
        bw = value_at(cand, 2)
        bh = value_at(cand, 3)

        best_score = -float("inf")
        best_cid = 0
        for cid in range(len(class_names)):
            score = value_at(cand, 4 + cid)
            if score > best_score:
                best_score = score
                best_cid = cid

        conf = best_score if (0.0 <= best_score <= 1.0) else sigmoid(best_score)
        if conf < SCORE_THRESHOLD or bw <= 0 or bh <= 0:
            continue

        x0 = max(0.0, (cx - bw / 2.0 - pad_x) / scale)
        y0 = max(0.0, (cy - bh / 2.0 - pad_y) / scale)
        x1 = min(float(width), (cx + bw / 2.0 - pad_x) / scale)
        y1 = min(float(height), (cy + bh / 2.0 - pad_y) / scale)

        if x1 <= x0 or y1 <= y0:
            continue

        detections.append({
            "classId": best_cid,
            "className": class_names[best_cid],
            "confidence": conf,
            "bbox": {"x0": round(x0, 1), "y0": round(y0, 1), "x1": round(x1, 1), "y1": round(y1, 1)},
        })

    return nms(detections)
