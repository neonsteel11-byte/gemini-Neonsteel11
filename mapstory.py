"""Standalone entry point for map-story Shorts.

Usage:
    python mapstory.py "Why Denmark owns Greenland" --upload --privacy public
"""
import argparse
import sys

sys.path.insert(0, ".")

from main import run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("topic", help="Map-story topic, e.g. 'Why Denmark owns Greenland'")
    p.add_argument("--upload", action="store_true")
    p.add_argument("--privacy", default="private")
    p.add_argument("--type", default="short")
    args = p.parse_args()
    run(f"MAPSTORY:{args.topic}", args.type, args.upload, args.privacy)


if __name__ == "__main__":
    main()
