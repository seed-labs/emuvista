"""LangGraph client for the world's ClockService."""

from datetime import datetime

import requests


class ClockClient:
    def __init__(self, url):
        self._url = url.rstrip('/') + '/time'
        self._client = requests.Session()
        self._client.trust_env = False

    def now(self):
        """Read the shared clock as an aware UTC datetime."""
        response = self._client.get(self._url, timeout=15)
        response.raise_for_status()
        return datetime.fromisoformat(response.json()['time'])
