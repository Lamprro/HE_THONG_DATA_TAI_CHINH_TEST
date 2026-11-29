"""Start the Local AI Lab on 127.0.0.1 (default port 8765)."""
import argparse

import uvicorn

from lab import settings


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--host", default="127.0.0.1")
    args = p.parse_args()
    settings.service_token()  # create the token file on first start
    print(f"Local AI Lab: http://{args.host}:{args.port}  (token: {settings.DATA / 'service_token.txt'})", flush=True)
    uvicorn.run("lab.api:app", host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
