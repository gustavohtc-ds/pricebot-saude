from __future__ import annotations

import base64
import json
import os
import subprocess
from dataclasses import dataclass
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from .errors import AccessRestricted


@dataclass(frozen=True, slots=True)
class HttpResponse:
    url: str
    status: int
    body: bytes
    content_type: str

    def text(self) -> str:
        return self.body.decode("utf-8", errors="replace")


class SafeHttpClient:
    """Cliente simples que interrompe a coleta diante de restrições."""

    DEFAULT_USER_AGENT = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/126.0 Safari/537.36"
    )

    BLOCK_MARKERS = (
        b"cf-chl-",
        b"access denied",
        b"acesso negado",
        b"ative o javascript",
        b"__host-eg_ok",
        b"<title>verificando",
    )

    def __init__(
        self,
        user_agent: str = DEFAULT_USER_AGENT,
        timeout: float = 20,
        transport: str = "urllib",
    ) -> None:
        self.user_agent = user_agent
        self.timeout = timeout
        self.transport = transport

    def get(self, url: str, accept: str = "application/json,text/html") -> HttpResponse:
        if self.transport == "powershell":
            return self._get_with_powershell(url, accept)
        request = Request(url, headers={
            "User-Agent": self.user_agent,
            "Accept": accept,
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                body = response.read()
                final_url = response.geturl()
                status = response.status
                content_type = response.headers.get_content_type()
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                raise AccessRestricted(f"Acesso interrompido pelo servidor (HTTP {exc.code}).") from exc
            raise
        lowered = body[:250_000].lower()
        if "/login" in final_url.lower() or any(marker in lowered for marker in self.BLOCK_MARKERS):
            raise AccessRestricted("Acesso exige login, CAPTCHA ou foi bloqueado; coleta interrompida.")
        return HttpResponse(final_url, status, body, content_type)

    def post_json(self, url: str, payload: dict, accept: str = "*/*") -> HttpResponse:
        body = json.dumps(payload).encode("utf-8")
        if self.transport == "powershell":
            return self._post_json_with_powershell(url, accept, body.decode("utf-8"))
        request = Request(url, data=body, headers={
            "User-Agent": self.user_agent,
            "Accept": accept,
            "Content-Type": "application/json",
            "Accept-Language": "pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7",
        })
        try:
            with urlopen(request, timeout=self.timeout) as response:
                response_body = response.read()
                final_url = response.geturl()
                status = response.status
                content_type = response.headers.get_content_type()
        except HTTPError as exc:
            if exc.code in {401, 403, 429}:
                raise AccessRestricted(f"Acesso interrompido pelo servidor (HTTP {exc.code}).") from exc
            raise
        lowered = response_body[:250_000].lower()
        if "/login" in final_url.lower() or any(marker in lowered for marker in self.BLOCK_MARKERS):
            raise AccessRestricted("Acesso exige login, CAPTCHA ou foi bloqueado; coleta interrompida.")
        return HttpResponse(final_url, status, response_body, content_type)

    def _get_with_powershell(self, url: str, accept: str) -> HttpResponse:
        script = r"""
$ErrorActionPreference = 'Stop'
$headers = @{
  'User-Agent' = $env:PRICEBOT_USER_AGENT
  'Accept' = $env:PRICEBOT_ACCEPT
  'Accept-Language' = 'pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7'
}
try {
  $response = Invoke-WebRequest -UseBasicParsing -Uri $env:PRICEBOT_URL -Headers $headers -TimeoutSec ([int]$env:PRICEBOT_TIMEOUT)
  $contentType = $response.BaseResponse.ContentType
  if (-not $contentType) { $contentType = $response.Headers['Content-Type'] }
  $result = [pscustomobject]@{
    url = $response.BaseResponse.ResponseUri.AbsoluteUri
    status = [int]$response.StatusCode
    content_type = $contentType
    body_b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($response.Content))
  }
  $result | ConvertTo-Json -Compress
} catch {
  $status = 0
  if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
  [Console]::Error.WriteLine("HTTP_STATUS:$status")
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 22
}
"""
        env = os.environ.copy()
        env.update({
            "PRICEBOT_URL": url,
            "PRICEBOT_ACCEPT": accept,
            "PRICEBOT_USER_AGENT": self.user_agent,
            "PRICEBOT_TIMEOUT": str(max(1, int(self.timeout))),
        })
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", script],
            capture_output=True,
            env=env,
            text=True,
            timeout=self.timeout + 5,
            check=False,
        )
        if completed.returncode != 0:
            if "HTTP_STATUS:401" in completed.stderr or "HTTP_STATUS:403" in completed.stderr or "HTTP_STATUS:429" in completed.stderr:
                status = completed.stderr.split("HTTP_STATUS:", 1)[1].splitlines()[0]
                raise AccessRestricted(f"Acesso interrompido pelo servidor (HTTP {status}).")
            raise ConnectionError(completed.stderr.strip() or "Falha ao consultar via PowerShell.")
        payload = json.loads(completed.stdout)
        body = base64.b64decode(payload["body_b64"])
        final_url = str(payload.get("url") or url)
        content_type = str(payload.get("content_type") or "text/html").split(";", 1)[0]
        lowered = body[:250_000].lower()
        if "/login" in final_url.lower() or any(marker in lowered for marker in self.BLOCK_MARKERS):
            raise AccessRestricted("Acesso exige login, CAPTCHA ou foi bloqueado; coleta interrompida.")
        return HttpResponse(final_url, int(payload.get("status") or 200), body, content_type)

    def _post_json_with_powershell(self, url: str, accept: str, body: str) -> HttpResponse:
        script = r"""
$ErrorActionPreference = 'Stop'
$headers = @{
  'User-Agent' = $env:PRICEBOT_USER_AGENT
  'Accept' = $env:PRICEBOT_ACCEPT
  'Content-Type' = 'application/json'
  'Accept-Language' = 'pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7'
  'Referer' = $env:PRICEBOT_REFERER
}
try {
  $response = Invoke-WebRequest -UseBasicParsing -Uri $env:PRICEBOT_URL -Method Post -Headers $headers -Body $env:PRICEBOT_BODY -TimeoutSec ([int]$env:PRICEBOT_TIMEOUT)
  $contentType = $response.BaseResponse.ContentType
  if (-not $contentType) { $contentType = $response.Headers['Content-Type'] }
  $result = [pscustomobject]@{
    url = $response.BaseResponse.ResponseUri.AbsoluteUri
    status = [int]$response.StatusCode
    content_type = $contentType
    body_b64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($response.Content))
  }
  $result | ConvertTo-Json -Compress
} catch {
  $status = 0
  if ($_.Exception.Response) { $status = [int]$_.Exception.Response.StatusCode }
  [Console]::Error.WriteLine("HTTP_STATUS:$status")
  [Console]::Error.WriteLine($_.Exception.Message)
  exit 22
}
"""
        env = os.environ.copy()
        env.update({
            "PRICEBOT_URL": url,
            "PRICEBOT_ACCEPT": accept,
            "PRICEBOT_USER_AGENT": self.user_agent,
            "PRICEBOT_TIMEOUT": str(max(1, int(self.timeout))),
            "PRICEBOT_BODY": body,
            "PRICEBOT_REFERER": f"{url.split('/graphql', 1)[0]}/",
        })
        completed = subprocess.run(
            ["powershell.exe", "-NoProfile", "-Command", script],
            capture_output=True,
            env=env,
            text=True,
            timeout=self.timeout + 5,
            check=False,
        )
        if completed.returncode != 0:
            if "HTTP_STATUS:401" in completed.stderr or "HTTP_STATUS:403" in completed.stderr or "HTTP_STATUS:429" in completed.stderr:
                status = completed.stderr.split("HTTP_STATUS:", 1)[1].splitlines()[0]
                raise AccessRestricted(f"Acesso interrompido pelo servidor (HTTP {status}).")
            raise ConnectionError(completed.stderr.strip() or "Falha ao consultar via PowerShell.")
        payload = json.loads(completed.stdout)
        response_body = base64.b64decode(payload["body_b64"])
        final_url = str(payload.get("url") or url)
        content_type = str(payload.get("content_type") or "application/json").split(";", 1)[0]
        lowered = response_body[:250_000].lower()
        if "/login" in final_url.lower() or any(marker in lowered for marker in self.BLOCK_MARKERS):
            raise AccessRestricted("Acesso exige login, CAPTCHA ou foi bloqueado; coleta interrompida.")
        return HttpResponse(final_url, int(payload.get("status") or 200), response_body, content_type)
