"""python -m batch_app <명령> — 명령 목록은 batch_app/cli.py"""
import asyncio
import sys

from batch_app.cli import main

sys.exit(asyncio.run(main()))
