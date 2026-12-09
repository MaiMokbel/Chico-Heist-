"""Talks to Google's Gemini REST API (generateContent). Phase 7.

This is the ONLY file in the game that uses the network, and it knows nothing
about the game itself: it sends text and gets text back.

Rules this file keeps:
    * The API key comes from the GEMINI_API_KEY environment variable or from a
      git-ignored .env file. It is never stored in settings or printed.
    * The key travels only in the request header, never in the URL, and no
      error message ever contains it.
    * ask_gemini() NEVER raises. Every problem (no key, no internet, timeout,
      rate limit, bad reply) comes back as a GeminiResult with an error code,
      so the game can keep running.
    * The actual network call lives in one small function, send_request(),
      which tests replace with a fake. Tests never touch the network.

This code runs on Chico's background thread (see chico.py), never in the
game loop.

Which model can my key use?  Run:   python -m game.gemini_client --check
It lists the models that support generateContent and test-calls the one
selected by GEMINI_MODEL. It never prints the key.
"""

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

from game import settings

# Why a request failed.
ERROR_MISSING_KEY = "missing_key"
ERROR_OFFLINE = "offline"
ERROR_TIMEOUT = "timeout"
ERROR_RATE_LIMITED = "rate_limited"
ERROR_API = "api_error"
ERROR_BAD_RESPONSE = "bad_response"
ERROR_MODEL_NOT_FOUND = "model_not_found"   # HTTP 404: this model can't generateContent for this key

# Short in-game explanations. None of them contain any detail from the request.
ERROR_MESSAGES = {
    ERROR_MISSING_KEY: "Chico's radio is off (no API key). Local commands still work - type 'help'.",
    ERROR_OFFLINE: "Chico can't reach HQ (no internet?). Local commands still work - type 'help'.",
    ERROR_TIMEOUT: "Chico took too long to answer. Try again in a moment.",
    ERROR_RATE_LIMITED: "Chico needs a breather (request limit reached). Try again later.",
    ERROR_API: "Chico's radio crackled (Gemini returned an error). Try again later.",
    ERROR_BAD_RESPONSE: "Chico mumbled something unreadable. Try asking again.",
    ERROR_MODEL_NOT_FOUND: ("Chico's Gemini model isn't available (HTTP 404). "
                            "Run 'python -m game.gemini_client --check' and set GEMINI_MODEL."),
}

API_ROOT = "https://generativelanguage.googleapis.com/v1beta"

PLACEHOLDER_KEYS = {"", "your-key-here"}   # values from .env.example that are not real keys

# The .env file sits in the project folder (next to main.py).
ENV_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env")


@dataclass(frozen=True)
class GeminiResult:
    """What came back from one request. `text` is only set when ok is True."""

    ok: bool
    text: str = ""
    error: str | None = None
    status: int | None = None    # the HTTP status code when the server answered with an error

    @property
    def message(self):
        """A short explanation for the player when the request failed."""
        return ERROR_MESSAGES.get(self.error, "")


# --- Configuration -----------------------------------------------------------------

def read_env_file(path):
    """Read simple KEY=VALUE lines from a .env file. Missing file -> {}.

    Blank lines and lines starting with # are skipped; quotes around a value
    are removed. Nothing is ever printed.
    """
    values = {}
    try:
        with open(path, encoding="utf-8") as env_file:
            lines = env_file.read().splitlines()
    except OSError:
        return values
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, value = line.split("=", 1)
        values[name.strip()] = value.strip().strip('"').strip("'")
    return values


def load_config(environ=None, env_file=ENV_FILE):
    """Return (api_key or None, model). An environment variable beats the .env file."""
    environ = os.environ if environ is None else environ
    file_values = read_env_file(env_file)

    api_key = environ.get("GEMINI_API_KEY") or file_values.get("GEMINI_API_KEY") or ""
    api_key = api_key.strip()
    if api_key in PLACEHOLDER_KEYS:
        api_key = None

    model = normalize_model(environ.get("GEMINI_MODEL") or file_values.get("GEMINI_MODEL")
                            or settings.CHICO_DEFAULT_MODEL)
    return api_key, model


def normalize_model(model):
    """'models/gemini-x' (as the models list writes it) -> 'gemini-x'.

    The URL already contains '/models/', and the name is URL-quoted, so a
    leftover 'models/' prefix would turn into 'models%2F...' and give HTTP 404.
    """
    model = str(model).strip()
    if model.startswith("models/"):
        model = model[len("models/"):]
    return model or settings.CHICO_DEFAULT_MODEL


# --- The request ---------------------------------------------------------------------

def send_request(url, body, headers, timeout):
    """POST `body` (bytes) and return the reply as text. The ONE network call.

    Raises urllib / socket errors on failure; ask_gemini() turns them into
    error codes.
    """
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def build_body(system_text, user_text, response_schema=None, temperature=None):
    """The JSON body for generateContent. Asks Gemini to answer in JSON.

    response_schema / temperature are optional (the level designer uses them). Left
    out, the body is exactly what Chico has always sent.
    """
    body = {
        "systemInstruction": {"parts": [{"text": system_text}]},
        "contents": [{"role": "user", "parts": [{"text": user_text}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.7 if temperature is None else temperature,
        },
    }
    if response_schema is not None:
        body["generationConfig"]["responseSchema"] = response_schema
    return body


def extract_text(raw):
    """Pull the answer text out of a generateContent reply. Raises ValueError if absent."""
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("reply is not a JSON object")
    candidates = data.get("candidates") or []
    if not candidates:
        raise ValueError("reply has no candidates")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    # Some models also return their "thinking" as parts marked thought=True: skip those.
    texts = [part.get("text", "") for part in parts
             if isinstance(part, dict) and not part.get("thought")]
    text = "".join(texts).strip()
    if not text:
        raise ValueError("reply has no text")
    return text


def ask_gemini(system_text, user_text, *, api_key, model,
               timeout=settings.CHICO_TIMEOUT, send=send_request,
               response_schema=None, temperature=None):
    """Send one question to Gemini. Always returns a GeminiResult, never raises."""
    if not api_key:
        return GeminiResult(False, error=ERROR_MISSING_KEY)

    url = settings.CHICO_API_URL.format(model=urllib.parse.quote(normalize_model(model), safe=""))
    headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
    body = json.dumps(build_body(system_text, user_text, response_schema, temperature)).encode("utf-8")

    try:
        raw = send(url, body, headers, timeout)
    except urllib.error.HTTPError as error:          # the server answered with an error code
        if error.code == 429:
            return GeminiResult(False, error=ERROR_RATE_LIMITED, status=429)
        if error.code == 404:
            return GeminiResult(False, error=ERROR_MODEL_NOT_FOUND, status=404)
        return GeminiResult(False, error=ERROR_API, status=error.code)
    except urllib.error.URLError as error:           # never reached the server
        if isinstance(error.reason, TimeoutError):
            return GeminiResult(False, error=ERROR_TIMEOUT)
        return GeminiResult(False, error=ERROR_OFFLINE)
    except TimeoutError:                             # socket.timeout is TimeoutError since 3.10
        return GeminiResult(False, error=ERROR_TIMEOUT)
    except OSError:                                  # connection reset, DNS failure, ...
        return GeminiResult(False, error=ERROR_OFFLINE)
    except Exception:                                # anything else: never crash the game
        return GeminiResult(False, error=ERROR_API)

    try:
        text = extract_text(raw)
    except (ValueError, TypeError, AttributeError, KeyError, IndexError):
        return GeminiResult(False, error=ERROR_BAD_RESPONSE)
    return GeminiResult(True, text=text)


# --- python -m game.gemini_client --check ----------------------------------------------

def fetch_json(url, headers, timeout):
    """GET `url` and return the reply as text. The ONE network call used by --check."""
    request = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read().decode("utf-8")


def list_generate_models(api_key, fetch=fetch_json, timeout=settings.CHICO_TIMEOUT):
    """Return (model names that support generateContent, error text or None).

    Names are returned without the 'models/' prefix. Errors never include the key.
    """
    names, page_token = [], ""
    for _ in range(20):                               # the list comes in pages; never loop forever
        url = f"{API_ROOT}/models?pageSize=1000"
        if page_token:
            url += "&pageToken=" + urllib.parse.quote(page_token, safe="")
        try:
            data = json.loads(fetch(url, {"x-goog-api-key": api_key}, timeout))
        except urllib.error.HTTPError as error:
            return names, f"listing models failed (HTTP {error.code})"
        except (urllib.error.URLError, OSError):
            return names, "listing models failed (no connection or timeout)"
        except Exception:
            return names, "listing models failed (unreadable reply)"
        if not isinstance(data, dict):
            return names, "listing models failed (unreadable reply)"
        for model in data.get("models") or []:
            if isinstance(model, dict) and "generateContent" in (model.get("supportedGenerationMethods") or []):
                names.append(normalize_model(model.get("name", "")))
        page_token = data.get("nextPageToken") or ""
        if not page_token:
            break
    return sorted(set(names)), None


def main(argv=None, environ=None, env_file=ENV_FILE, send=send_request, fetch=fetch_json, out=print):
    """--check: list usable models and test-call the selected one. Returns an exit code."""
    argv = sys.argv[1:] if argv is None else argv
    if "--check" not in argv:
        out("Usage: python -m game.gemini_client --check")
        return 2

    api_key, model = load_config(environ, env_file)
    if not api_key:
        out("No API key found. Set GEMINI_API_KEY (or put it in .env) and try again.")
        return 1
    out("API key: found (not shown).")

    names, problem = list_generate_models(api_key, fetch=fetch)
    if problem:
        out(f"Could not list models: {problem}.")
    else:
        out(f"Models that support generateContent ({len(names)}):")
        for name in names:
            out(f"  {name}")

    out(f"Testing GEMINI_MODEL = {model} ...")
    result = ask_gemini('Reply with exactly this JSON: {"ok": true}', "ping",
                        api_key=api_key, model=model, send=send)
    if result.ok:
        out(f"OK: {model} answered. Chico can use it.")
        return 0
    status = f" (HTTP {result.status})" if result.status else ""
    out(f"FAILED: {result.error}{status}.")
    if names:
        out("Pick a name from the list above and set it, for example:")
        out(f'  $env:GEMINI_MODEL = "{names[0]}"')
    return 1


if __name__ == "__main__":
    sys.exit(main())
