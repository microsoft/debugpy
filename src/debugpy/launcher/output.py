# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import codecs
import os
import sys
import threading

from debugpy import launcher
from debugpy.common import log

if sys.platform == "win32":
    import msvcrt

    from debugpy.launcher import winapi


class CaptureOutput(object):
    """Captures output from the specified file descriptor, and tees it into another
    file descriptor while generating DAP "output" events for it.
    """

    instances = {}
    """Keys are output categories, values are CaptureOutput instances."""

    def __init__(self, whose, category, fd, stream, *, clear_on_form_feed=False):
        assert category not in self.instances
        self.instances[category] = self
        log.info("Capturing {0} of {1}.", category, whose)

        self.category = category
        self._whose = whose
        self._fd = fd
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="surrogateescape")
        self._clear_on_form_feed = clear_on_form_feed

        if stream is None:
            # Can happen if running under pythonw.exe.
            self._stream = None
        else:
            self._stream = stream.buffer
            encoding = stream.encoding
            if encoding is None or encoding == "cp65001":
                encoding = "utf-8"
            try:
                self._encode = codecs.getencoder(encoding)
            except Exception:
                log.swallow_exception(
                    "Unsupported {0} encoding {1!r}; falling back to UTF-8.",
                    category,
                    encoding,
                    level="warning",
                )
                self._encode = codecs.getencoder("utf-8")
            else:
                log.info("Using encoding {0!r} for {1}", encoding, category)

        self._worker_thread = threading.Thread(target=self._worker, name=category)
        self._worker_thread.start()

    def __del__(self):
        fd = self._fd
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                # Best-effort cleanup during finalization; the fd may already be
                # closed, and there is nothing useful to do on failure.
                pass

    def _worker(self):
        while self._fd is not None:
            try:
                s = os.read(self._fd, 0x1000)
            except Exception:
                # Pipe was closed or the read failed; stop draining output.
                break
            if not len(s):
                break
            self._process_chunk(s)

        # Flush any remaining data in the incremental decoder.
        self._process_chunk(b"", final=True)

    def _process_chunk(self, s, final=False):
        s = self._decoder.decode(s, final=final)
        if len(s) == 0:
            return

        try:
            launcher.channel.send_event(
                "output", {"category": self.category, "output": s.replace("\r\n", "\n")}
            )
        except Exception:
            pass  # channel to adapter is already closed

        if self._stream is None:
            return

        try:
            if sys.platform == "win32" and self._clear_on_form_feed and "\f" in s:
                handle = msvcrt.get_osfhandle(self._stream.fileno())
                if winapi.is_console(handle):
                    # Redirected cmd.exe emits form feed for cls. Interpret it only
                    # in the console display, after sending the original DAP output.
                    parts = s.split("\f")
                    for part in parts[:-1]:
                        if not self._write(part):
                            return
                        try:
                            winapi.clear_console(handle)
                        except OSError:
                            log.swallow_exception("Error clearing external console")
                            if not self._write("\f"):
                                return
                    s = parts[-1]
            self._write(s)
        except Exception:
            log.swallow_exception("Error printing {0!r} to {1}", s, self.category)

    def _write(self, text):
        data, _ = self._encode(text, "surrogateescape")
        offset = 0
        while offset < len(data):
            written = self._stream.write(data[offset:])
            self._stream.flush()
            if written == 0:
                # Close the read side to notify the debuggee that its sink is gone.
                os.close(self._fd)
                self._fd = None
                return False
            offset += written
        return True


def wait_for_remaining_output():
    """Waits for all remaining output to be captured and propagated."""
    for category, instance in CaptureOutput.instances.items():
        log.info("Waiting for remaining {0} of {1}.", category, instance._whose)
        instance._worker_thread.join()
