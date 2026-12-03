from pathlib import Path
from shutil import rmtree
from uuid import UUID

import numpy as np
from PIL import Image


def mask_directory(root: Path, inspection_id: UUID, artifact: UUID) -> Path:
    return root / str(inspection_id) / str(artifact)


def save_masks(directory: Path, masks: list[np.ndarray]) -> list[dict]:
    directory.mkdir(parents=True, exist_ok=False)
    layers = []
    try:
        for class_id, mask in enumerate(masks, start=1):
            height, width = mask.shape
            area = int(np.count_nonzero(mask))
            Image.fromarray(mask * 255).save(directory / f"{class_id}.png")
            layers.append({
                "class_id": class_id, "width": width, "height": height,
                "area_pixels": area, "area_fraction": area / mask.size,
            })
    except Exception:
        rmtree(directory, ignore_errors=True)
        raise
    return layers
