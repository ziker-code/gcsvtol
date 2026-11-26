"""Parser stream base RTK & pembungkus GPS_RTCM_DATA (PRD R-02, 6.4).

Base Here+ (u-blox M8P) via USB mengirim campuran frame RTCM3 dan UBX. `StreamSplitter`
memisahkan keduanya. Frame RTCM3 dibungkus ke pesan MAVLink GPS_RTCM_DATA:
- data maks 180 byte per pesan;
- jika > 180 byte → dipecah (maks 4 fragmen), flags: bit0 = terfragmentasi,
  bit1-2 = id fragmen, bit3-7 = nomor urut (sequence) 5 bit;
- jika panjang kelipatan 180 tepat, dikirim fragmen kosong penutup agar penerima tahu selesai
  (ArduPilot menganggap fragmen < 180 byte sebagai fragmen terakhir).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

RTCM_PREAMBLE = 0xD3
UBX_SYNC = b"\xb5\x62"
MAX_FRAGMENT = 180
MAX_FRAGMENTS = 4


def crc24q(data: bytes) -> int:
    crc = 0
    for b in data:
        crc ^= b << 16
        for _ in range(8):
            crc <<= 1
            if crc & 0x1000000:
                crc ^= 0x1864CFB
    return crc & 0xFFFFFF


def rtcm_message_type(frame: bytes) -> int:
    """Tipe pesan RTCM3 = 12 bit pertama payload."""
    if len(frame) < 6:
        return -1
    return (frame[3] << 4) | (frame[4] >> 4)


def build_rtcm_frame(msg_type: int, body: bytes = b"") -> bytes:
    """Buat frame RTCM3 valid (dipakai untuk tes)."""
    payload = bytes([(msg_type >> 4) & 0xFF, ((msg_type & 0x0F) << 4)]) + body
    head = bytes([RTCM_PREAMBLE, (len(payload) >> 8) & 0x03, len(payload) & 0xFF])
    crc = crc24q(head + payload)
    return head + payload + crc.to_bytes(3, "big")


def ubx_checksum(data: bytes) -> bytes:
    a = b = 0
    for x in data:
        a = (a + x) & 0xFF
        b = (b + a) & 0xFF
    return bytes([a, b])


def build_ubx(cls: int, mid: int, payload: bytes = b"") -> bytes:
    body = bytes([cls, mid]) + struct.pack("<H", len(payload)) + payload
    return UBX_SYNC + body + ubx_checksum(body)


@dataclass
class UbxMessage:
    cls: int
    id: int
    payload: bytes


class StreamSplitter:
    """Pisahkan byte stream menjadi frame RTCM3 (bytes) dan pesan UBX (UbxMessage)."""

    def __init__(self) -> None:
        self.buf = bytearray()
        self.crc_errors = 0

    def feed(self, data: bytes) -> list[bytes | UbxMessage]:
        self.buf.extend(data)
        out: list[bytes | UbxMessage] = []
        while True:
            # cari awal frame terdekat
            i_r = self.buf.find(bytes([RTCM_PREAMBLE]))
            i_u = self.buf.find(UBX_SYNC)
            cands = [i for i in (i_r, i_u) if i >= 0]
            if not cands:
                # Sisakan byte terakhir jika itu awal sync UBX yang terpotong di batas pembacaan.
                keep = self.buf[-1:] == UBX_SYNC[:1]
                del self.buf[:len(self.buf) - (1 if keep else 0)]
                break
            start = min(cands)
            if start:
                del self.buf[:start]
            if self.buf[:2] == UBX_SYNC:
                if len(self.buf) < 8:
                    break
                ln = struct.unpack_from("<H", self.buf, 4)[0]
                total = 6 + ln + 2
                if ln > 2048:
                    del self.buf[:2]
                    continue
                if len(self.buf) < total:
                    break
                frame = bytes(self.buf[:total])
                if ubx_checksum(frame[2:-2]) == frame[-2:]:
                    out.append(UbxMessage(frame[2], frame[3], frame[6:-2]))
                    del self.buf[:total]
                else:
                    self.crc_errors += 1
                    del self.buf[:2]
                continue
            # RTCM3
            if len(self.buf) < 3:
                break
            if self.buf[1] & 0xFC:  # 6 bit reserved harus 0
                del self.buf[:1]
                continue
            ln = ((self.buf[1] & 0x03) << 8) | self.buf[2]
            total = 3 + ln + 3
            if len(self.buf) < total:
                break
            frame = bytes(self.buf[:total])
            if crc24q(frame[:-3]) == int.from_bytes(frame[-3:], "big"):
                out.append(frame)
                del self.buf[:total]
            else:
                self.crc_errors += 1
                del self.buf[:1]
        return out


class RtcmFragmenter:
    """Bungkus frame RTCM3 menjadi (flags, data) untuk GPS_RTCM_DATA."""

    def __init__(self) -> None:
        self.seq = 0
        self.dropped = 0

    def fragment(self, frame: bytes) -> list[tuple[int, bytes]]:
        seq = self.seq
        self.seq = (self.seq + 1) & 0x1F
        if len(frame) <= MAX_FRAGMENT:
            return [((seq << 3), frame)]
        chunks = [frame[i:i + MAX_FRAGMENT] for i in range(0, len(frame), MAX_FRAGMENT)]
        if len(frame) % MAX_FRAGMENT == 0:
            chunks.append(b"")
        if len(chunks) > MAX_FRAGMENTS:
            self.dropped += 1
            return []
        return [(1 | (fid << 1) | (seq << 3), c) for fid, c in enumerate(chunks)]


def reassemble(fragments: list[tuple[int, bytes]]) -> bytes:
    """Kebalikan fragment() - dipakai untuk tes."""
    return b"".join(data for _, data in sorted(fragments, key=lambda x: (x[0] >> 1) & 0x3))
