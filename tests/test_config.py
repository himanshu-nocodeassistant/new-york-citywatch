"""Config loader seam: .env parsing without overriding the real environment."""

from __future__ import annotations

import os
import pathlib
import tempfile
import unittest
from unittest import mock

from blockbrief.config import env_or, load_env, require_env


class LoadEnvTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env_path = pathlib.Path(self.tmp.name) / ".env"

    def test_loads_key_value_pairs_and_strips_quotes(self):
        self.env_path.write_text('# comment\nOPENAI_API_KEY="sk-test"\nLLM_MODEL=mini\n\nEMPTY=\n')
        with mock.patch.dict(os.environ, {}, clear=True):
            loaded = load_env(self.env_path)

        self.assertEqual(loaded["OPENAI_API_KEY"], "sk-test")
        self.assertEqual(loaded["LLM_MODEL"], "mini")
        self.assertNotIn("EMPTY", loaded)

    def test_existing_environment_wins_over_file(self):
        self.env_path.write_text("OPENAI_API_KEY=file-value\n")
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "env-value"}):
            loaded = load_env(self.env_path)

            self.assertEqual(os.environ["OPENAI_API_KEY"], "env-value")
            self.assertNotIn("OPENAI_API_KEY", loaded)

    def test_missing_file_returns_empty(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            loaded = load_env(pathlib.Path(self.tmp.name) / "nope.env")

        self.assertEqual(loaded, {})


class EnvHelpersTests(unittest.TestCase):
    def test_require_env_raises_with_actionable_message(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                require_env("MISSING_KEY")

    def test_env_or_returns_default_when_unset(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(env_or("LLM_MODEL", "gpt-4o-mini"), "gpt-4o-mini")
