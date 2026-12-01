"""Run the Byte API with a simulated robot.

    python run_mock.py             # http://localhost:8000
    python run_mock.py --port 8080

--host 0.0.0.0 (the default) lets phones on the same network connect.
"""

import argparse

import uvicorn

from byte_server.app import create_app
from byte_server.mock_robot import MockRobot


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--tick", type=float, default=1.0, help="seconds per simulation step")
    args = parser.parse_args()

    app = create_app(MockRobot(tick_seconds=args.tick))
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
