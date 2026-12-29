# Third-party projects

This workbench calls separately installed, unmodified upstream packages. Their source code, notices, authorship and licenses remain with the respective projects. Complete workbench source is included in this folder.

- PDFMathTranslate-next: https://github.com/PDFMathTranslate/PDFMathTranslate-next — AGPL-3.0. Tested installed version: 2.10.2.
- BabelDOC: https://github.com/funstory-ai/BabelDOC — AGPL-3.0. Tested installed version: 0.8.2.
- PyMuPDF: https://github.com/pymupdf/PyMuPDF — upstream licensing applies. Tested installed version: 1.28.2.
- Zotero PDF2zh reference only: https://github.com/guaguastandup/zotero-pdf2zh . This workbench does not copy its server or use its configuration files.
- Ollama and Qwen3 are optional separately installed model software and model weights. Their respective licenses apply. No model weights are shipped in the application source.

The Python adapter imports `pdf2zh_next.config.model.SettingsModel` and `pdf2zh_next.high_level.do_translate_async_stream`. PDFMathTranslate-next then invokes BabelDOC. Model providers are not endorsed by this workbench.

Current-machine runtime discovery is in runtime.json. The small exe is only a launcher; Launcher.cs contains its complete source. It is not a bundled redistribution of the upstream Python packages.
