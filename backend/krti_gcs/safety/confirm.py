"""Token konfirmasi untuk aksi berbahaya (PRD 6.7, 7.3).

UI meminta token untuk aksi tertentu setelah pengguna mengonfirmasi (dialog / slide-to-confirm),
lalu mengirim token itu bersama perintah. Token sekali pakai, berlaku singkat, dan terikat ke aksi.
Ini mencegah perintah berbahaya terkirim karena klik tak sengaja atau request ganda.
"""
from __future__ import annotations

import secrets
import threading
import time

TOKEN_TTL_S = 20.0

# Aksi yang wajib token. RTL & Land sengaja TIDAK butuh token: satu klik, selalu bisa (PRD 6.7).
GUARDED_ACTIONS = {"arm", "arm_override", "disarm", "emergency_disarm", "emergency_disarm_2", "mode", "takeoff",
                   "auto", "drop", "servo_test", "upload_params", "rollback", "reboot"}


class TokenError(Exception):
    pass


class ConfirmTokens:
    def __init__(self, ttl: float = TOKEN_TTL_S):
        self.ttl = ttl
        self._tokens: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def issue(self, action: str) -> str:
        if action not in GUARDED_ACTIONS:
            raise TokenError(f"aksi tidak dikenal: {action}")
        tok = secrets.token_urlsafe(16)
        with self._lock:
            now = time.time()
            self._tokens = {k: v for k, v in self._tokens.items() if v[1] > now}
            self._tokens[tok] = (action, now + self.ttl)
        return tok

    def consume(self, action: str, token: str | None) -> None:
        if not token:
            raise TokenError(f"aksi '{action}' butuh konfirmasi")
        with self._lock:
            entry = self._tokens.pop(token, None)
        if entry is None:
            raise TokenError("token konfirmasi tidak valid atau sudah dipakai")
        act, exp = entry
        if act != action:
            raise TokenError(f"token untuk '{act}', bukan '{action}'")
        if time.time() > exp:
            raise TokenError("token konfirmasi kedaluwarsa - konfirmasi ulang")
