"""Fires Anki's sync hooks around AnkiConnect-initiated syncs.

AnkiConnect's rewritten `collection.sync` (and the legacy `sync` action, which
routes through it) runs the AnkiWeb sync itself instead of going through
`mw._sync_collection_and_media`, so `gui_hooks.sync_will_start` and
`sync_did_finish` never fire. Add-ons that act after a sync -- AnkiLock pushes
review counts from `sync_did_finish` -- then silently do nothing when the sync
comes from AnkiConnect (e.g. the dashboard's Sync button). This wraps
`Gui.collection_sync` to fire both hooks.

Install: symlink this folder into Anki's add-ons dir and restart Anki.
"""
import importlib

from aqt import gui_hooks

ANKICONNECT = "2055492159"


def _log(msg):
    print(f"[ankiconnect_sync_hooks] {msg}")


def _patch():
    try:
        gui = importlib.import_module(ANKICONNECT + ".gui").Gui
    except Exception as e:
        _log(f"AnkiConnect not found, not patching: {e!r}")
        return
    original = getattr(gui, "collection_sync", None)
    if original is None:
        _log("Gui.collection_sync missing (AnkiConnect changed?), not patching")
        return
    if getattr(original, "_sync_hooks_patched", False):
        return

    def collection_sync(self, *args, **kwargs):
        pending = original(self, *args, **kwargs)
        gui_hooks.sync_will_start()

        def finished(source):
            if source.error:
                return
            try:
                gui_hooks.sync_did_finish()
            except Exception as e:
                # Never let a hook listener break AnkiConnect's result.
                _log(f"sync_did_finish listener raised: {e!r}")

        if hasattr(pending, "then"):
            pending.then(finished)
        return pending

    collection_sync._sync_hooks_patched = True
    gui.collection_sync = collection_sync
    _log("patched AnkiConnect Gui.collection_sync")


gui_hooks.main_window_did_init.append(_patch)
