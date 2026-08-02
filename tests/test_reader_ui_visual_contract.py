from pathlib import Path
import unittest


PROJECT_ROOT = Path(__file__).resolve().parents[1]
READER_VIEW_SOURCE = PROJECT_ROOT / "Sources" / "ReaderApp" / "ReaderView.swift"


class ReaderUIVisualContractTests(unittest.TestCase):
    def test_web_source_hover_fill_is_clipped_before_border_and_shadow(self) -> None:
        source = READER_VIEW_SOURCE.read_text(encoding="utf-8")
        web_group = source.split(
            "// URL group: input + attached submit button", 1
        )[1].split('title: "选择文档…"', 1)[0]

        background = web_group.index(".background(")
        clip = web_group.index(
            ".clipShape(RoundedRectangle(cornerRadius: 8, style: .continuous))"
        )
        overlay = web_group.index(".overlay(")
        shadow = web_group.index(".shadow(")

        self.assertLess(background, clip)
        self.assertLess(clip, overlay)
        self.assertLess(overlay, shadow)


if __name__ == "__main__":
    unittest.main()
