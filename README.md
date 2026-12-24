# University

Личный архив учёбы и исследований: бакалавриат, магистратура, поступление в аспирантуру, выпускные работы, диссертация и статьи.

## Быстрый старт

Установите [uv](https://docs.astral.sh/uv/getting-started/installation/) и Git. На macOS с Homebrew достаточно `brew install uv`. Для новой копии без старых бинарников в истории используйте поверхностное клонирование.

```sh
git clone --depth 1 https://github.com/expsina/my_university.git university
cd university
uv run bootstrap.py
```

[Скрипт](bootstrap.py) подберёт Python 3.13 через uv, установит все группы из [uv.lock](uv.lock) в `.venv` и включит nbstripout для этого клона. Если в папке уже есть вручную настроенная `.venv`, сначала сохраните её отдельно. При синхронизации uv удаляет лишние пакеты.

### Выборочная установка

Для базового окружения со сборкой Word и загрузчиками ВКР выполните `uv sync --locked`. Дополнительные группы описаны в [pyproject.toml](pyproject.toml). Для ручной настройки фильтра выполните `uv run --locked nbstripout --install --attributes .gitattributes` из корня проекта.

| Задача | Команда |
| --- | --- |
| Расчёты, сетки и профилирование | `uv sync --locked --group science` |
| Загрузка данных Hugging Face и Kaggle | `uv sync --locked --group datasets` |
| JupyterLab и анализ данных | `uv run --locked --group notebooks jupyter lab` |
| Ноутбуки с PyTorch и OpenCV | `uv run --locked --group neural jupyter lab` |
| [FastAPI и PostgreSQL](master/03_term/architect/practice/pr4/code/README.md) | `uv sync --locked --group api` |
| Все группы | `uv sync --locked --all-groups` |

Для скрипта перейдите в каталог работы и выполните, например, `uv run --group science python pr3.py`. В редакторе выберите интерпретатор из корневой `.venv`. Повторный `uv sync` удаляет пакеты невыбранных групп.

Для сборки `annoy` в группе ноутбуков может понадобиться компилятор C++ (на macOS — Command Line Tools). Для [сборки Word](_shared/docx/README.md) отдельно установите Pandoc и перенесите локальные шаблоны. Для Wordstat заполните `YANDEX_API_KEY` и `YANDEX_FOLDER_ID` в локальном `.env`. Для Kaggle настройте учётные данные отдельно.

Добавляйте зависимости через `uv add` или `uv add --group science имя-пакета`. Сохраняйте в Git и `pyproject.toml`, и `uv.lock`.

### Ноутбуки и Git

Git хранит настройки фильтра локально. Запустите `uv run bootstrap.py` один раз в каждом клоне и повторите после переноса папки или пересоздания окружения.

При `git add` фильтр убирает вывод ячеек и счётчики выполнения из копии для коммита. На диске результаты остаются до перезаписи ноутбука, например при переключении ветки. Сохраняйте важные результаты отдельно. Проверить настройку можно командой `uv run --locked nbstripout --status`.

## Структура

```
university/
├── bachelor/          # бакалавриат: NN_term / предмет / тип материала
├── master/            # магистратура: та же схема
├── thesis/            # бакалаврская и магистерская ВКР, диссертация (phd)
├── research/          # научные статьи и конференции
├── admission/         # поступление (master, phd)
├── library/           # книги и учебники по предметам (не в git)
├── _build/            # локальные результаты сборки, включая Word (не в git)
└── _shared/           # общие шаблоны и справочники
```

### Учебные семестры

Схема: `уровень / NN_term / предмет / тип_материала`.

```
bachelor/05_term/data_analysis/
├── lectures/
├── practice/
├── homework/
├── data/              # локальные датасеты и выгрузки
└── exam/
```

Git игнорирует новые файлы в папках `data/` предметов бакалавриата и магистратуры. Для конкретной работы используйте подпапку, например `data/pr5/`.

Внутри семестра рядом с предметами могут лежать:
- `term_paper/` — курсовая работа;
- `analytic_paper/` — аналитическая работа.

Подпапки создаются по мере надобности, пустые не держим.

### ВКР и диссертация (`thesis/`)

В `thesis/` хранится архив бакалаврской ВКР и ведётся работа над магистерской. В [разделе диссертации](thesis/phd/README.md) собраны рабочие формулировки темы, материалы к обсуждению с научным руководителем и заметки по литературе. Общая навигация есть в [thesis/README.md](thesis/README.md).

### Научные работы (`research/`)

У каждой статьи своя папка под `research/papers/`. [Раздел научных работ](research/README.md) содержит список рукописей, порядок работы и ссылку на шаблон карточки статьи.

### Поступление (`admission/`)

Материалы к поступлению в магистратуру лежат в `admission/master/`. В [разделе поступления в аспирантуру](admission/phd/README.md) можно вести заметки о требованиях и сроках. [Портфолио](admission/phd/portfolio/README.md) содержит реестр достижений и ссылку на собранный PDF.

### Библиотека (`library/`)

Книги и учебники, подпапки названы так же, как предметы.
Папка в `.gitignore`: файлы остаются только на диске, бэкап делается отдельно.

## Соглашения об именах

- Только латиница, нижний регистр, подчёркивания вместо пробелов.
- Без кириллицы, скобок и пробелов в именах файлов и папок.
- Номера с нулём в начале: `01_term`, `lab_03`.
- Предметы называются короткими английскими слагами (список ниже).
- Файлы: `тип_номер_тема`, например `lab_03_regression.pdf`, `hw_05.pdf`.
- Служебные папки начинаются с `_` (`_shared`, `_archive`).

## Слаги предметов

### Бакалавриат
| Семестр | Предметы |
|---|---|
| 01_term | linear_algebra |
| 05_term | data_analysis, math_modeling, stat_multidimensional, stat_non_numeric, stat_population, stat_sectors |
| 06_term | forecasting, stat_business, stat_multidimensional, stat_sampling, stat_social |
| 07_term | applied_analytics, artificial_intelligence, data_visualization, econometrics, finance_report, national_accounting, psychology, stat_finance, stat_risk |

### Магистратура
| Семестр | Предметы |
|---|---|
| 01_term | hardware_software_dev, intellectual_technologies, professional_orientation, science_research_work |
| 02_term | data_analysis, data_warehouse, english, nonlinear_dynamic |
| 03_term | architect, data_mining, math_modeling, neural_networks, parallelism, projects_planning |

`stat_multidimensional` шёл в 5 и 6 семестрах, книги лежат в `library/stat_multidimensional`.

## Локальные материалы и резервные копии

В Git хранятся исходники, ноутбуки, тексты и небольшие таблицы. [Список исключённых файлов](local-files.txt) фиксирует пути на момент перехода на uv. В него вошли PDF, изображения, двоичные файлы, контрольные точки Jupyter и CSV от 5 МБ. Для новых больших таблиц добавляйте отдельные пути в `.gitignore` или используйте локальный каталог `data/`.

Перенесите нужные материалы с прежнего устройства с сохранением относительных путей. Без них часть ноутбуков не найдёт данные, а в отчётах не отобразятся иллюстрации. Отдельно сохраните `library/`, `.env`, офисные документы, шаблоны и локальные данные. В `.local-archive/` на исходном компьютере лежат копии крупных ноутбуков с результатами вычислений.

Если на другом устройстве уже есть старый клон, скопируйте нужные файлы за пределы репозитория **до** `git pull`. Git удалит из рабочей папки файлы, исключённые этим коммитом. В истории они останутся.
