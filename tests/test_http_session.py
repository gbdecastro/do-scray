from __future__ import annotations

import unittest

import requests

from diario_oficial.services.http_session import (
    RETRYABLE_STATUS_CODES,
    configure_retries,
)


class HttpSessionTest(unittest.TestCase):
    def test_configure_retries_mounts_same_policy_for_http_and_https(self) -> None:
        session = requests.Session()

        configured = configure_retries(session)

        self.assertIs(configured, session)
        for scheme in ("http://", "https://"):
            retry = session.get_adapter(scheme).max_retries
            self.assertEqual(retry.total, 2)
            self.assertEqual(retry.connect, 2)
            self.assertEqual(retry.read, 2)
            self.assertEqual(retry.status, 2)
            self.assertEqual(retry.backoff_factor, 1)
            self.assertEqual(retry.status_forcelist, RETRYABLE_STATUS_CODES)
            self.assertEqual(retry.allowed_methods, frozenset({"GET", "HEAD"}))
            self.assertTrue(retry.respect_retry_after_header)
            self.assertFalse(retry.raise_on_status)


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
