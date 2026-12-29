import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import validate_pages, Workbench
from model_api import normalize_model, public_model, redact, explain_error


class ValidationTests(unittest.TestCase):
    def test_page_ranges(self):
        self.assertEqual(validate_pages('1-3， 5', 5), '1-3,5')
        self.assertEqual(validate_pages('', 5), '')
        for value in ('0', '6', '4-2', '1-', '../', '1;exit', '-1', '1,,2'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_pages(value, 5)

    def test_models(self):
        for provider in ('ollama', 'gemini', 'openai'):
            cfg = normalize_model({'provider': provider, 'model': 'test', 'base_url': 'https://example.com/v1/', 'api_key': 'secret'})
            self.assertNotIn('api_key', public_model(cfg))
            self.assertFalse(cfg['base_url'].endswith('/'))

    def test_model_validation(self):
        for options in ({'provider':'other', 'model':'x'}, {'provider':'ollama', 'model':''},
                        {'provider':'openai', 'model':'x', 'base_url':'https://example.com/v1'},
                        {'provider':'ollama','model':'x','base_url':'http://remote.example.com'},
                        {'provider':'ollama','model':'x','base_url':'https://user:pass@example.com'},
                        {'provider':'ollama','model':'x','base_url':'file:///tmp'}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                normalize_model(options)

    def test_key_redaction(self):
        self.assertNotIn('SECRET', redact('API SECRET and Bearer TOKEN', 'SECRET'))
        self.assertNotIn('TOKEN', redact('API SECRET and Bearer TOKEN', 'SECRET'))

    def test_readable_connection_errors(self):
        self.assertIn('网络连接', explain_error('[WinError 10013] socket blocked'))
        self.assertIn('未能连接模型服务', explain_error('Translation subprocess initialization error: Connection error.'))
        self.assertEqual(explain_error('原始中文错误'), '原始中文错误')

    def test_pdf_upload_and_persistence(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as folder:
            wb = Workbench(folder)
            with self.assertRaises(ValueError):
                wb.add_pdf('fake.pdf', b'not a pdf')
            doc = pymupdf.open()
            page = doc.new_page()
            page.insert_text((50,50), 'This paper presents an experimental study.')
            job = wb.add_pdf('../../test.pdf', doc.tobytes())
            self.assertEqual(job['page_count'], 1)
            self.assertTrue(job['selectable'])
            self.assertEqual(job['name'], 'test.pdf')
            self.assertTrue((wb.folder(job['id']) / 'source.pdf').is_file())
            with self.assertRaises(ValueError):
                wb.folder('../../')
            with self.assertRaises(ValueError):
                wb.start(job['id'], {'model': {'provider':'ollama','model':'test'}, 'pages':'9'})
            wb.update(job['id'], status='running')
            restored = Workbench(folder)
            self.assertEqual(restored.jobs[job['id']]['status'], 'failed')
            wb.close();restored.close();doc.close()

    def test_cancelled_queue_retry_has_new_attempt_and_keeps_key_out_of_disk(self):
        import pymupdf
        with tempfile.TemporaryDirectory() as folder, patch('app.threading.Thread'):
            wb = Workbench(folder)
            doc = pymupdf.open();doc.new_page()
            job = wb.add_pdf('fixture.pdf', doc.tobytes());doc.close()
            options = {'model': {'provider':'openai','model':'fixture','base_url':'https://example.com/v1','api_key':'DO-NOT-SAVE'}}
            first = wb.start(job['id'], options)
            wb.cancel(job['id'])
            second = wb.start(job['id'], options)
            self.assertNotEqual(first['attempt'], second['attempt'])
            saved = (wb.folder(job['id'])/'job.json').read_text(encoding='utf-8')
            self.assertNotIn('DO-NOT-SAVE', saved)
            self.assertNotIn('api_key', saved)
            wb.active.add(job['id'])
            wb.cancel(job['id'])
            with self.assertRaises(ValueError):
                wb.start(job['id'], options)
            wb.close()


if __name__ == '__main__':
    unittest.main()
