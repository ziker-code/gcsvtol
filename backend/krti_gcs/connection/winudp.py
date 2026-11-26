"""Perbaikan UDP khusus Windows.

Di Windows, jika kita mengirim UDP ke port yang sedang tidak terbuka (mis. ESP32 sedang reboot,
atau GCS sempat ditutup), sistem menerima ICMP "port unreachable" lalu recvfrom() berikutnya melempar
ConnectionResetError (WSAECONNRESET 10054). Error ini terus menumpuk selama pihak lain mati dan
membuat link UDP terlihat macet. Solusi standar: matikan SIO_UDP_CONNRESET pada socket.
Python tidak menyediakan konstanta ini, jadi dipanggil lewat WSAIoctl (ctypes).
"""
from __future__ import annotations

import socket
import sys

SIO_UDP_CONNRESET = 0x9800000C


def disable_udp_connreset(sock: socket.socket) -> bool:
    if sys.platform != "win32" or sock.type != socket.SOCK_DGRAM:
        return False
    try:
        import ctypes
        from ctypes import wintypes

        ws2 = ctypes.windll.ws2_32
        ws2.WSAIoctl.argtypes = [ctypes.c_size_t, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD,
                                 ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
                                 ctypes.c_void_p, ctypes.c_void_p]
        flag = wintypes.BOOL(False)
        ret = wintypes.DWORD(0)
        rc = ws2.WSAIoctl(sock.fileno(), SIO_UDP_CONNRESET, ctypes.byref(flag), ctypes.sizeof(flag),
                          None, 0, ctypes.byref(ret), None, None)
        return rc == 0
    except Exception:  # noqa: BLE001 - perbaikan opsional
        return False
