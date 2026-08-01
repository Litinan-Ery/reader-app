import asyncio
import os
import tempfile
import unittest
from pathlib import Path

from backend.server import INVALID_PARAMS, RPCHandler, _parent_died


class ParseFileWhitelistTests(unittest.IsolatedAsyncioTestCase):
    async def test_docx_is_rejected_not_parsed_as_txt(self):
        with tempfile.NamedTemporaryFile(suffix=".docx", delete=False) as fh:
            fh.write(b"PK\x03\x04 fake docx")
            path = fh.name
        try:
            response = await RPCHandler()._parse_file({"file_path": path}, req_id=1)
            self.assertEqual(response["error"]["code"], INVALID_PARAMS)
            self.assertIn("不支持的文档格式", response["error"]["message"])
        finally:
            os.unlink(path)

    async def test_no_extension_is_rejected(self):
        with tempfile.NamedTemporaryFile(suffix="", delete=False) as fh:
            fh.write(b"hello")
            path = fh.name
        try:
            response = await RPCHandler()._parse_file({"file_path": path}, req_id=1)
            self.assertEqual(response["error"]["code"], INVALID_PARAMS)
        finally:
            os.unlink(path)

    async def test_txt_md_pdf_still_accepted(self):
        handler = RPCHandler()
        for suffix in (".txt", ".md", ".pdf"):
            with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as fh:
                fh.write(b"x" if suffix != ".pdf" else b"%PDF-1.4 fake")
                path = fh.name
            try:
                response = await handler._parse_file({"file_path": path}, req_id=1)
                if suffix == ".pdf":
                    # fake pdf body will fail parsing but must NOT be an
                    # INVALID_PARAMS whitelist rejection
                    self.assertNotEqual(response["error"]["code"], INVALID_PARAMS)
                else:
                    self.assertNotIn("error", response)
            finally:
                os.unlink(path)

    async def test_unknown_explicit_format_rejected(self):
        response = await RPCHandler()._parse_file(
            {"file_path": "/tmp/x.txt", "format": "docx"}, req_id=1
        )
        self.assertEqual(response["error"]["code"], INVALID_PARAMS)


class ParentDeathMonitorTests(unittest.TestCase):
    def test_helper_detects_wrong_parent(self):
        self.assertTrue(_parent_died(99999999))

    def test_helper_accepts_real_parent(self):
        self.assertFalse(_parent_died(os.getppid()))


if __name__ == "__main__":
    unittest.main()
