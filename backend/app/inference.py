from hashlib import file_digest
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
    with path.open("rb") as handle:
        if file_digest(handle, "sha256").hexdigest() != expected_sha256:
            raise ValueError("Unexpected ONNX model hash")

    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    session = ort.InferenceSession(str(path), sess_options=options, providers=["CPUExecutionProvider"])
    inputs = session.get_inputs()
    outputs = session.get_outputs()
    if (
        len(inputs) != 1 or inputs[0].name != "images" or inputs[0].type != "tensor(float)"
        or inputs[0].shape[1:] != [channels, 64, 400]
        or len(outputs) != 1 or outputs[0].name != "logits" or outputs[0].type != "tensor(float)"
    ):
        raise ValueError("Unexpected ONNX model input or output contract")
    return session
