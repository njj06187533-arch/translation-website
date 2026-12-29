# 译页

英文论文 PDF 翻译工作台，支持本地 Ollama、Gemini 及兼容接口，提供中文译文和双语 PDF 输出。

完整使用步骤见 [使用说明](使用说明.md)，协作与版本保存要求见 [AGENTS.md](AGENTS.md)。

## 本地启动

在 Windows 中双击“译页.exe”或“启动译页.vbs”。服务启动后访问 http://127.0.0.1:18976/ 。

请保留整个项目文件夹。当前启动器使用 runtime.json 中列出的 Python 环境，换电脑后需要配置可用环境并安装 requirements.txt 中的依赖。

## 版本保存

本项目单独保存在 translation-website 仓库。data/、论文文件、翻译结果、密钥及测试生成物通过 .gitignore 排除。

推送 GitHub 用于保存源码和历史版本。翻译服务、模型及运行环境仍需另外启动或部署。
