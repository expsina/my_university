# Сборка Markdown в Word

Конвертер собирает `.docx` через Pandoc, встраивает картинки и при наличии `titlepage.yaml` добавляет титульный лист. Для Markdown с Mermaid нужен доступный в `PATH` фильтр `mermaid-filter` с рабочим Mermaid CLI. Зависимости Python — `PyYAML`, `python-docx`, `docxtpl` и `docxcompose`.

Если в оболочке уже есть алиас `pr`, он продолжит работать через прежний `_shared/build_pr.py`. Для новой настройки добавьте в `~/.zshrc` строку ниже и откройте новый терминал.

```sh
alias pr='uv run --project ~/university python ~/university/_shared/build_pr.py'
```

## Сборка документа

```sh
pr thesis/master/text/vkr.md
pr thesis/master/text/vkr.md --no-title
pr thesis/master/text/vkr.md -o ~/Downloads/vkr.docx
```

По умолчанию результат попадает в `_build/docx/` с сохранением пути относительно корня репозитория. Например, `thesis/master/text/vkr.md` превращается в `_build/docx/thesis/master/text/vkr.docx`. Используйте `-o`, чтобы сохранить файл для сдачи или дальнейшего редактирования в другом месте.

Скрипт читает настройки титульника из `_shared/titlepage.yaml` и `_shared/docx/titlepage.yaml`, затем из `titlepage.yaml` по пути к исходнику. Настройки из папки работы важнее общих, а блок `titlepage` в YAML-шапке Markdown имеет наивысший приоритет. Относительные пути к изображениям, например `./img/figure.png`, считаются от каталога исходного Markdown. Pandoc встраивает локальные картинки в итоговый Word-файл.

Pandoc и Mermaid работают во временной папке. При ошибке Mermaid непустой журнал сохраняется в `_build/docx/_logs/`. `reference.docx` и `title_template.docx` — локальные шаблоны рядом со скриптом. Если их ещё не перенесли, конвертер берёт файлы из `_shared/`. Шаблон стилей можно восстановить с помощью `make_reference.py`, взяв за основу стандартный `reference.docx` из Pandoc.

## Очистка

```sh
pr --clean
pr --clean --apply
```

Первая команда показывает, какие `.docx` и журналы `*.mermaid.log` есть в `_build/docx/`. Вторая удаляет их. Если редактировали экспорт в Word, сохраните рабочую копию за пределами `_build/docx/` перед очисткой.
