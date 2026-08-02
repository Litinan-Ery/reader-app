"""Regression contract for the macOS seek-bar pointer interaction."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
THEME_SOURCE = ROOT / "Sources" / "ReaderApp" / "Theme.swift"
RPC_SOURCE = ROOT / "Sources" / "ReaderApp" / "Bridge" / "PythonRPCClient.swift"
PLAYBACK_COORDINATOR_SOURCE = (
    ROOT / "Sources" / "ReaderApp" / "PlaybackCoordinator.swift"
)


class SeekBarInteractionContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = THEME_SOURCE.read_text(encoding="utf-8")
        start = source.index("struct SunsetSeekBar: View")
        end = source.index("\nstruct StatusDot: View", start)
        cls.seek_bar = source[start:end]

    def test_pointer_surface_blocks_window_background_drag(self):
        self.assertNotIn("Color.white.opacity(0.001)", self.seek_bar)
        self.assertNotIn("Color.clear", self.seek_bar)
        self.assertIn("SeekThumbMouseSurface(", self.seek_bar)
        source = THEME_SOURCE.read_text(encoding="utf-8")
        self.assertIn("struct SeekThumbMouseSurface: NSViewRepresentable", source)
        self.assertIn("override var mouseDownCanMoveWindow: Bool { false }", source)

    def test_native_mouse_lifecycle_previews_then_commits_once(self):
        source = THEME_SOURCE.read_text(encoding="utf-8")
        self.assertIn("override func mouseDown(with event: NSEvent)", source)
        self.assertIn("override func mouseDragged(with event: NSEvent)", source)
        self.assertIn("override func mouseUp(with event: NSEvent)", source)
        self.assertIn("onPreview(targetFraction(for: event))", source)
        self.assertIn("onCommit(finalFraction)", source)
        self.assertIn("dragging = false", self.seek_bar)

    def test_cancel_interrupts_stream_before_session_cleanup(self):
        rpc_source = RPC_SOURCE.read_text(encoding="utf-8")
        cancel_start = rpc_source.index("func cancelActiveRequest()")
        cancel_end = rpc_source.index("\n    private func sendRequest", cancel_start)
        cancel_body = rpc_source[cancel_start:cancel_end]
        self.assertNotIn("ioLock.lock()", cancel_body)
        self.assertIn("takeActiveSocket()", cancel_body)

        playback_source = PLAYBACK_COORDINATOR_SOURCE.read_text(encoding="utf-8")
        run_start = playback_source.index("func cancelActiveRun()")
        run_end = playback_source.index(
            "\n    /// Releases the backend engine lock", run_start
        )
        run_body = playback_source[run_start:run_end]
        self.assertLess(
            run_body.index("rpcClient.cancelActiveRequest()"),
            run_body.index("endActiveSession()"),
        )


if __name__ == "__main__":
    unittest.main()
