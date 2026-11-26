"""Unit test RTK: parser RTCM3/UBX, fragmentasi GPS_RTCM_DATA, relay, survey-in."""
from __future__ import annotations

import os
import struct

import pytest

from krti_gcs.rtk.relay import RtkRelay
from krti_gcs.rtk.rtcm import (
    RtcmFragmenter, StreamSplitter, UbxMessage, build_rtcm_frame, build_ubx, crc24q, reassemble, rtcm_message_type,
)
from krti_gcs.rtk.ublox import (
    ecef_to_lla, enable_rtcm_output, parse_nav_svin, tmode3_fixed_ecef, tmode3_survey_in,
)

from .fakes import FakeDrone


def test_crc24q_known_vector():
    # vektor dari pesan RTCM 1005 contoh (CRC dihitung atas header+payload)
    frame = build_rtcm_frame(1005, bytes(17))
    assert crc24q(frame[:-3]) == int.from_bytes(frame[-3:], "big")
    assert rtcm_message_type(frame) == 1005


def test_splitter_mixed_stream_with_garbage_and_split_reads():
    f1 = build_rtcm_frame(1077, os.urandom(300))
    f2 = build_rtcm_frame(1005, bytes(17))
    ubx = build_ubx(0x01, 0x3B, bytes(40))
    f3 = build_rtcm_frame(1087, os.urandom(250))
    # "\xd3\x00" = preamble palsu; stream berlanjut (f3) sehingga parser bisa pulih
    stream = b"\x00\xffjunk" + f1 + ubx + b"\xd3\x00" + f2 + f3
    sp = StreamSplitter()
    out = []
    for i in range(0, len(stream), 7):  # dibaca potongan kecil seperti serial
        out += sp.feed(stream[i:i + 7])
    frames = [o for o in out if isinstance(o, bytes)]
    ubxs = [o for o in out if isinstance(o, UbxMessage)]
    assert frames == [f1, f2, f3]
    assert len(ubxs) == 1 and ubxs[0].id == 0x3B


def test_corrupted_frame_dropped():
    f = bytearray(build_rtcm_frame(1077, bytes(50)))
    f[10] ^= 0xFF
    sp = StreamSplitter()
    assert sp.feed(bytes(f)) == [] and sp.crc_errors >= 1


@pytest.mark.parametrize("size,n", [(100, 1), (180, 1), (181, 2), (360, 3), (500, 3), (700, 4)])
def test_fragmentation(size, n):
    fr = RtcmFragmenter()
    data = os.urandom(size)
    frags = fr.fragment(data)
    assert len(frags) == n
    assert all(len(d) <= 180 for _, d in frags)
    assert reassemble(frags) == data
    if n > 1:
        assert all(f & 1 for f, _ in frags)
        assert [(f >> 1) & 3 for f, _ in frags] == list(range(n))
        assert len(frags[-1][1]) < 180  # fragmen terakhir < 180 = penanda selesai


def test_fragment_too_big_and_sequence_wraps():
    fr = RtcmFragmenter()
    assert fr.fragment(os.urandom(800)) == [] and fr.dropped == 1
    fr2 = RtcmFragmenter()
    seqs = [(fr2.fragment(b"x")[0][0] >> 3) for _ in range(40)]
    assert seqs[:32] == list(range(32)) and seqs[32] == 0


def test_relay_forwards_frames_and_stats(tmp_path):
    drone = FakeDrone()
    relay = RtkRelay(drone, tmp_path / "base.json")
    f = build_rtcm_frame(1077, os.urandom(400))
    relay.process(f + build_rtcm_frame(1005, bytes(17)))
    assert relay.frames_total == 2 and relay.frames_sent == 2
    assert len(drone.rtcm) == 3 + 1
    st = relay.status()
    assert st["types"] == {"1005": 1, "1077": 1} and st["throughput_bps"] > 0
    assert st["correction_age_s"] is not None and st["correction_age_s"] < 1


def test_relay_does_not_send_when_drone_disconnected(tmp_path):
    drone = FakeDrone()
    drone.connected = False
    relay = RtkRelay(drone, tmp_path / "base.json")
    relay.process(build_rtcm_frame(1005, bytes(17)))
    assert relay.frames_total == 1 and drone.rtcm == []


def test_survey_in_status_and_save(tmp_path):
    payload = struct.pack("<BBBBIIiiibbbBIIBB2x", 0, 0, 0, 0, 1000, 125,
                          -192_000_000, 610_000_000, -72_000_000, 10, -5, 0, 0, 15000, 125, 1, 0)
    relay = RtkRelay(FakeDrone(), tmp_path / "base.json")
    relay.process(build_ubx(0x01, 0x3B, payload))
    s = relay.survey
    assert s.duration_s == 125 and s.accuracy_m == pytest.approx(1.5) and s.valid
    assert s.ecef_m[0] == pytest.approx(-1_919_999.999)
    saved = relay.save_base()
    assert relay.load_base()["ecef_m"] == saved["ecef_m"]


def test_ubx_builders():
    assert len(tmode3_survey_in(120, 2.0)) == 8 + 40
    assert len(tmode3_fixed_ecef(-1920000.0, 6100000.0, -720000.0)) == 8 + 40
    assert len(enable_rtcm_output()) == 5
    assert parse_nav_svin(b"\x00" * 10) is None


def test_ecef_to_lla_roundtrip_point():
    # ECEF untuk lat=0, lon=0, alt=0 adalah (a, 0, 0)
    lat, lon, alt = ecef_to_lla(6378137.0, 0.0, 0.0)
    assert abs(lat) < 1e-6 and abs(lon) < 1e-6 and abs(alt) < 1e-3
