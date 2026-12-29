import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import Workbench
from key_store import KeyStore
from model_api import normalize_model

FIXTURE_KEY = 'fixture-private-key-for-dpapi-persistence-4167'
MODEL = {'provider': 'openai', 'model': 'fixture-model', 'base_url': 'https://example.com/v1', 'api_key': FIXTURE_KEY}


class KeyStoreTests(unittest.TestCase):
    def test_windows_roundtrip_and_endpoint_isolation(self):
        with tempfile.TemporaryDirectory() as folder:
            model = normalize_model(MODEL)
            store = KeyStore(folder)
            store.set(model, FIXTURE_KEY)
            self.assertNotIn(FIXTURE_KEY, store.path.read_text())
            fresh = KeyStore(folder)
            self.assertEqual(fresh.get(model), FIXTURE_KEY)
            self.assertEqual(fresh.get(dict(model, model='another-model')), FIXTURE_KEY)
            self.assertEqual(fresh.get(dict(model, base_url='https://other.example.com/v1')), '')
            fresh.forget(model)
            self.assertFalse(fresh.has(model))
            self.assertFalse(fresh.path.exists())

    def test_settings_restore_without_returning_plaintext(self):
        with tempfile.TemporaryDirectory() as folder, patch('app.threading.Thread'):
            wb = Workbench(folder)
            returned = wb.save_settings(dict(MODEL, remember_key=True))
            self.assertTrue(returned['has_saved_key'])
            self.assertNotIn('api_key', returned)
            restored = Workbench(folder)
            self.assertTrue(restored.load_settings()['has_saved_key'])
            blank = dict(MODEL, api_key='')
            self.assertEqual(restored.resolve_model(blank)['api_key'], FIXTURE_KEY)
            self.assertNotIn(FIXTURE_KEY, (Path(folder) / 'settings.json').read_text())
            self.assertNotIn(FIXTURE_KEY, restored.key_store.path.read_text())
            self.assertNotIn(FIXTURE_KEY, json.dumps(restored.load_settings()))
            self.assertTrue(restored.save_settings(dict(blank, remember_key=True))['has_saved_key'])
            cleared = restored.save_settings(dict(blank, remember_key=False))
            self.assertFalse(cleared['has_saved_key'])
            self.assertFalse(restored.load_settings()['remember_key'])
            with self.assertRaises(ValueError):
                restored.resolve_model(blank)
            wb.close();restored.close()

    def test_opt_in_required(self):
        with tempfile.TemporaryDirectory() as folder, patch('app.threading.Thread'):
            wb = Workbench(folder)
            wb.save_settings(MODEL)
            self.assertFalse(wb.key_store.path.exists())
            self.assertNotIn(FIXTURE_KEY, (Path(folder) / 'settings.json').read_text())
            wb.close()

    def test_existing_settings_offer_remember_by_default(self):
        with tempfile.TemporaryDirectory() as folder, patch('app.threading.Thread'):
            wb = Workbench(folder)
            (Path(folder) / 'settings.json').write_text(json.dumps({k: v for k, v in MODEL.items() if k != 'api_key'}))
            loaded = wb.load_settings()
            self.assertTrue(loaded['remember_key'])
            self.assertFalse(loaded['has_saved_key'])
            self.assertFalse(wb.key_store.path.exists())
            wb.close()

    def test_unreadable_blob_gives_plain_instruction(self):
        with tempfile.TemporaryDirectory() as folder:
            store = KeyStore(folder)
            store.set(normalize_model(MODEL), FIXTURE_KEY)
            data = json.loads(store.path.read_text())
            data['entries'][store.identity(MODEL)] = 'not-a-valid-protected-blob'
            store.path.write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, '重新粘贴'):
                store.get(normalize_model(MODEL))


if __name__ == '__main__':
    unittest.main()
