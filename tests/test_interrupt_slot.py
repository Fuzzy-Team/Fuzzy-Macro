import multiprocessing
import os
from types import SimpleNamespace

import pytest

from modules.controls import sleep
from modules.controls.interrupt_slot import register_interrupt_slot
from modules.controls.sleep import INTERRUPT_NONE, INTERRUPT_RESET, INTERRUPT_SKIP, InterruptRequested


def _write_reset_and_exit(slot):
    assert slot.value == INTERRUPT_NONE
    slot.value = INTERRUPT_SKIP
    slot.value = INTERRUPT_RESET
    os._exit(0)  # No proxy finalizers or client-side cleanup.


def _consume_after_exit(slot):
    assert slot.take(INTERRUPT_SKIP) == INTERRUPT_NONE
    assert slot.value == INTERRUPT_RESET
    assert slot.take() == INTERRUPT_RESET
    assert slot.value == INTERRUPT_NONE
    slot.value = INTERRUPT_SKIP
    assert slot.take(INTERRUPT_SKIP) == INTERRUPT_SKIP
    assert slot.take() == INTERRUPT_NONE


def test_spawned_clients_share_atomic_slot_after_abrupt_exit(monkeypatch):
    # A long TMPDIR can exceed the manager's Unix socket path limit.
    monkeypatch.setenv("TMPDIR", "/tmp")
    register_interrupt_slot()
    ctx = multiprocessing.get_context("spawn")
    with ctx.Manager() as manager:
        slot = manager.InterruptSlot()
        for client in (_write_reset_and_exit, _consume_after_exit):
            proc = ctx.Process(target=client, args=(slot,))
            proc.start()
            try:
                proc.join(10)
                assert proc.exitcode == 0
            finally:
                if proc.is_alive():
                    proc.kill()
                    proc.join(5)


def test_cleanup_defers_new_interrupt_without_losing_it(monkeypatch):
    slot = SimpleNamespace(value=INTERRUPT_RESET)
    monkeypatch.setattr(sleep, "_interrupt_action", slot)
    sleep.arm_interrupts()
    try:
        with sleep.interrupt_cleanup(InterruptRequested(INTERRUPT_SKIP), slot):
            sleep.raise_if_interrupted()
        with pytest.raises(InterruptRequested) as caught:
            sleep.raise_if_interrupted()
        assert caught.value.action == INTERRUPT_RESET
    finally:
        sleep.disarm_interrupts()
