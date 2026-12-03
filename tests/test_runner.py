from __future__ import annotations

import json
import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from diario_oficial import runner
from tests.support import MemoryNotifier, MemoryStateStore


class RunnerTest(unittest.TestCase):
    def test_setup_logging_calls_basic_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_file = Path(tmpdir) / "app.log"
            with patch.object(logging, "basicConfig") as basic_config, patch.object(
                logging, "FileHandler", return_value=object()
            ):
                runner.setup_logging(log_file)

            basic_config.assert_called_once()
            kwargs = basic_config.call_args.kwargs
            self.assertEqual(kwargs["level"], logging.INFO)
            self.assertEqual(len(kwargs["handlers"]), 2)

    def test_run_crawler_success_and_failure(self) -> None:
        class FakeSession:
            def __init__(self) -> None:
                self.headers: dict[str, str] = {}

        class SuccessCrawler:
            def __init__(self, **kwargs) -> None:
                self.kwargs = kwargs

            def run(self, force: bool = False) -> dict[str, int]:
                self.force = force
                return {"processed": 1, "skipped": 0, "match": 1, "no_match": 0}

        class FailureCrawler:
            def __init__(self, **kwargs) -> None:
                self.kwargs = kwargs

            def run(self, force: bool = False) -> dict[str, int]:
                raise requests.RequestException("boom")

        notifier_instances: list[MemoryNotifier] = []

        def notifier_factory(*args, **kwargs):
            notifier = MemoryNotifier()
            notifier_instances.append(notifier)
            return notifier

        store_instances: list[MemoryStateStore] = []

        def store_factory(state_file: Path):
            store = MemoryStateStore()
            store.state_file = state_file  # type: ignore[attr-defined]
            store_instances.append(store)
            return store

        with tempfile.TemporaryDirectory() as tmpdir, patch.dict(
            "os.environ", {"DO_SCRAY_DURABLE_NOTIFICATIONS": "0"}
        ), patch.object(runner, "setup_logging"), patch.object(
            runner.requests, "Session", return_value=FakeSession()
        ), patch.object(runner, "configure_retries", side_effect=lambda session: session), patch.object(
            runner, "TelegramNotifier", side_effect=notifier_factory
        ), patch.object(
            runner, "JsonStateStore", side_effect=store_factory
        ):
            output_dir = Path(tmpdir) / "out"
            state_file = Path(tmpdir) / "state.json"
            log_file = Path(tmpdir) / "log.txt"

            success = runner.run_crawler(
                SuccessCrawler,
                base_url="https://example.com",
                output_dir=output_dir,
                state_file=state_file,
                log_file=log_file,
                user_agent="UA",
                force=True,
                crawler_kwargs={"extra": "value"},
            )

            self.assertEqual(success, 0)
            self.assertEqual(len(notifier_instances), 1)
            self.assertEqual(notifier_instances[0].closed, 1)
            self.assertEqual(store_instances[0].state_file, state_file)  # type: ignore[attr-defined]

            failure = runner.run_crawler(
                FailureCrawler,
                base_url="https://example.com",
                output_dir=output_dir,
                state_file=state_file,
                log_file=log_file,
                user_agent="UA",
            )

            self.assertEqual(failure, 1)
            self.assertEqual(len(notifier_instances), 2)
            self.assertEqual(notifier_instances[1].closed, 1)

    def test_run_crawler_writes_result_metrics(self) -> None:
        class FakeSession:
            def __init__(self) -> None:
                self.headers: dict[str, str] = {}

        class MetricsCrawler:
            def __init__(self, **kwargs) -> None:
                pass

            def run(self, force: bool = False) -> dict[str, int]:
                return {
                    "processed": 3,
                    "skipped": 2,
                    "match": 1,
                    "no_match": 2,
                    "errors": 0,
                }

        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            result_file = root / "nested" / "result.json"
            notifier = MemoryNotifier()
            with patch.dict(
                "os.environ",
                {
                    "DO_SCRAY_DURABLE_NOTIFICATIONS": "0",
                    "DO_SCRAY_RESULT": str(result_file),
                },
                clear=True,
            ), patch.object(runner, "setup_logging"), patch.object(
                runner.requests, "Session", return_value=FakeSession()
            ), patch.object(
                runner, "configure_retries", side_effect=lambda session: session
            ), patch.object(
                runner, "TelegramNotifier", return_value=notifier
            ):
                status = runner.run_crawler(
                    MetricsCrawler,
                    base_url="https://example.com",
                    output_dir=root / "out",
                    state_file=root / "state.json",
                    log_file=root / "crawler.log",
                    user_agent="UA",
                )

                with patch.object(Path, "write_text", side_effect=OSError("disk full")):
                    failed_status = runner.run_crawler(
                        MetricsCrawler,
                        base_url="https://example.com",
                        output_dir=root / "out",
                        state_file=root / "state.json",
                        log_file=root / "crawler.log",
                        user_agent="UA",
                    )

            self.assertEqual(status, 0)
            self.assertEqual(failed_status, 1)
            self.assertEqual(notifier.closed, 2)
            self.assertEqual(
                json.loads(result_file.read_text(encoding="utf-8")),
                {
                    "processed": 3,
                    "skipped": 2,
                    "match": 1,
                    "no_match": 2,
                    "errors": 0,
                },
            )
