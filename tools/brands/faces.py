#!/usr/bin/env python3
"""Детекция лиц через YuNet: отсекает портреты и headshot'ы.

Для датасета брендов лица не нужны, а крупные лица — ещё и персональные данные.
"""
import os

import cv2
import numpy as np

MODEL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_detection_yunet.onnx")
_detector = None

# Лицо крупнее 6% площади кадра считаем портретом, а не фоном.
MAX_FACE_AREA = 0.06


def _get_detector():
    global _detector
    if _detector is None:
        _detector = cv2.FaceDetectorYN.create(MODEL, "", (320, 320), 0.6, 0.3, 5000)
    return _detector


def has_prominent_face(content):
    """True, если в кадре есть крупное лицо (портрет/headshot)."""
    try:
        buf = np.frombuffer(content, dtype=np.uint8)
        img = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        if img is None:
            return False
        h, w = img.shape[:2]
        scale = 640 / max(h, w)
        if scale < 1:
            img = cv2.resize(img, (int(w * scale), int(h * scale)))
        h, w = img.shape[:2]
        det = _get_detector()
        det.setInputSize((w, h))
        _, faces = det.detect(img)
        if faces is None:
            return False
        for f in faces:
            if (f[2] * f[3]) / (w * h) > MAX_FACE_AREA:
                return True
        return False
    except Exception:
        return False
