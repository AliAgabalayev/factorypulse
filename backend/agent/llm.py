"""OpenRouter tool calling and local usage accounting."""

import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
import fcntl
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "backend" / ".runs"
ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"
_AUTO_ONLY_MODELS: set[str] = set()
DEFAULT_MODEL = "openai/gpt-4.1-mini"
LIVE_AUDIT_LIMIT = Decimal("2.50")
MAX_CONCURRENT_REQUESTS = 3
MAX_PROMPT_BYTES = 160_000
MAX_COMPLETION_TOKENS = 3_500


class OpenRouterError(RuntimeError):
    """An OpenRouter failure safe to show to an audit operator."""


class BudgetError(OpenRouterError):
    """The ledger cannot admit another paid request."""


def _dotenv() -> dict[str, str]:
    path = ROOT / ".env"
    if not path.is_file():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip().removeprefix("export ").strip()
        key, separator, value = line.partition("=")
        if not separator or key.strip() not in {"OPENROUTER_API_KEY", "FP_MODEL"}:
            continue
        value = value.strip()
        if value[:1] in {"'", '"'}:
            value = value.partition(value[0])[2].partition(value[0])[0]
        else:
            value = value.split(" #", 1)[0].strip()
        values[key.strip()] = value
    return values


def write_json(path: Path, data: dict) -> None:
    """Publish a complete JSON document so readers never see a partial write."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
            temporary = Path(handle.name)
            json.dump(data, handle, ensure_ascii=False, allow_nan=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class UsageLedger:
    def __init__(self, directory: Path | None = None):
        self.directory = directory if directory is not None else RUNS_DIR
        self.path = self.directory / "ledger.json"

    @contextmanager
    def _locked(self, name: str):
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / name).open("a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    @contextmanager
    def request_slot(self, timeout: float):
        """Allow up to MAX_CONCURRENT_REQUESTS in flight while keeping budget checks atomic."""
        end = monotonic() + timeout
        self.directory.mkdir(parents=True, exist_ok=True)
        acquired = None
        while monotonic() < end and acquired is None:
            for slot in range(MAX_CONCURRENT_REQUESTS):
                handle = (self.directory / f".request.lock.{slot}").open("a", encoding="utf-8")
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    acquired = handle
                    break
                except BlockingIOError:
                    handle.close()
            if acquired is None:
                sleep(0.025)
        if acquired is None:
            raise OpenRouterError("Timed out waiting for an OpenRouter request slot.")
        try:
            remaining = end - monotonic()
            if remaining <= 0:
                raise OpenRouterError("Timed out waiting for an OpenRouter request slot.")
            self.ensure_budget()
            yield remaining
        finally:
            try:
                fcntl.flock(acquired, fcntl.LOCK_UN)
            finally:
                acquired.close()

    def _read(self) -> dict:
        if not self.path.exists():
            return {"total_usd": 0.0, "calls": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            total = Decimal(str(data["total_usd"]))
            if not total.is_finite() or total < 0 or not isinstance(data["calls"], list):
                raise ValueError
        except (KeyError, OSError, ValueError, InvalidOperation, TypeError) as exc:
            raise BudgetError("The OpenRouter usage ledger is unreadable.") from exc
        return data

    def ensure_budget(self) -> None:
        with self._locked(".ledger.lock"):
            data = self._read()
            if not self.path.exists():
                write_json(self.path, data)
            if any(call.get("cost_usd") is None for call in data["calls"]):
                raise BudgetError("A previous OpenRouter response did not include a usable cost.")
            if Decimal(str(data["total_usd"])) > LIVE_AUDIT_LIMIT:
                raise BudgetError("OpenRouter spend is above USD 2.50. Live audits are paused.")

    def record(self, audit_id: str, model: str, response: dict) -> float:
        usage = response.get("usage") or {}
        try:
            cost = Decimal(str(usage.get("cost")))
            if not cost.is_finite() or cost < 0:
                raise InvalidOperation
        except (InvalidOperation, TypeError, AttributeError):
            cost = None
        entry = {
            "at": datetime.now(UTC).isoformat(),
            "audit_id": audit_id,
            "model": model,
            "completion_id": response.get("id"),
            "cost_usd": float(cost) if cost is not None else None,
            "usage": usage,
        }
        with self._locked(".ledger.lock"):
            data = self._read()
            data["calls"].append(entry)
            if cost is not None:
                data["total_usd"] = float(Decimal(str(data["total_usd"])) + cost)
            write_json(self.path, data)
        if cost is None:
            raise BudgetError("OpenRouter did not return a usable cost. Further live calls are paused.")
        return float(cost)

    def total(self, audit_id: str | None = None) -> float:
        with self._locked(".ledger.lock"):
            data = self._read()
        if audit_id is None:
            return data["total_usd"]
        return float(sum(
            (Decimal(str(call["cost_usd"])) for call in data["calls"]
             if call["audit_id"] == audit_id and call["cost_usd"] is not None),
            Decimal(0),
        ))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, new_url):
        # Never forward the authorization header to another origin.
        return None


class OpenRouter:
    def __init__(self, ledger: UsageLedger | None = None):
        local = _dotenv()
        self.model = local.get("FP_MODEL") or os.getenv("FP_MODEL") or DEFAULT_MODEL
        # The repo .env is authoritative: a stale shell-level key must not override it.
        self._api_key = local.get("OPENROUTER_API_KEY") or os.getenv("OPENROUTER_API_KEY")
        self.ledger = ledger if ledger is not None else UsageLedger()

    def check_ready(self) -> None:
        if not self._api_key:
            raise OpenRouterError("OPENROUTER_API_KEY is missing.")
        self.ledger.ensure_budget()

    async def complete(
        self, audit_id: str, messages: list[dict], tools: list[dict], *,
        timeout: float, tool_choice: str | dict = "required",
    ) -> dict:
        payload = {
            "model": self.model,
            "messages": messages,
            "tools": tools,
            "tool_choice": tool_choice,
            "stream": False,
            "max_completion_tokens": MAX_COMPLETION_TOKENS,
            # Leave the gap between the live cutoff and the total budget for one completion.
            "provider": {"require_parameters": True, "max_price": {"prompt": 2, "completion": 12}},
        }
        if tool_choice != "auto" and self.model in _AUTO_ONLY_MODELS:
            payload["tool_choice"] = "auto"
        try:
            return await asyncio.to_thread(self._complete, audit_id, payload, timeout)
        except OpenRouterError as exc:
            # Some providers reject forced tool_choice with 404 "No endpoints found that support the
            # provided 'tool_choice' value". Fall back to "auto"; the loop re-prompts on text replies.
            if payload["tool_choice"] == "auto" or "HTTP 404" not in str(exc):
                raise
            _AUTO_ONLY_MODELS.add(self.model)
            payload["tool_choice"] = "auto"
            return await asyncio.to_thread(self._complete, audit_id, payload, timeout)

    def _complete(self, audit_id: str, payload: dict, timeout: float) -> dict:
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
        if len(body) > MAX_PROMPT_BYTES:
            raise OpenRouterError("The audit exceeded the model request context budget.")
        if not self._api_key:
            raise OpenRouterError("OPENROUTER_API_KEY is missing.")
        request = Request(
            ENDPOINT,
            data=body,
            headers={"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        with self.ledger.request_slot(timeout) as remaining:
            data = self._send(request, remaining)
            self.ledger.record(audit_id, data.get("model") or self.model, data)
        try:
            message = data["choices"][0]["message"]
            if not isinstance(message, dict):
                raise TypeError
            return message
        except (IndexError, KeyError, TypeError):
            raise OpenRouterError("OpenRouter returned no assistant message.") from None

    @staticmethod
    def _send(request: Request, timeout: float) -> dict:
        try:
            with build_opener(_NoRedirect).open(request, timeout=timeout) as response:
                data = json.load(response)
        except HTTPError as exc:
            exc.close()
            raise OpenRouterError(f"OpenRouter returned HTTP {exc.code}.") from None
        except (URLError, OSError):
            raise OpenRouterError("Could not reach OpenRouter.") from None
        except (ValueError, UnicodeError):
            raise OpenRouterError("OpenRouter returned an invalid JSON response.") from None

        if not isinstance(data, dict):
            raise OpenRouterError("OpenRouter returned an invalid completion.")
        if "error" in data and not data.get("usage"):
            raise OpenRouterError("OpenRouter returned a completion error.")
        return data
