# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

"""Finite bytes records, serialized by the caller under the tracing lock."""

from __future__ import annotations

import base64
from dataclasses import dataclass
import os
from typing import Iterable


MAX_READ = 64 * 1024
MAX_RECORDS = 512
MAX_RETAINED_BYTES = 32 * 1024 * 1024
MAX_OFFSET = 2**53 - 1


def read_offset(value: object) -> int:
    if value == ():
        return 0
    if type(value) is not int or not -MAX_OFFSET <= value <= MAX_OFFSET:
        raise ValueError("offset must be an integer in the signed DAP range")
    return value


def read_count(value: object) -> int:
    if type(value) is not int or not 0 <= value <= MAX_READ:
        raise ValueError(f"count must be an integer from 0 to {MAX_READ}")
    return value


@dataclass(frozen=True)
class BytesRecord:
    frame_id: int
    thread_id: int
    stop_token: object
    value: bytes
    address: int


class BytesRegistry:
    def __init__(self):
        self._session = os.urandom(16).hex()
        self._serial = 0
        self._next_address = 0x10000
        self._records: dict[str, BytesRecord] = {}
        self._owners: dict[int, dict[int, str]] = {}
        self._retained_bytes = 0
        self._closed = False
        self._limit_reported = False

    def reference(
        self, frame_id: int, thread_id: int, stop_token: object, value: bytes
    ) -> str | None:
        if self._closed:
            return None
        owner = self._owners.get(frame_id, {})
        previous = owner.get(id(value))
        if previous is not None:
            record = self._records[previous]
            if record.stop_token is stop_token:
                return previous
            self.revoke_frames((frame_id,))
        if (
            len(self._records) >= MAX_RECORDS
            or self._retained_bytes + len(value) > MAX_RETAINED_BYTES
        ):
            return None
        self._serial += 1
        reference = f"py-bytes:{self._session}:{self._serial}"
        self._records[reference] = BytesRecord(
            frame_id, thread_id, stop_token, value, self._next_address
        )
        self._owners.setdefault(frame_id, {})[id(value)] = reference
        self._retained_bytes += len(value)
        self._next_address += len(value) + 1
        return reference

    def report_limit(self) -> bool:
        if self._closed or self._limit_reported:
            return False
        self._limit_reported = True
        return True

    def get(self, reference: str) -> BytesRecord:
        record = self._records.get(reference)
        if record is None:
            raise ValueError("Unknown or expired memoryReference")
        return record

    def revoke_frames(self, frame_ids: Iterable[int]) -> None:
        for frame_id in frame_ids:
            for reference in self._owners.pop(frame_id, {}).values():
                record = self._records.pop(reference)
                self._retained_bytes -= len(record.value)

    def revoke_thread(self, thread_id: int) -> None:
        self.revoke_frames({
            record.frame_id
            for record in self._records.values()
            if record.thread_id == thread_id
        })

    def close(self) -> None:
        self._closed = True
        self._records.clear()
        self._owners.clear()
        self._retained_bytes = 0


def read(record: BytesRecord, offset: int, count: int) -> dict[str, object]:
    address = record.address + offset
    state: dict[str, object] = {
        "address": hex(address) if address >= 0 else str(address),
        "data": "",
    }
    if count == 0:
        return state
    if offset < 0:
        state["unreadableBytes"] = min(count, -offset)
        return state
    data = record.value[offset:offset + count]
    state["data"] = base64.b64encode(data).decode("ascii")
    if len(data) < count:
        state["unreadableBytes"] = count - len(data)
    return state
