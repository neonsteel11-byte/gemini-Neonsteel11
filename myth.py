"""Standalone entry point for mythology explainer Shorts.

Usage:
    python myth.py "What Do Ravana's 10 Heads Really Mean?" --upload --privacy public
"""
import argparse
import sys

sys.path.insert(0, ".")

from main import run


def main():
    p = argparse.ArgumentParser()
    p.add_argument("topic", help="Mythology topic, e.g. \"What Do Ravana's 10 Heads Really Mean?\"")
    p.add_argument("--upload", action="store_true")
    p.add_argument("--privacy", default="private")
    p.add_argument("--type", default="short")
    args = p.parse_args()
    run(f"MYTH:{args.topic}", args.type, args.upload, args.privacy)


if __name__ == "__main__":
    main()
