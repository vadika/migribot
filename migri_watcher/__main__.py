"""Entry point: python -m migri_watcher"""
from .config import load_config
from .watcher import run


def main():
    cfg = load_config()
    run(cfg)


if __name__ == "__main__":
    main()
