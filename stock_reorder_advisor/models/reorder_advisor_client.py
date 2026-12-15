# -*- coding: utf-8 -*-
"""HTTP client for the reorder-advisor calculation endpoint.

Pure Python (no Odoo model) so it can be unit-tested in isolation. Owns the
transport concerns the architecture doc calls for: timeouts, retries with
backoff, idempotency keys and response validation. It is only ever called from
the scheduled/action job path — never from a ``_compute_*`` or a record read.

The endpoint URL and token are read from the environment by the caller
(``_get_advisor_client``), never hardcoded, logged, or stored in the database.
"""

import json
import time
import uuid

import requests


class ReorderAdvisorError(Exception):
    """A run could not be completed: endpoint unreachable, timed out, or
    returned an invalid response. Raised so the caller can mark the run failed
    and stale the previous results rather than crash the cron."""


class ReorderAdvisorClient:
    def __init__(self, base_url, token='', timeout=30.0, max_retries=3, backoff=2.0):
        self.base_url = base_url.rstrip('/')
        self.token = token or ''
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff

    @staticmethod
    def new_run_id():
        return uuid.uuid4().hex

    def _headers(self):
        headers = {'Content-Type': 'application/json'}
        if self.token:
            headers['Authorization'] = 'Bearer %s' % self.token
        return headers

    def _request(self, method, path, payload=None):
        url = self.base_url + path
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                response = requests.request(
                    method,
                    url,
                    json=payload,
                    headers=self._headers(),
                    timeout=self.timeout,
                )
                if response.status_code in (200, 201, 202):
                    return self._validate_response(response)
                # Client errors are not retried; server errors are.
                if response.status_code < 500:
                    raise ReorderAdvisorError(
                        'endpoint returned HTTP %s: %s'
                        % (response.status_code, response.text[:500])
                    )
                last_error = ReorderAdvisorError(
                    'endpoint returned HTTP %s' % response.status_code
                )
            except ReorderAdvisorError:
                raise
            except requests.exceptions.RequestException as exc:
                last_error = exc
            if attempt < self.max_retries:
                time.sleep(self.backoff * (2 ** attempt))
        raise ReorderAdvisorError(
            'endpoint unreachable after %s attempts: %s'
            % (self.max_retries + 1, last_error)
        )

    @staticmethod
    def _validate_response(response):
        try:
            data = response.json()
        except ValueError:
            raise ReorderAdvisorError('endpoint returned a non-JSON response')
        if not isinstance(data, dict):
            raise ReorderAdvisorError('endpoint returned an unexpected response shape')
        return data

    def request_run(self, payload):
        """POST /reorder-advisor/run. ``payload`` must carry the idempotent
        ``runId``. Returns the JSON response dict."""
        return self._request('POST', '/reorder-advisor/run', payload)

    def get_run(self, run_id):
        """GET /reorder-advisor/run/<run_id>. Returns the JSON run dict."""
        return self._request('GET', '/reorder-advisor/run/%s' % run_id)
