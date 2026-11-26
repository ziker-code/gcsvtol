"""Protokol mission MAVLink (PRD M-02, 6.5):

Upload  : MISSION_COUNT → (MISSION_REQUEST_INT → MISSION_ITEM_INT)* → MISSION_ACK
Download: MISSION_REQUEST_LIST → MISSION_COUNT → (MISSION_REQUEST_INT → MISSION_ITEM_INT)* → MISSION_ACK

Seq 0 di ArduPilot adalah home; kita kirim home (posisi home/drone saat ini) di seq 0 dan
item misi mulai seq 1. Setelah upload, misi diunduh ulang dan dibandingkan (verifikasi).
"""
from __future__ import annotations

import queue
import time
from typing import Callable, Protocol

from pymavlink.dialects.v20 import ardupilotmega as mavlink

from .models import RawItem

MISSION_TYPE = mavlink.MAV_MISSION_TYPE_MISSION


class MissionError(Exception):
    pass


class Link(Protocol):
    target_system: int
    target_component: int

    def send(self, method: str, *args) -> None: ...
    def subscribe(self, types): ...


def _send_item(link: Link, seq: int, item: RawItem) -> None:
    link.send("mission_item_int_send", link.target_system, link.target_component, seq, item.frame,
              item.command, 0, item.autocontinue, item.param1, item.param2, item.param3, item.param4,
              item.x, item.y, item.z, MISSION_TYPE)


def upload(link: Link, items: list[RawItem], home: RawItem, timeout: float = 4.0,
           progress: Callable[[int, int], None] | None = None) -> None:
    all_items = [home] + items
    n = len(all_items)
    with link.subscribe({"MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"}) as q:
        link.send("mission_count_send", link.target_system, link.target_component, n, MISSION_TYPE)
        sent: set[int] = set()
        last = time.time()
        resends = 0
        while True:
            try:
                msg = q.get(timeout=0.5)
            except queue.Empty:
                if time.time() - last > timeout:
                    if not sent and resends < 3:
                        resends += 1
                        last = time.time()
                        link.send("mission_count_send", link.target_system, link.target_component, n, MISSION_TYPE)
                        continue
                    raise MissionError(f"timeout upload misi ({len(sent)}/{n} item terkirim)")
                continue
            last = time.time()
            mtype = msg.get_type()
            if getattr(msg, "mission_type", MISSION_TYPE) != MISSION_TYPE:
                continue
            if mtype in ("MISSION_REQUEST_INT", "MISSION_REQUEST"):
                if not 0 <= msg.seq < n:
                    raise MissionError(f"drone meminta seq tidak valid {msg.seq}")
                _send_item(link, msg.seq, all_items[msg.seq])
                sent.add(msg.seq)
                if progress:
                    progress(len(sent), n)
            elif mtype == "MISSION_ACK":
                if msg.type == mavlink.MAV_MISSION_ACCEPTED and len(sent) >= n:
                    return
                if msg.type == mavlink.MAV_MISSION_ACCEPTED:
                    raise MissionError(f"ACK diterima sebelum semua item terkirim ({len(sent)}/{n})")
                name = mavlink.enums["MAV_MISSION_RESULT"][msg.type].name
                raise MissionError(f"drone menolak misi: {name}")


def download(link: Link, timeout: float = 3.0) -> list[RawItem]:
    """Unduh misi. Kembalikan item TANPA home (seq 0)."""
    with link.subscribe({"MISSION_COUNT", "MISSION_ITEM_INT"}) as q:
        count = None
        for _ in range(3):
            link.send("mission_request_list_send", link.target_system, link.target_component, MISSION_TYPE)
            end = time.time() + timeout
            while time.time() < end:
                try:
                    msg = q.get(timeout=0.3)
                except queue.Empty:
                    continue
                if msg.get_type() == "MISSION_COUNT":
                    count = msg.count
                    break
            if count is not None:
                break
        if count is None:
            raise MissionError("drone tidak membalas MISSION_COUNT")
        items: dict[int, RawItem] = {}
        for seq in range(count):
            for _attempt in range(3):
                link.send("mission_request_int_send", link.target_system, link.target_component, seq, MISSION_TYPE)
                end = time.time() + timeout
                got = None
                while time.time() < end:
                    try:
                        msg = q.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    if msg.get_type() == "MISSION_ITEM_INT" and msg.seq == seq:
                        got = msg
                        break
                if got is not None:
                    items[seq] = RawItem(command=got.command, frame=got.frame, param1=got.param1,
                                         param2=got.param2, param3=got.param3, param4=got.param4,
                                         x=got.x, y=got.y, z=got.z, autocontinue=got.autocontinue)
                    break
            else:
                raise MissionError(f"gagal mengunduh item {seq}")
        link.send("mission_ack_send", link.target_system, link.target_component,
                  mavlink.MAV_MISSION_ACCEPTED, MISSION_TYPE)
    return [items[i] for i in range(1, count)]


def items_equal(a: RawItem, b: RawItem) -> bool:
    def close(x: float, y: float, tol: float = 1e-3) -> bool:
        return abs(x - y) <= tol * max(1.0, abs(x), abs(y))
    return (a.command == b.command and a.x == b.x and a.y == b.y and close(a.z, b.z)
            and all(close(getattr(a, f), getattr(b, f)) for f in ("param1", "param2", "param3", "param4")))


def compare(planned: list[RawItem], downloaded: list[RawItem]) -> list[str]:
    """Bandingkan misi rencana vs hasil unduh. Kembalikan daftar perbedaan (kosong = identik)."""
    diffs = []
    if len(planned) != len(downloaded):
        diffs.append(f"jumlah item berbeda: rencana {len(planned)}, drone {len(downloaded)}")
    for i, (a, b) in enumerate(zip(planned, downloaded), 1):
        if not items_equal(a, b):
            diffs.append(f"item {i} berbeda (cmd {a.command} vs {b.command})")
    return diffs
