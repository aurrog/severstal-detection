"""Copy a repeatable subset of local photos for the Compose emulator instances."""

import argparse
import filecmp
from os import link
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory

from . import FORMATS

SAMPLES = Path(__file__).resolve().parent / "samples"
LINE_IDS = ("line-1", "line-2")
PHOTOS_PER_LINE = 2


def prepare_samples(source: Path, samples: Path = SAMPLES) -> None:
    required = len(LINE_IDS) * PHOTOS_PER_LINE
    photos = sorted(
        path for path in source.iterdir()
        if path.is_file() and path.suffix.lower() in FORMATS
    )
    if len(photos) < required:
        raise ValueError(f"Нужно минимум {required} файлов JPEG или PNG в {source}")

    destinations = []
    for index, line_id in enumerate(LINE_IDS):
        start = index * PHOTOS_PER_LINE
        folder = samples / line_id
        for photo in photos[start:start + PHOTOS_PER_LINE]:
            target = folder / photo.name
            if not target.exists():
                destinations.append((photo, target))
            elif not filecmp.cmp(photo, target, shallow=False):
                raise ValueError(f"В каталоге снимков уже есть другой файл: {target}")

    for photo, target in destinations:
        target.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(dir=target.parent) as temporary:
            staged = Path(temporary) / target.name
            copyfile(photo, staged)
            link(staged, target)


def main() -> None:
    parser = argparse.ArgumentParser(description="Подготовить снимки для двух эмуляторов")
    parser.add_argument("source", type=Path, help="Каталог с файлами JPEG или PNG")
    args = parser.parse_args()
    try:
        prepare_samples(args.source)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(f"Снимки для обеих линий готовы в {SAMPLES}")


if __name__ == "__main__":
    main()
