"""知识库持久化任务 Worker。

启动方式：

    python -m app.workers.knowledge
"""

from __future__ import annotations

import argparse
import os
import socket
import time
import uuid

from app.knowledge.ingestion import process_next_job


def run_worker(*, once: bool = False, poll_seconds: float = 1.0) -> None:
    """持续领取并执行知识库任务。

    Args:
        once: 为 True 时最多处理一条任务后退出。
        poll_seconds: 没有任务时的轮询间隔秒数。

    Returns:
        None
    """
    worker_id = (
        f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    )
    while True:
        processed = process_next_job(worker_id)
        if once:
            return
        if not processed:
            time.sleep(max(0.1, poll_seconds))


def main() -> None:
    """解析命令行参数并启动 Worker。"""
    parser = argparse.ArgumentParser(description="知识库清洗与索引 Worker")
    parser.add_argument("--once", action="store_true", help="最多处理一条任务后退出")
    parser.add_argument("--poll-seconds", type=float, default=1.0)
    args = parser.parse_args()
    run_worker(once=args.once, poll_seconds=args.poll_seconds)


if __name__ == "__main__":
    main()
