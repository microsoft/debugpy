# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root.

"""Small external DAP transport, without either debugger's messaging helpers."""

from __future__ import annotations

import json
import queue
import threading
import time


class DAPError(RuntimeError):
    pass


def read_packet(stream):
    length = None
    header_bytes = 0
    while True:
        line = stream.readline(8193)
        if not line:
            raise EOFError("DAP stream ended before the next header.")
        header_bytes += len(line)
        if header_bytes > 8192:
            raise DAPError("DAP header exceeds 8192 bytes.")
        if line == b"\r\n":
            break
        name, separator, value = line.partition(b":")
        if not separator:
            raise DAPError("Malformed DAP header.")
        if name.lower() == b"content-length":
            if length is not None or not value.strip().isdigit():
                raise DAPError("Invalid or duplicate DAP Content-Length.")
            length = int(value)
    if length is None or not 0 < length <= 16 * 1024 * 1024:
        raise DAPError("Missing or out-of-range DAP Content-Length.")
    body = bytearray()
    while len(body) < length:
        chunk = stream.read(length - len(body))
        if not chunk:
            raise EOFError("DAP stream ended inside a message.")
        body.extend(chunk)
    try:
        message = json.loads(body)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DAPError(f"Invalid DAP JSON: {exc}") from exc
    if not isinstance(message, dict) or message.get("type") not in (
        "request",
        "response",
        "event",
    ):
        raise DAPError("DAP message is not a request, response, or event.")
    return message, len(body)


def read_message(stream):
    return read_packet(stream)[0]


class Client:
    def __init__(self, stdout, stdin, timeout, transcript, start_reader=None):
        self.stdin = stdin
        self.timeout = timeout
        self.transcript = transcript
        self.lock = threading.Lock()
        self.incoming = queue.Queue()
        self.pending = []
        self.sequence = 0

        def read():
            try:
                while True:
                    message, body_bytes = read_packet(stdout)
                    received = time.perf_counter_ns()
                    self.record("receive", received, message, body_bytes)
                    self.incoming.put((message, received, body_bytes))
            except (OSError, EOFError, DAPError) as exc:
                self.incoming.put(exc)

        if start_reader is None:
            self.reader = threading.Thread(target=read, daemon=True)
            self.reader.start()
        else:
            self.reader = start_reader(read, "benchmark-dap")

    def record(self, direction, timestamp, message, body_bytes):
        with self.lock:
            self.transcript.append(
                {
                    "direction": direction,
                    "at_ns": timestamp,
                    "body_bytes": body_bytes,
                    "message": message,
                }
            )

    def send(self, command, arguments=None):
        self.sequence += 1
        message = {
            "seq": self.sequence,
            "type": "request",
            "command": command,
            "arguments": {} if arguments is None else arguments,
        }
        payload = json.dumps(message, ensure_ascii=False).encode("utf-8")
        packet = f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii") + payload
        sent = time.perf_counter_ns()
        self.record("send", sent, message, len(payload))
        remaining = memoryview(packet)
        while remaining:
            count = self.stdin.write(remaining)
            if not count:
                raise DAPError(f"DAP write failed: {command}")
            remaining = remaining[count:]
        self.stdin.flush()
        return self.sequence, sent

    def _wait(self, predicate, description, *, after=None):
        deadline = time.monotonic() + self.timeout
        while True:
            for index, (message, received, body_bytes) in enumerate(self.pending):
                if (after is None or received > after) and predicate(message):
                    self.pending.pop(index)
                    return message, received, body_bytes
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f"Timed out waiting for DAP {description}.")
            try:
                item = self.incoming.get(timeout=remaining)
            except queue.Empty as exc:
                raise TimeoutError(f"Timed out waiting for DAP {description}.") from exc
            if isinstance(item, Exception):
                raise DAPError(f"{description}: {item}") from item
            message, received, body_bytes = item
            if message["type"] == "request":
                raise DAPError(f"Unexpected reverse request: {message.get('command')}")
            self.pending.append((message, received, body_bytes))

    def response_with_size(self, request, command):
        message, received, body_bytes = self._wait(
            lambda item: (
                item["type"] == "response" and item.get("request_seq") == request
            ),
            f"response to {command}",
        )
        if message.get("command") != command or message.get("success") is not True:
            raise DAPError(f"DAP {command} failed: {message}")
        body = message.get("body", {})
        if not isinstance(body, dict):
            raise DAPError(f"DAP {command} returned a non-object body.")
        return body, received, body_bytes

    def response(self, request, command):
        body, received, _ = self.response_with_size(request, command)
        return body, received

    def request_with_size(self, command, arguments=None):
        request, sent = self.send(command, arguments)
        body, received, body_bytes = self.response_with_size(request, command)
        return body, received - sent, body_bytes

    def request(self, command, arguments=None):
        request, sent = self.send(command, arguments)
        body, received = self.response(request, command)
        return body, received - sent

    def event(self, name, *, match=None, after=None):
        def matches(message):
            if message["type"] != "event" or message.get("event") != name:
                return False
            body = message.get("body", {})
            if not isinstance(body, dict):
                raise DAPError(f"DAP event {name} has a non-object body.")
            return match is None or match(body)

        message, received, _ = self._wait(
            matches,
            f"event {name}",
            after=after,
        )
        return message.get("body", {}), received

    def _adapter_version(self):
        with self.lock:
            for record in self.transcript:
                message = record["message"]
                if record["direction"] != "receive" or message.get("event") != "output":
                    continue
                body = message.get("body", {})
                if (
                    body.get("category") == "telemetry"
                    and body.get("output") == "debugpy"
                ):
                    return body.get("data", {}).get("packageVersion")
        return None

    def disconnect_stdio(self):
        request, sent = self.send("disconnect", {"terminateDebuggee": False})
        _, received = self.response(request, "disconnect")
        if self._adapter_version() == "1.8.22":
            # This release reports listener closure after acknowledging disconnect.
            # Closing stdin first can make its response handler write to a closed stream.
            self.event("debugpySockets", after=received)
        self.stdin.close()
        return received - sent
