"""Google Drive access: rclone moves files, the Drive API sets who can open them.

Never use `rclone link` here. For Google Drive it ignores --unlink and turns
sharing ON, so it cannot be used to withdraw a file.
"""
import json
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request

API = "https://www.googleapis.com/drive/v3/files/"
RETRY_REASONS = ("rateLimitExceeded", "userRateLimitExceeded", "backendError")


class DriveError(Exception):
    pass


def rclone(*args):
    result = subprocess.run(["rclone", *args], stdin=subprocess.DEVNULL, capture_output=True,
                            text=True, errors="replace")
    if result.returncode:
        lines = result.stderr.strip().splitlines()
        raise DriveError(lines[-1] if lines else f"rclone exit code {result.returncode}")
    return result.stdout


class Sharing:
    """Turn 'Anyone with the link, Viewer' on or off for one file at a time."""

    def __init__(self, remote):
        self.remote, self.token = remote, None

    def _sign_in(self):
        # Any request makes rclone renew an expired token. It is only kept in memory here.
        rclone("lsf", "--max-depth", "1", f"{self.remote}:")
        section = json.loads(rclone("config", "dump")).get(self.remote, {})
        try:
            if section["type"] != "drive":
                raise DriveError(f"rclone remote {self.remote!r} is not a Google Drive")
            self.token = json.loads(section["token"])["access_token"]
        except (KeyError, ValueError):
            raise DriveError(f"rclone remote {self.remote!r} has no Google sign-in token") from None

    def _request(self, method, path, body=None, **query):
        url = API + path + "?" + urllib.parse.urlencode({"supportsAllDrives": "true", **query})
        renewed = self.token is None
        if renewed:
            self._sign_in()
        for attempt in range(6):
            request = urllib.request.Request(
                url, method=method, data=json.dumps(body).encode() if body else None,
                headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(request, timeout=60) as response:
                    return json.loads(response.read() or b"{}")
            except urllib.error.HTTPError as error:
                text = error.read().decode("utf-8", "replace")
                if error.code == 401 and not renewed:
                    renewed = True
                    self._sign_in()
                    continue
                if attempt < 5 and (error.code == 429 or error.code >= 500
                                    or any(f'"{r}"' in text for r in RETRY_REASONS)):
                    time.sleep(2 ** attempt)
                    continue
                try:
                    text = json.loads(text)["error"]["message"]
                except (ValueError, KeyError, TypeError):
                    text = text[:200]
                raise DriveError(f"Google Drive: {error.code} {text}") from None
            except OSError as error:
                raise DriveError(f"Google Drive: {error}") from None
        raise DriveError("Google Drive: too many retries")

    def public(self, file_id):
        """Return the permissions that let anyone open the file."""
        found = self._request("GET", f"{file_id}/permissions", pageSize=100,
                              fields="permissions(id,type,role)")
        return [p for p in found.get("permissions", []) if p["type"] == "anyone"]

    def set(self, file_id, shared):
        """Share or stop sharing one file, then read the result back."""
        current = self.public(file_id)
        if shared and [p["role"] for p in current] == ["reader"]:
            return
        if not shared and not current:
            return
        problem = None
        for permission in current:
            try:
                self._request("DELETE", f"{file_id}/permissions/{permission['id']}")
            except DriveError as error:  # inherited permissions cannot be removed from the file
                problem = error
        if shared:
            self._request("POST", f"{file_id}/permissions",
                          {"type": "anyone", "role": "reader", "allowFileDiscovery": False})
        roles = [p["role"] for p in self.public(file_id)]
        if roles != (["reader"] if shared else []):
            raise DriveError("sharing was not changed; the file may inherit public access from its "
                             f"folder, which must be private{f' ({problem})' if problem else ''}")
