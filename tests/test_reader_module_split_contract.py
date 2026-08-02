from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOT = ROOT / "Sources" / "ReaderApp"


class ReaderModuleSplitContractTests(unittest.TestCase):
    def test_requested_responsibility_files_exist(self) -> None:
        expected = {
            "PlaybackCoordinator.swift",
            "SeekCoordinator.swift",
            "CloudVoiceCoordinator.swift",
            "DocumentSessionController.swift",
            "ReaderView.swift",
        }
        self.assertTrue(expected.issubset({path.name for path in SOURCE_ROOT.glob("*.swift")}))

    def test_each_requested_type_is_declared_in_its_named_file(self) -> None:
        declarations = {
            "PlaybackCoordinator.swift": "final class PlaybackCoordinator",
            "SeekCoordinator.swift": "final class SeekCoordinator",
            "CloudVoiceCoordinator.swift": "final class CloudVoiceCoordinator",
            "DocumentSessionController.swift": "final class DocumentSessionController",
            "ReaderView.swift": "struct ReaderView: View",
        }
        for filename, declaration in declarations.items():
            with self.subTest(filename=filename):
                source = (SOURCE_ROOT / filename).read_text(encoding="utf-8")
                self.assertIn(declaration, source)

    def test_main_contains_only_app_bootstrap_responsibilities(self) -> None:
        source = (SOURCE_ROOT / "main.swift").read_text(encoding="utf-8")
        self.assertIn("final class AppDelegate", source)
        self.assertNotIn("@Published", source)
        self.assertNotIn("struct ReaderView: View", source)
        self.assertNotIn("func runReadingPipeline", source)

    def test_session_controller_composes_all_three_coordinators(self) -> None:
        source = (SOURCE_ROOT / "DocumentSessionController.swift").read_text(
            encoding="utf-8"
        )
        self.assertIn("PlaybackCoordinator", source)
        self.assertIn("SeekCoordinator", source)
        self.assertIn("CloudVoiceCoordinator", source)


if __name__ == "__main__":
    unittest.main()
