#!/usr/bin/env python3
"""
Сборка практической работы: markdown -> docx с титульным листом.

Тело документа собирает pandoc, титульник заполняется из title_template.docx
(поля вида {{ department }}) и вставляется первой страницей.

Данные титульника собираются из нескольких источников (поздний важнее раннего):
  1. titlepage.yaml в _shared/ или _shared/docx/ (общее: институт, кафедра, группа)
  2. titlepage.yaml в папках выше документа    (на курс: дисциплина, преподаватель)
  3. блок titlepage в YAML-шапке самого .md    (на работу)
Номер работы, если не задан, берётся из имени файла (pr3.md -> 3), год - текущий.

    python3 build_pr.py pr3.md                 # -> _build/docx/...
    python3 build_pr.py pr3.md -o out.docx
    python3 build_pr.py pr3.md --no-title

Нужно: pip install docxtpl docxcompose pyyaml
Файлы reference.docx, gost.lua и title_template.docx лежат рядом со скриптом.
"""
import argparse
import datetime
import re
import shutil
import subprocess
import sys
import tempfile
import os
from pathlib import Path

import yaml
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docxcompose.composer import Composer
from docxtpl import DocxTemplate

HERE = Path(__file__).resolve().parent
SHARED = HERE.parent
ROOT = SHARED.parent
BUILD_DIR = ROOT / "_build" / "docx"
LUA = HERE / "gost.lua"
CONFIG_NAME = "titlepage.yaml"
STYLE_PREFIX = "TP"   # префикс стилей титульника, чтобы они не мешали основному тексту


def template_path(name: str) -> Path:
    current = HERE / name
    old = SHARED / name
    return old if not current.is_file() and old.is_file() else current


def load_yaml(path: Path) -> dict:
    try:
        return yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError) as e:
        print(f"Не удалось прочитать {path}: {e}", file=sys.stderr)
        return {}


def read_frontmatter_titlepage(md_path: Path) -> dict:
    text = md_path.read_text(encoding="utf-8")
    m = re.match(r"^---\s*\n(.*?)\n(?:---|\.\.\.)\s*\n", text, re.S)
    if not m:
        return {}
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as e:
        sys.exit(f"Ошибка в YAML-шапке {md_path.name}: {e}")
    return dict(meta.get("titlepage") or {})


def collect_context(md_path: Path) -> tuple[dict, bool]:
    """Возвращает (контекст, есть_ли_вообще_данные_для_титульника)."""
    ctx: dict = {}
    sources = [directory / CONFIG_NAME for directory in (SHARED, HERE)
               if (directory / CONFIG_NAME).is_file()]
    # папки выше документа: от самой дальней к ближайшей
    seen = {path.resolve() for path in sources}
    chain = []
    for d in md_path.parent.parents:
        f = d / CONFIG_NAME
        if f.exists() and f.resolve() not in seen:
            chain.append(f)
            seen.add(f.resolve())
    own = md_path.parent / CONFIG_NAME
    if own.exists() and own.resolve() not in seen:
        chain.insert(0, own)
    sources += list(reversed(chain))
    for f in sources:
        ctx.update(load_yaml(f))
    front = read_frontmatter_titlepage(md_path)
    ctx.update(front)
    ctx.setdefault("year", datetime.date.today().year)
    if "number" not in ctx:
        m = re.search(r"(\d+)", md_path.stem)
        if m:
            ctx["number"] = int(m.group(1))
    return ctx, bool(front or sources)


def build_relative_path(md_path: Path) -> Path:
    if md_path.is_relative_to(ROOT):
        return md_path.relative_to(ROOT)
    return Path("_external") / md_path.relative_to(md_path.anchor)


def run_pandoc(md_path: Path, out_path: Path) -> None:
    text = md_path.read_text(encoding="utf-8")
    work_dir = out_path.parent
    resource_path = os.pathsep.join((str(md_path.parent), str(work_dir)))
    cmd = ["pandoc", "-f", "markdown+lists_without_preceding_blankline",
           "--resource-path", resource_path, str(md_path)]
    env = dict(os.environ)
    # mermaid-filter должен идти ДО lua-фильтра
    if re.search(r"(?:`{3,}|~{3,})\s*\{?\.?mermaid\b", text):
        if not shutil.which("mermaid-filter"):
            sys.exit("В документе есть mermaid, но mermaid-filter не найден.")
        cmd += ["-F", "mermaid-filter"]
        env["TMPDIR"] = str(work_dir)
        env.setdefault("MERMAID_FILTER_SCALE", "3")
        env.setdefault("MERMAID_FILTER_WIDTH", "1200")
        env.setdefault("MERMAID_FILTER_BACKGROUND", "white")

        # Раньше фильтр искал эти файлы в папке исходного документа.
        for key, filename in {
            "MERMAID_FILTER_MERMAID_CONFIG": ".mermaid-config.json",
            "MERMAID_FILTER_PUPPETEER_CONFIG": ".puppeteer.json",
            "MERMAID_FILTER_MERMAID_CSS": ".mermaid.css",
        }.items():
            config = md_path.parent / env.get(key, filename)
            if config.is_file():
                env[key] = str(config)
    if LUA.exists():
        cmd += ["--lua-filter", str(LUA)]
    reference = template_path("reference.docx")
    if reference.is_file():
        cmd += ["--reference-doc", str(reference)]
    cmd += ["-o", str(out_path)]
    try:
        subprocess.run(cmd, check=True, cwd=work_dir, env=env)
    except subprocess.CalledProcessError as error:
        log = work_dir / "mermaid-filter.err"
        if log.is_file() and log.stat().st_size:
            saved_log = BUILD_DIR / "_logs" / build_relative_path(md_path).with_suffix(".mermaid.log")
            saved_log.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(log, saved_log)
            print(f"Журнал Mermaid сохранён в {saved_log}", file=sys.stderr)
        sys.exit(f"Pandoc завершился с кодом {error.returncode}.")
    except FileNotFoundError:
        sys.exit("Pandoc не найден. Проверьте, что он установлен и доступен в PATH.")


def fill_title(context: dict, out_path: Path) -> None:
    template = template_path("title_template.docx")
    if not template.is_file():
        sys.exit(f"Нет шаблона титульника: {template}")
    tpl = DocxTemplate(str(template))
    missing = sorted(tpl.get_undeclared_template_variables() - set(context))
    if missing:
        print("Внимание: не заданы поля титульника: " + ", ".join(missing),
              file=sys.stderr)
    tpl.render(context, autoescape=True)
    tpl.save(str(out_path))


def isolate_styles(doc: Document) -> None:
    """Делает стили титульника независимыми: переименовывает их с префиксом и
    убирает признак «по умолчанию», чтобы при склейке они не затронули стили
    основного текста (Normal, Heading 1 и т.д.)."""
    styles_el = doc.styles.element
    body = doc.element.body
    by_id = {st.get(qn("w:styleId")): st for st in styles_el.findall(qn("w:style"))}

    used = {el.get(qn("w:val")) for tag in ("w:pStyle", "w:rStyle", "w:tblStyle")
            for el in body.iter(qn(tag))}
    default_ids = {}
    for sid, st in by_id.items():
        if st.get(qn("w:default")) == "1":
            default_ids[st.get(qn("w:type"))] = sid
    used |= set(default_ids.values())

    keep, todo = set(), list(used)
    while todo:
        sid = todo.pop()
        if sid in keep or sid not in by_id:
            continue
        keep.add(sid)
        for tag in ("w:basedOn", "w:next", "w:link"):
            ref = by_id[sid].find(qn(tag))
            if ref is not None:
                todo.append(ref.get(qn("w:val")))

    for sid, st in by_id.items():
        if sid not in keep:
            styles_el.remove(st)
            continue
        st.set(qn("w:styleId"), STYLE_PREFIX + sid)
        if qn("w:default") in st.attrib:
            del st.attrib[qn("w:default")]
        name = st.find(qn("w:name"))
        if name is not None:
            name.set(qn("w:val"), f"{STYLE_PREFIX} {name.get(qn('w:val'))}")
        for tag in ("w:aliases",):
            for el in st.findall(qn(tag)):
                st.remove(el)
        for tag in ("w:basedOn", "w:next", "w:link"):
            ref = st.find(qn(tag))
            if ref is not None:
                if ref.get(qn("w:val")) in keep:
                    ref.set(qn("w:val"), STYLE_PREFIX + ref.get(qn("w:val")))
                else:
                    st.remove(ref)

    def rename(tag):
        for el in body.iter(qn(tag)):
            el.set(qn("w:val"), STYLE_PREFIX + el.get(qn("w:val")))
    for tag in ("w:pStyle", "w:rStyle", "w:tblStyle"):
        rename(tag)

    # абзацы и таблицы без явного стиля жили на стиле «по умолчанию» титульника
    def ensure(parent_tag, pr_tag, style_tag, type_name, insert_at_start=True):
        sid = default_ids.get(type_name)
        if sid is None or sid not in keep:
            return
        for el in body.iter(qn(parent_tag)):
            pr = el.find(qn(pr_tag))
            if pr is None:
                pr = OxmlElement(pr_tag)
                el.insert(0, pr)
            if pr.find(qn(style_tag)) is None:
                st = OxmlElement(style_tag)
                st.set(qn("w:val"), STYLE_PREFIX + sid)
                pr.insert(0, st)
    ensure("w:p", "w:pPr", "w:pStyle", "paragraph")
    ensure("w:tbl", "w:tblPr", "w:tblStyle", "table")


def set_page_break_before(el) -> bool:
    if el.tag != qn("w:p"):
        return False
    ppr = el.find(qn("w:pPr"))
    if ppr is None:
        ppr = OxmlElement("w:pPr")
        el.insert(0, ppr)
    if ppr.find(qn("w:pageBreakBefore")) is not None:
        return True
    pb = OxmlElement("w:pageBreakBefore")
    idx = 0
    for i, child in enumerate(ppr):
        if child.tag in (qn("w:pStyle"), qn("w:keepNext"), qn("w:keepLines")):
            idx = i + 1
    ppr.insert(idx, pb)
    return True


def merge(title_path: Path, body_path: Path, out_path: Path) -> None:
    """Основной документ остаётся «хозяином» (его стили, поля, нумерация
    страниц); титульник дописывается в конец и переносится в начало."""
    title = Document(str(title_path))
    isolate_styles(title)

    master = Document(str(body_path))
    body_el = master.element.body
    content = lambda: [e for e in body_el if e.tag != qn("w:sectPr")]
    before = content()
    composer = Composer(master)
    composer.append(title)
    new = content()[len(before):]

    def is_blank(e):
        return (e.tag == qn("w:p")
                and not "".join(e.itertext()).strip()
                and e.find(".//" + qn("w:drawing")) is None
                and e.find(".//" + qn("w:pict")) is None
                and e.find(".//" + qn("w:sectPr")) is None)

    # пустые абзацы в конце титульника только вытолкнут разрыв на лишнюю страницу
    while new and is_blank(new[-1]):
        body_el.remove(new.pop())

    if before:
        first = before[0]
        for e in new:
            first.addprevious(e)
        # разрыв страницы - на первом настоящем абзаце основного текста
        # (перед ним pandoc может поставить закладки bookmarkStart)
        target = next((e for e in before if e.tag == qn("w:p")), None)
        if target is not None:
            set_page_break_before(target)
        else:
            br = OxmlElement("w:p")
            r = OxmlElement("w:r")
            b = OxmlElement("w:br")
            b.set(qn("w:type"), "page")
            r.append(b)
            br.append(r)
            first.addprevious(br)

    doc = composer.doc
    # Титульный лист считается первой страницей, но номер на нём не ставится
    doc.sections[0].different_first_page_header_footer = True
    doc.save(str(out_path))


def publish(source: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        candidate = Path(tmp) / output.name
        shutil.copyfile(source, candidate)
        candidate.replace(output)


def clean_exports(apply: bool) -> None:
    if BUILD_DIR.resolve() != BUILD_DIR:
        sys.exit(f"Каталог очистки перенаправлен символьной ссылкой: {BUILD_DIR}")
    files = sorted(path for path in BUILD_DIR.rglob("*")
                   if not path.is_symlink() and path.is_file()
                   and not path.name.startswith("~$")
                   and (path.suffix.lower() == ".docx" or path.name.endswith(".mermaid.log")))
    if not files:
        print("В _build/docx нет файлов для очистки.")
        return
    for path in files:
        if apply:
            path.unlink()
        print(path.relative_to(ROOT))
    if not apply:
        print("Для удаления перечисленных файлов запустите pr --clean --apply.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("md", type=Path, nargs="?")
    ap.add_argument("-o", "--output", type=Path)
    ap.add_argument("--no-title", action="store_true", help="собрать без титульника")
    ap.add_argument("--clean", action="store_true", help="показать файлы для очистки")
    ap.add_argument("--apply", action="store_true", help="удалить файлы при очистке")
    args = ap.parse_args()

    if args.clean:
        if args.md or args.output or args.no_title:
            ap.error("--clean используется отдельно от сборки документа")
        clean_exports(args.apply)
        return
    if args.apply:
        ap.error("--apply используется вместе с --clean")
    if args.md is None:
        ap.error("укажите исходный Markdown-файл")

    md = args.md.resolve()
    if not md.is_file():
        ap.error(f"Markdown-файл не найден: {md}")
    out = (args.output or BUILD_DIR / build_relative_path(md).with_suffix(".docx")).resolve()
    if out == md:
        ap.error("путь вывода совпадает с исходным Markdown-файлом")

    with tempfile.TemporaryDirectory() as tmp:
        body = Path(tmp) / "body.docx"
        run_pandoc(md, body)
        result = body
        if not args.no_title:
            context, has_data = collect_context(md)
            if has_data:
                title = Path(tmp) / "title.docx"
                fill_title(context, title)
                result = Path(tmp) / "result.docx"
                merge(title, body, result)
            else:
                print("Нет данных для титульника, собираю без него.", file=sys.stderr)
        publish(result, out)
    print(f"Готово: {out}")


if __name__ == "__main__":
    main()
