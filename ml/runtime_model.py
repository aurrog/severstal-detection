from pathlib import Path
from random import sample
from time import perf_counter

import cv2
import numpy as np
import onnxruntime as ort


n = 48
batch_sizes = (1, 2, 4, 8)

ml_dir = Path(__file__).resolve().parent
images_dir = ml_dir / "data/severstal-steel-defect-detection/test_images"
image_paths = sample(list(images_dir.glob("*.jpg")), n)

model_path = ml_dir / "models/baseline_cnn_classifier/model.onnx"
session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
input_name = session.get_inputs()[0].name

# Прогреваем файловый кэш для всех размеров батча.
for path in image_paths:
    path.read_bytes()

print(f"CPU, {n} случайных снимков")
for batch_size in batch_sizes:
    warmup = np.zeros((batch_size, 3, 64, 400), dtype=np.float32)
    session.run(None, {input_name: warmup})
    print(f"\nРазмер батча — {batch_size}")
    preprocess_total = 0.0
    inference_total = 0.0

    for offset in range(0, n, batch_size):
        batch_paths = image_paths[offset:offset + batch_size]
        start = perf_counter()
        batch = np.empty((len(batch_paths), 3, 64, 400), dtype=np.float32)
        for index, path in enumerate(batch_paths):
            image = cv2.imread(str(path))
            image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            image = cv2.resize(image, (400, 64))
            batch[index] = image.transpose(2, 0, 1)
        batch /= 255.0

        inputs = {input_name: batch}
        inference_start = perf_counter()
        session.run(None, inputs)
        end = perf_counter()

        preprocess_ms = (inference_start - start) * 1000
        inference_ms = (end - inference_start) * 1000
        preprocess_total += preprocess_ms
        inference_total += inference_ms
        names = ", ".join(path.name for path in batch_paths)
        print(
            f"{names} — обработка {preprocess_ms:.2f} мс, "
            f"инференс {inference_ms:.2f} мс, всего {preprocess_ms + inference_ms:.2f} мс"
        )

    total = preprocess_total + inference_total
    print(f"Все {n} снимков — {total:.2f} мс")
    print(
        f"В среднем на снимок — обработка {preprocess_total / n:.2f} мс, "
        f"инференс {inference_total / n:.2f} мс, всего {total / n:.2f} мс"
    )
