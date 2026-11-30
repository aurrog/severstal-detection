# Production line emulator

Run this ASGI app with `uvicorn line_simulator.app:create_app --factory`.
Each process needs its own `LINE_ID`, `LINE_COMMAND_TOKEN`,
`LINE_CALLBACK_TOKEN` and read-only `LINE_IMAGES_DIR`. Set `LINE_API_URL`
to the backend's base URL. The image directory must contain JPEG or PNG files.

Activation and deactivation use bearer authentication and a backend-supplied
run UUID. After accepting an activation, the process sends its first frame
immediately and continues at `LINE_INTERVAL_SECONDS` (2.5 by default).
It sends frame callbacks and a terminal event using its callback bearer token.
The emulator holds its active run in memory.

To prepare the local Compose image directories, run
`python3 -m line_simulator.prepare_samples /path/to/photos` from the repository
root. The command copies two images per line into `line_simulator/samples`.
