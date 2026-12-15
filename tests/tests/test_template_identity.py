# Copyright (c) Microsoft Corporation. All rights reserved.
# Licensed under the MIT License. See LICENSE in the project root
# for license information.

import gc
from threading import Barrier, Event, Thread
import weakref

import pytest

from debugpy.server.frameworks.templates import WeakIdentityDictionary
from debugpy.server.tracing._state import _cvar


class Key:
    def __eq__(self, other):
        raise AssertionError("Weak identity tracking must not compare referents")


def test_identity_cache_never_hashes_or_compares_keys():
    cache = WeakIdentityDictionary()
    first, second = Key(), Key()
    cache[first] = "first"
    cache[second] = "second"
    assert cache[first] == cache.get(first) == "first"
    assert cache[second] == cache.get(second) == "second"
    assert first in cache and second in cache
    assert len(cache) == 2
    cache[first] = "replacement"
    assert cache[first] == "replacement"
    with pytest.raises(KeyError):
        cache[Key()]
    assert cache.get(Key()) is None
    assert Key() not in cache


def test_identity_cache_cleanup_under_tracing_lock():
    cache = WeakIdentityDictionary()
    key = Key()
    key.cycle = key
    cache[key] = None
    reference = weakref.ref(key)
    with _cvar:
        del key
        gc.collect()
        assert reference() is None
        assert len(cache) == 0


def test_identity_cache_does_not_retain_owner_or_keys():
    cache = WeakIdentityDictionary()
    key = Key()
    cache[key] = "value"
    owner = weakref.ref(cache)
    reference = weakref.ref(key)
    del cache
    gc.collect()
    assert owner() is None
    assert reference() is key
    del key
    gc.collect()
    assert reference() is None


def test_late_cleanup_cannot_remove_reused_identity():
    cache = WeakIdentityDictionary()
    old = Key()
    cache[old] = "old"
    reference = next(iter(cache._data))
    del old
    gc.collect()
    assert reference() is None
    new = Key()
    cache[new] = "new"
    # Simulate ID reuse before a late callback for the dead referent.
    reference._id = id(new)
    cache._remove(reference)
    assert cache[new] == "new"
    cache.clear()
    assert len(cache) == 0
    cache[new] = "reinserted"
    cache._remove(reference)
    assert cache[new] == "reinserted"


def test_identity_cache_concurrent_gc_churn():
    cache = WeakIdentityDictionary()
    cleanup_started = Barrier(3, timeout=5)
    operations_finished = Barrier(3, timeout=5)
    cleanup_finished = Event()
    failures = [None, None, None]
    references = [None, None]

    def coordinate_cleanup(reference):
        try:
            cleanup_started.wait()
            operations_finished.wait()
        except BaseException as error:
            failures[0] = error
            cleanup_started.abort()
            operations_finished.abort()

    def add_and_lookup(index, value):
        try:
            cleanup_started.wait()
            key = Key()
            key.cycle = key
            cache[key] = value
            assert cache[key] == cache.get(key) == value
            assert key in cache
            references[index] = weakref.ref(key)
            operations_finished.wait()
            assert cache[key] == value
            assert cleanup_finished.wait(5)
            assert cache.get(key) == value
            del key
        except BaseException as error:
            failures[index + 1] = error
            cleanup_started.abort()
            operations_finished.abort()

    key = Key()
    key.cycle = key
    cache[key] = "retiring"
    # A later weakref callback pauses collection before the cache's cleanup,
    # forcing insertion and lookup to overlap with cyclic-key retirement.
    retiring = weakref.ref(key, coordinate_cleanup)
    workers = [
        Thread(target=add_and_lookup, args=(index, value), daemon=True)
        for index, value in enumerate(("first", "second"))
    ]
    for worker in workers:
        worker.start()
    try:
        del key
        gc.collect()
    finally:
        cleanup_finished.set()
        for worker in workers:
            worker.join(5)
    assert not any(worker.is_alive() for worker in workers)
    assert failures == [None, None, None]
    assert retiring() is None
    gc.collect()
    assert all(reference() is None for reference in references)
    assert len(cache) == 0
