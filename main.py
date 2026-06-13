from __future__ import annotations

import argparse
from pathlib import Path

from ytremix.config import load_config
from ytremix.pipeline import run_pipeline
from ytremix.utils import setup_logger


def parse_args() -> argparse.Namespace:
    """Parse command-line arguments for the remix pipeline."""
    parser = argparse.ArgumentParser(description="Run the YouTube remix pipeline.")
    parser.add_argument("--niche", default=None, help="Niche key from config.yaml.")
    parser.add_argument("--top", type=int, default=None, help="Number of projects to process.")
    parser.add_argument("--resume", action="store_true", help="Resume from existing manifests when present.")
    parser.add_argument("--config", default="config.yaml", help="Path to the YAML config file.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    logger = setup_logger()
    cfg = load_config(Path(args.config), niche=args.niche, top_n=args.top)
    run_pipeline(cfg, resume=args.resume, logger=logger)


if __name__ == "__main__":
    main()
