"""Standalone entry point for 3D-style engineering explainer Shorts.

Usage:
    python engineer.py "Why don't bridges touch their pillars?" --upload --privacy public
"""
import argparse
import sys

sys.path.insert(0, ".")

from main import run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("topic", help="Engineering topic, e.g. \"Why don't bridges touch their pillars?\"")
    p.add_argument("--upload", action="store_true")
    p.add_argument("--privacy", default="private")
    p.add_argument("--type", default="short")
    args = p.parse_args()
    run(f"ENGINEER:{args.topic}", args.type, args.upload, args.privacy)


if __name__ == "__main__":
    main()
