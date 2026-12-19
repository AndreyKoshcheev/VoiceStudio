# Сторонние компоненты и лицензии / Third-Party Notices

Voice Studio распространяется под лицензией **GNU GPL v3 или новее
(GPL-3.0-or-later)** — полный текст в [`LICENSE`](LICENSE). Выбор GPL-3.0-or-later
обусловлен тем, что приложение использует и поставляет вместе с EXE компоненты под
GPL-3.0-or-later (piper-tts, espeak-ng, сборку FFmpeg с `--enable-gpl --enable-version3`).

## Основные сторонние компоненты

| Компонент | Версия | Лицензия | Текст лицензии / примечание |
|---|---|---|---|
| piper-tts | 1.8.0 | GPL-3.0-or-later | `licenses/GPL-3.0.txt`; <https://github.com/OHF-Voice/piper1-gpl> |
| espeak-ng (в составе piper) | — | GPL-3.0-or-later | `licenses/GPL-3.0.txt`; <https://github.com/espeak-ng/espeak-ng> |
| g2pW (в составе piper) | — | Apache-2.0 | `licenses/Apache-2.0.txt` |
| Доп. код piper для иврита | — | MIT | `licenses/piper-hebrew-LICENSE.txt` |
| PySide6 / Shiboken6 / Qt | 6.12.0 | LGPL-3.0 (или коммерческая) | `licenses/LGPL-3.0.txt`, `licenses/Qt-PySide6-NOTICE.txt` |
| edge-tts | 7.3.1 | LGPL-3.0 (и MIT для `srt_composer.py`) | `licenses/edge-tts-LICENSE.txt`; <https://github.com/rany2/edge-tts> |
| imageio-ffmpeg | 0.6.0 | BSD-2-Clause | `licenses/imageio-ffmpeg-LICENSE.txt` |
| FFmpeg (сборка 7.1 essentials) | 7.1 | GPL-3.0 | `licenses/GPL-3.0.txt`, `licenses/FFmpeg-NOTICE.txt`; <https://ffmpeg.org> |
| onnxruntime | 1.32.0 | MIT | `licenses/onnxruntime-LICENSE.txt` |
| websockets | 15.0.1 | BSD-3-Clause | `licenses/websockets-LICENSE.txt` |

Остальные транзитивные зависимости (numpy, aiohttp, aiohappyeyeballs, aiosignal,
attrs, certifi, frozenlist, idna, multidict, propcache, tabulate, typing_extensions,
yarl, pathvalidate, flatbuffers, protobuf, jsonschema и др., см.
`requirements-lock.txt`) распространяются под свободными лицензиями MIT, BSD,
Apache-2.0, MPL-2.0 и PSF-2.0. Их лицензии указаны в метаданных пакетов
(`*.dist-info`), а тексты, предоставляемые пакетами, включаются в сборку
`App/_internal`.

## Голосовая модель Piper «Руслан»

Модель `ru_RU-ruslan-medium` (файлы `*.onnx` и `*.onnx.json`) **не входит** в
репозиторий и не покрывается лицензией исходного кода Voice Studio. Она
загружается отдельно из публичного репозитория голосов Piper
(<https://huggingface.co/rhasspy/piper-voices>) по запросу пользователя.

Согласно карточке модели [`models/MODEL_CARD`](models/MODEL_CARD) и карточке
корпуса Ruslan (<https://ruslan-corpus.github.io/>), модель/датасет
распространяются под лицензией **Creative Commons Attribution-NonCommercial-ShareAlike
4.0 International (CC BY-NC-SA 4.0)**:
<https://creativecommons.org/licenses/by-nc-sa/4.0/> (текст —
`licenses/CC-BY-NC-SA-4.0.txt`). Это означает, в частности, некоммерческое
использование и сохранение той же лицензии для производных материалов.

## Сервис Microsoft Edge TTS

Онлайн-озвучка через Edge TTS использует неофициальный веб-сервис Microsoft и
библиотеку edge-tts. Текст озвучки передаётся стороннему сервису; условия
использования сервиса определяются Microsoft. Voice Studio не аффилирован с
Microsoft. Для полностью локальной работы используйте Piper или другой
подключённый движок.

## Ответственность пользователя

Пользователь самостоятельно отвечает за соблюдение прав на озвучиваемые тексты,
выбранные голоса, скачанные модели и условия сервисов, которые он использует.
