from io import BytesIO
import unittest
from zipfile import ZipFile
from backend.core.errors import ApiError
from backend.modules.references.word_import import extract_word
from backend.modules.references.schemas import ReferenceInput
from backend.tests import test_api as fixture


def docx(xml=None):
    buf = BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", xml or '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>事务😀</w:t><w:tab/><w:t>隔离</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格文字</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>''')
    return buf.getvalue()


class WordImportTests(unittest.TestCase):
    def test_text_and_tables_and_metadata_defaults(self):
        result = extract_word(docx(), "资料.docx")
        self.assertEqual(result["raw_text"], "事务😀\t隔离\n表格文字")
        model = ReferenceInput(title="资料", raw_text=result["raw_text"], authorization_ack=True)
        self.assertTrue(model.license_note)
        self.assertEqual(model.technology, "")

    def test_invalid_encrypted_legacy_or_entity_word_is_rejected(self):
        bad_xml = '<?xml version="1.0" encoding="UTF-16"?><!DOCTYPE document [<!ENTITY x "private">]><document>&x;</document>'
        for raw, name in ((b"not a zip", "a.docx"), (docx(), "a.doc"),
                          (docx(bad_xml.encode("utf-16")), "a.docx"), (docx('<broken'), "a.docx")):
            with self.subTest(name=name), self.assertRaises(ApiError):
                extract_word(raw, name)


class WordHttpTests(unittest.TestCase):
    setUp = fixture.HttpTests.setUp

    def test_import_requires_auth_and_csrf_and_does_not_save(self):
        url = "/api/v1/references/import-word"
        self.assertEqual(self.client.post(url, files={"file": ("a.docx", docx())}).status_code, 403)
        self.auth.me.side_effect = ApiError(401, "AUTH_REQUIRED", "请先登录")
        self.assertEqual(self.client.post(url, headers=fixture.HEADERS, files={"file": ("a.docx", docx())}).status_code, 401)
        self.auth.me.side_effect = None
        self.auth.me.return_value = {"id": "user"}
        response = self.client.post(url, headers=fixture.HEADERS, files={"file": ("a.docx", docx())})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["raw_text"], "事务😀\t隔离\n表格文字")
