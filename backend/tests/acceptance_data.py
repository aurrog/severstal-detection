"""Create 10,000 synthetic line results in the disposable acceptance database."""

import argparse
import json
import os
from uuid import UUID

from sqlalchemy import text

from backend.app.config import database_url
from backend.app.db import connect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id", type=UUID)
    parser.add_argument("batch")
    args = parser.parse_args()
    if not os.getenv("ACCEPTANCE_PROJECT", "").startswith("steelvision-acceptance-"):
        parser.error("Use a dedicated acceptance stack")
    engine = connect(database_url())
    with engine.begin() as conn:
        conn.execute(text("""
            WITH fixture AS (
                INSERT INTO frames (
                    id, source, run_id, sequence_no, received_at, batch_id, path, mime, size_bytes, width, height, sha256
                )
                SELECT gen_random_uuid(), 'line', :run_id, 1000000 + n,
                       now() - make_interval(days => n % 30, mins => 1), :batch,
                       gen_random_uuid()::text || '.png', 'image/png', 1, 1, 1, repeat('a',64)
                FROM generate_series(1, 10000) AS n
                RETURNING id, received_at
            )
            INSERT INTO inspections (
                id, frame_id, status, model_version, threshold, probability, segmentation_status, masks,
                queued_at, available_at, finished_at
            )
            SELECT gen_random_uuid(), id, 'completed', 'acceptance-cnn', 0.5, 0.9, 'completed',
                   CAST(:masks AS json),
                   received_at, received_at, received_at
            FROM fixture
        """), {"run_id": args.run_id, "batch": args.batch,
               "masks": json.dumps([{"class_id": 1, "width": 1, "height": 1, "area_pixels": 1, "area_fraction": 1}])})
    engine.dispose()


if __name__ == "__main__":
    main()
