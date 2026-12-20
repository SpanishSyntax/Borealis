"""External executable plugin: runs any user script/command returning JSON."""

from __future__ import annotations

import json
import logging
import subprocess
from typing import Any, Dict, List, Optional

from borealis.plugins.base import SignalPlugin

logger = logging.getLogger("borealis.plugins.external")


class ExternalScriptPlugin(SignalPlugin):
    """Executes an argv command and merges its JSON stdout dict into the signal bus."""

    network = False

    def __init__(
        self,
        name: str,
        command: List[str],
        ttl: int = 300,
        timeout: float = 5.0,
        description: str = "",
        enabled: bool = True,
        options: Optional[Dict[str, Any]] = None,
    ) -> None:
        self.name = name
        self.command = list(command)
        self.timeout = float(timeout)
        self.description = description or f"External script plugin ({command[0] if command else 'unset'})"
        self.capabilities = ["custom_json"]
        super().__init__(ttl=ttl, enabled=enabled, options=options)

    def fetch(self, context: Dict[str, Any]) -> Dict[str, Any]:
        if not self.command:
            return {"online": False, "error": "empty command"}
        try:
            res = subprocess.run(
                self.command,
                capture_output=True,
                text=True,
                timeout=self.timeout,
            )
            if res.returncode != 0:
                logger.warning(
                    "External plugin '%s' exited %d: %s",
                    self.name,
                    res.returncode,
                    res.stderr.strip(),
                )
                return {"online": False, "returncode": res.returncode}
            payload = json.loads(res.stdout)
            if isinstance(payload, dict):
                payload.setdefault("online", True)
                return payload
            return {"value": payload, "online": True}
        except Exception as exc:
            logger.warning("External plugin '%s' failed: %s", self.name, exc)
            return {"online": False, "error": str(exc)}
