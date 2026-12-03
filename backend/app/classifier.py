import math
from pathlib import Path

import cv2
import numpy as np

from .inference import decode_image, load_session


class Classifier:
    def __init__(self, path: Path, expected_sha256: str):
        self.session = load_session(path, expected_sha256, channels=3)
        self.logit(np.zeros((1, 3, 64, 400), dtype=np.float32))

    def logit(self, batch: np.ndarray) -> float:
        (result,) = self.session.run(["logits"], {"images": batch})
        if result.shape != (1, 1) or not math.isfinite(result[0, 0]):
            raise ValueError("Expected a single finite ONNX logit")
        return float(result[0, 0])

    def predict(self, path: Path) -> float:
        image = decode_image(path, cv2.IMREAD_COLOR)
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (400, 64))
        batch = resized.transpose(2, 0, 1)[None].astype(np.float32)
        batch /= 255.0
        logit = self.logit(batch)
        exp = math.exp(-abs(logit))
        return 1 / (1 + exp) if logit >= 0 else exp / (1 + exp)
