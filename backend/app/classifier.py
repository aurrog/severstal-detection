import math
from hashlib import file_digest
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort


class ImageDecodeError(ValueError):
    pass


class Classifier:
    def __init__(self, path: Path, expected_sha256: str):
        with path.open("rb") as handle:
            if file_digest(handle, "sha256").hexdigest() != expected_sha256:
                raise ValueError("Unexpected ONNX model hash")

        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(path), sess_options=options, providers=["CPUExecutionProvider"],
        )
        inputs = self.session.get_inputs()
        outputs = self.session.get_outputs()
        if (
            len(inputs) != 1 or inputs[0].name != "images" or inputs[0].type != "tensor(float)"
            or inputs[0].shape[1:] != [3, 64, 400]
            or len(outputs) != 1 or outputs[0].name != "logits" or outputs[0].type != "tensor(float)"
        ):
            raise ValueError("Unexpected ONNX model input or output contract")
        self.logit(np.zeros((1, 3, 64, 400), dtype=np.float32))

    def logit(self, batch: np.ndarray) -> float:
        (result,) = self.session.run(["logits"], {"images": batch})
        if result.shape != (1, 1) or not math.isfinite(result[0, 0]):
            raise ValueError("Expected a single finite ONNX logit")
        return float(result[0, 0])

    def predict(self, path: Path) -> float:
        raw = np.frombuffer(path.read_bytes(), dtype=np.uint8)
        image = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if image is None:
            raise ImageDecodeError("OpenCV could not decode the stored image")
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        resized = cv2.resize(rgb, (400, 64))
        batch = resized.transpose(2, 0, 1)[None].astype(np.float32)
        batch /= 255.0
        logit = self.logit(batch)
        exp = math.exp(-abs(logit))
        return 1 / (1 + exp) if logit >= 0 else exp / (1 + exp)
