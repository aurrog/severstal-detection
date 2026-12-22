import os
from hashlib import sha256
from pathlib import Path

import cv2
import numpy as np
import onnxruntime as ort


class ImageDecodeError(ValueError):
    pass


def decode_image(path: Path, flags: int) -> np.ndarray:
    raw = np.frombuffer(path.read_bytes(), dtype=np.uint8)
    image = cv2.imdecode(raw, flags)
    if image is None:
        raise ImageDecodeError("OpenCV could not decode the stored image")
    return image


def load_session(path: Path, expected_sha256: str, channels: int) -> ort.InferenceSession:
    model = path.read_bytes()
    if sha256(model).hexdigest() != expected_sha256:
        raise ValueError("Unexpected ONNX model hash")

    provider = os.getenv("ORT_EXECUTION_PROVIDER", "CPUExecutionProvider")
    if provider not in ort.get_available_providers():
        raise ValueError(f"ONNX Runtime provider {provider} is unavailable")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    session = ort.InferenceSession(model, sess_options=options, providers=[provider])
    if session.get_providers()[0] != provider:
        raise ValueError(f"ONNX Runtime could not initialize {provider}")
    inputs = session.get_inputs()
    outputs = session.get_outputs()
    if (
        len(inputs) != 1 or inputs[0].name != "images" or inputs[0].type != "tensor(float)"
        or inputs[0].shape[1:] != [channels, 64, 400]
        or len(outputs) != 1 or outputs[0].name != "logits" or outputs[0].type != "tensor(float)"
    ):
        raise ValueError("Unexpected ONNX model input or output contract")
    return session
