from functools import cached_property
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .inference import decode_image, load_session


class SegmentationModelError(RuntimeError):
    pass


def preprocess(image: np.ndarray) -> np.ndarray:
    # Float-mode Pillow bilinear resize matches the notebook's antialiased tensor resize.
    grayscale = Image.fromarray(image.astype(np.float32) / 255.0)
    resized = grayscale.resize((400, 64), Image.Resampling.BILINEAR)
    return np.asarray(resized)[None, None]


def logits(session, batch: np.ndarray) -> np.ndarray:
    (result,) = session.run(["logits"], {"images": batch})
    if result.shape != (1, 4, 64, 400) or not np.isfinite(result).all():
        raise ValueError("Expected four finite ONNX logit maps")
    return result[0]


class Segmenter:
    def __init__(self, path: Path, expected_sha256: str):
        self.path = path
        self.expected_sha256 = expected_sha256

    @cached_property
    def session(self):
        try:
            session = load_session(self.path, self.expected_sha256, channels=1)
            logits(session, np.zeros((1, 1, 64, 400), dtype=np.float32))
        except Exception as error:
            raise SegmentationModelError("Could not load the assigned segmenter") from error
        return session

    def predict(self, path: Path, threshold: float) -> list[np.ndarray]:
        image = decode_image(path, cv2.IMREAD_GRAYSCALE)
        height, width = image.shape
        probabilities = np.exp(-np.logaddexp(0, -logits(self.session, preprocess(image))))
        return [
            cv2.resize(mask.astype(np.uint8), (width, height), interpolation=cv2.INTER_NEAREST_EXACT)
            for mask in probabilities >= threshold
        ]
