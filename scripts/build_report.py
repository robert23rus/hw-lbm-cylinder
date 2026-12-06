"""Build the editable Russian report from completed runs and their figures."""

from __future__ import annotations

import argparse
import ast
import io
import json
import keyword
import os
import shutil
import subprocess
import tokenize
from pathlib import Path

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
DFG = "https://wwwold.mathematik.tu-dortmund.de/~featflow/en/benchmarks/cfdbenchmarking/flow/"
REFERENCE_20 = DFG + "dfg_benchmark1_re20.html"
REFERENCE_100 = DFG + "dfg_benchmark2_re100.html"
COURSE = "https://unexpectedcoder.github.io/computer-sim-labs/homework.html"


def number(value: float, places: int = 3) -> str:
    return f"{value:.{places}f}".replace(".", ",")


def field(paragraph, instruction: str, initial: str = "") -> None:
    for kind in ("begin", "instruction", "separate", "value", "end"):
        run = paragraph.add_run()
        if kind == "instruction":
            element = OxmlElement("w:instrText")
            element.set(qn("xml:space"), "preserve")
            element.text = f" {instruction} "
        elif kind == "value":
            run.text = initial
            continue
        else:
            element = OxmlElement("w:fldChar")
            element.set(qn("w:fldCharType"), kind)
        run._r.append(element)


def link(paragraph, label: str, url: str) -> None:
    element = OxmlElement("w:hyperlink")
    element.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = OxmlElement("w:r")
    properties = OxmlElement("w:rPr")
    for tag, value in (("color", "145E78"), ("u", "single")):
        attribute = OxmlElement("w:" + tag)
        attribute.set(qn("w:val"), value)
        properties.append(attribute)
    run.append(properties)
    text = OxmlElement("w:t")
    text.text = label
    run.append(text)
    element.append(run)
    paragraph._p.append(element)


def math_run(text: str):
    run = OxmlElement("m:r")
    element = OxmlElement("m:t")
    element.set(qn("xml:space"), "preserve")
    element.text = text
    run.append(element)
    return run


def expression(*parts):
    group = OxmlElement("m:e")
    for part in parts:
        group.append(math_run(part) if isinstance(part, str) else part)
    return group


def fraction(numerator: str, denominator: str):
    frac = OxmlElement("m:f")
    for tag, value in (("num", numerator), ("den", denominator)):
        element = OxmlElement("m:" + tag)
        element.append(math_run(value))
        frac.append(element)
    return frac


def index(base: str, subscript: str, superscript: str | None = None):
    element = OxmlElement("m:sSub" if superscript is None else "m:sSubSup")
    element.append(expression(base))
    sub = OxmlElement("m:sub")
    sub.append(math_run(subscript))
    element.append(sub)
    if superscript is not None:
        sup = OxmlElement("m:sup")
        sup.append(math_run(superscript))
        element.append(sup)
    return element


class Report:
    def __init__(self):
        self.doc = Document()
        section = self.doc.sections[0]
        section.page_height, section.page_width = Cm(29.7), Cm(21)
        section.top_margin, section.bottom_margin = Cm(2.0), Cm(1.9)
        section.left_margin, section.right_margin = Cm(2.45), Cm(2.05)
        section.header_distance = section.footer_distance = Cm(0.8)
        section.different_first_page_header_footer = True
        styles = self.doc.styles
        for name, font, size, color, bold, before, after in (
            ("Normal", "Cambria", 11.5, "203042", False, 0, 5),
            ("Heading 1", "Calibri", 18, "183A4F", True, 0, 9),
            ("Heading 2", "Calibri", 13, "1E5E70", True, 7, 4),
            ("Report title", "Calibri", 26, "183A4F", True, 0, 8),
            ("Report contents", "Calibri", 18, "183A4F", True, 0, 7),
            ("Report label", "Calibri", 11, "3F5968", False, 0, 6),
            ("Report caption", "Calibri", 10.5, "315166", False, 4, 5),
            ("Report note", "Calibri", 10.5, "405767", False, 5, 6),
            ("Report code", "Consolas", 9, "203042", False, 0, 6),
        ):
            style = styles[name] if name in styles else styles.add_style(name, WD_STYLE_TYPE.PARAGRAPH)
            style.font.name, style.font.size = font, Pt(size)
            style.font.bold, style.font.color.rgb = bold, RGBColor.from_string(color)
            pf = style.paragraph_format
            pf.line_spacing, pf.space_before, pf.space_after = 1.1, Pt(before), Pt(after)
        self.doc.core_properties.title = "Обтекание цилиндра и образование вихревой дорожки Кармана"
        self.doc.core_properties.subject = "Расчёт методом решёточных уравнений Больцмана D2Q9"
        self.doc.core_properties.author = ""
        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        header.add_run("Компьютерное моделирование   /   Решёточный метод Больцмана").font.size = Pt(9)
        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        field(footer, "PAGE", "1")
        self.equations = self.figures = self.tables = 0

    def paragraph(self, text: str, style: str = "Normal"):
        return self.doc.add_paragraph(text, style)

    def heading(self, text: str, new_page: bool = False):
        paragraph = self.doc.add_heading(text, 1)
        paragraph.paragraph_format.page_break_before = new_page
        return paragraph

    def subheading(self, text: str):
        return self.doc.add_heading(text, 2)

    def equation(self, *parts):
        self.equations += 1
        paragraph = self.doc.add_paragraph()
        pf = paragraph.paragraph_format
        pf.tab_stops.add_tab_stop(Cm(8), WD_TAB_ALIGNMENT.CENTER)
        pf.tab_stops.add_tab_stop(Cm(16.1), WD_TAB_ALIGNMENT.RIGHT)
        paragraph.add_run("\t")
        obj = OxmlElement("m:oMath")
        for part in parts:
            obj.append(math_run(part) if isinstance(part, str) else part)
        paragraph._p.append(obj)
        paragraph.add_run(f"\t({self.equations})")

    def table(self, caption, headers, rows, widths):
        self.tables += 1
        p = self.paragraph(f"Таблица {self.tables} — {caption}", "Report caption")
        p.paragraph_format.keep_with_next = True
        table = self.doc.add_table(rows=0, cols=len(headers))
        table.style = "Table Grid"
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        table.autofit = False
        for column, width in zip(table.columns, widths, strict=True):
            column.width = Cm(width)
        for row_number, items in enumerate([headers, *rows]):
            row = table.add_row()
            row._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
            for cell, value, width in zip(row.cells, items, widths, strict=True):
                cell.width = Cm(width)
                cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = p.paragraph_format.space_before = Pt(2.5)
                r = p.add_run(str(value))
                r.font.name, r.font.size, r.bold = "Calibri", Pt(10.5), row_number == 0
                if row_number == 0:
                    shade = OxmlElement("w:shd")
                    shade.set(qn("w:fill"), "DDEBF0")
                    cell._tc.get_or_add_tcPr().append(shade)

    def figure(self, path: Path, caption: str, width: float = 15.7, max_height: float = 13):
        self.figures += 1
        with Image.open(path) as image:
            width = min(width, max_height * image.width / image.height)
        p = self.doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.paragraph_format.keep_with_next = True
        p.add_run().add_picture(str(path), width=Cm(width))
        self.paragraph(f"Рисунок {self.figures} — {caption}", "Report caption")

    def listing(self, snippet: str):
        """Colour the actual Python excerpt while retaining its indentation."""
        lines = snippet.expandtabs(4).splitlines()
        colors = {}
        for tok in tokenize.generate_tokens(io.StringIO(snippet).readline):
            if tok.type == tokenize.NUMBER:
                color = "8B3814"
            elif tok.type == tokenize.NAME and keyword.iskeyword(tok.string):
                color = "1F42A0"
            elif tok.type == tokenize.COMMENT:
                color = "35704F"
            else:
                continue
            a, b = tok.start, tok.end
            if a[0] == b[0]:
                colors[(a[0], a[1])] = b[1], color
        paragraph = self.doc.add_paragraph(style="Report code")
        shade = OxmlElement("w:shd")
        shade.set(qn("w:fill"), "F0F4F6")
        paragraph._p.get_or_add_pPr().append(shade)
        for row, line in enumerate(lines, 1):
            if row > 1:
                paragraph.add_run().add_break()
            col = 0
            while col < len(line):
                end, color = colors.get((row, col), (col + 1, None))
                if color is None:
                    while end < len(line) and (row, end) not in colors:
                        end += 1
                run = paragraph.add_run(line[col:end])
                if color:
                    run.font.color.rgb = RGBColor.from_string(color)
                col = end


def cover(report, repo_url: str | None):
    def line(text, style="Report label", space=0, centered=True):
        paragraph = report.paragraph(text, style)
        if centered:
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_before = Pt(space)
        return paragraph

    line("[Наименование образовательной организации]")
    line("[Факультет]   ·   [Кафедра]")
    line("Домашнее задание по курсу «Компьютерное моделирование»", space=76)
    line("Обтекание цилиндра и образование вихревой дорожки Кармана", "Report title")
    line("Метод решёточных уравнений Больцмана D2Q9")
    line("Исполнитель   [ФИО]", space=55, centered=False)
    line("Учебная группа   [Группа]", centered=False)
    line("Преподаватель   [Должность и ФИО]", centered=False)
    p = line("Исходные материалы проекта   ", space=14, centered=False)
    link(p, "README.md", "../README.md")
    p = line("Репозиторий   ", centered=False)
    if repo_url:
        link(p, repo_url, repo_url)
    else:
        p.add_run("[Адрес GitHub после публикации]")
    line("[Город]   ·   [Год]", space=54)


def introduction(report):
    p = report.paragraph("Содержание", "Report contents")
    p.paragraph_format.page_break_before = True
    field(report.doc.add_paragraph(), r'TOC \o "1-1" \h \z \u', "Обновите поле содержания в Word.")
    report.heading("1. Цель и постановка задачи")
    report.paragraph("Цель работы — установить, как с ростом числа Рейнольдса меняется течение за неподвижным круглым цилиндром, и измерить частоту срыва вихрей в режиме устойчивых колебаний.")
    report.paragraph("Для этого поток рассчитывается на двумерной решётке. Датчик за цилиндром записывает поперечную скорость. Пространственную картину даёт поле завихренности. Совместный анализ этих величин связывает последовательность срыва вихрей с частотой колебаний в одной точке.")
    report.paragraph("Задачи исследования — реализовать столкновение и перенос, проверить их на простых состояниях, провести серию по числу Рейнольдса и сравнить результат с эталонным течением в канале. Отдельная проверка чувствительности к шагу сетки нужна из-за ступенчатого представления круглой поверхности.")


def theory(report):
    report.heading("2. Решёточная модель потока", True)
    report.paragraph("Рассматривается плоское изотермическое течение вязкой жидкости. В каждом узле хранятся девять населённостей. Индекс i перебирает одну неподвижную компоненту, четыре осевых и четыре диагональных направления. В решёточных единицах шаги по обеим координатам и по времени равны единице. Квадрат скорости звука равен 1/3.")
    report.equation("ρ = ∑ᵢ ", index("f", "i"), ",      ρu = ∑ᵢ ", index("f", "i"), index("c", "i"))
    report.paragraph("В суммах (1) участвуют все девять направлений. Равновесное распределение второго порядка учитывает перенос импульса и даёт слабосжимаемое приближение при малом числе Маха [1–3].")
    report.equation(index("f", "i", "eq"), " = ", index("w", "i"), "ρ [1 + 3qᵢ + ", fraction("9", "2"), "qᵢ² − ", fraction("3", "2"), "|u|²],      qᵢ = cᵢ·u")
    report.paragraph("Вес неподвижной компоненты равен 4/9, каждого осевого направления — 1/9, каждого диагонального — 1/36. Веса в сумме дают единицу. Положительный знак линейного члена в (2) обеспечивает правильный первый момент равновесия.")
    report.equation(index("f", "i", "*"), " = ", index("f", "i"), " + ", fraction("1", "τ"), " (", index("f", "i", "eq"), " − ", index("f", "i"), ")")
    report.equation(index("f", "i"), "(x + cᵢ, t + 1) = ", index("f", "i", "*"), "(x,t)")
    report.paragraph("Столкновение (3) изменяет локальное распределение, сохраняя его массу и импульс. Перенос (4) сдвигает каждую компоненту к соседу. Положительной кинематической вязкости соответствует время релаксации τ > 1/2.")
    report.equation("ν = ", fraction("τ − 1/2", "3"), ",      Re = ", fraction("ŪD", "ν"), ",      Ma = ", fraction("|u|", "cₛ"))
    report.paragraph("В (5) D обозначает диаметр, Ū — среднюю входную скорость. Плотность и давление связаны изотермическим уравнением состояния. Абсолютный уровень давления можно выбрать произвольно, а перепады в одних и тех же решёточных единицах определяет выражение (6).")
    report.equation("p − ", index("p", "ref"), " = ", fraction("ρ − ρ₀", "3"))


def boundaries(report, sample):
    report.heading("3. Геометрия, границы и единицы", True)
    report.paragraph("Постановка воспроизводит размеры двумерного эталона DFG [5, 6]. Длина канала 2,2 м, высота 0,41 м, диаметр цилиндра 0,10 м. Центр расположен в точке (0,20 м; 0,20 м). Он на 5 мм ниже оси канала. Это небольшое смещение входит в геометрию эталона и нарушает точную симметрию.")
    report.table("Условия на границах расчётной области", ["Участок", "Реализация"], [
        ["Вход", "Профиль параболический, поперечная скорость равна нулю. После восстановления по Zou–He неравновесную часть проецируют на моменты напряжения второго порядка. Масса и импульс сохраняются [4, 7]."],
        ["Стенки", "Возврат населённости в противоположное направление на половине звена. Входные и выходные сечения остаются открытыми."],
        ["Цилиндр", "Круг задаётся маской твёрдых узлов. Звенья, пересекающие маску, отражают населённости. Дискретная поверхность ступенчатая."],
        ["Выход", "Задаётся плотность ρₗᵦ = 1. Скорость и неравновесную часть соседнего слоя после столкновения используют для экстраполяции на выход [8]. У эталона DFG задано естественное условие на напряжение."],
    ], [3.1, 13.1])
    report.equation("uₓ(y) = 6Ū ", fraction("y", "H"), " (1 − ", fraction("y", "H"), "),      uᵧ(y) = 0")
    report.paragraph("В сечении (7) средняя скорость равна Ū, максимальная — 1,5Ū. Для серии физических режимов вязкость фиксирована на уровне 0,001 м²/с. При заданном Re скорость в метрах в секунду равна Re·0,001/0,10. Переход в решёточные единицы сохраняет число Рейнольдса.")
    report.equation("Δx = ", fraction("D", "Dₗᵦ"), ",      Δt = Δx ", fraction("Ūₗᵦ", "Ū"), ",      t* = ", fraction("tŪ", "D"))
    report.paragraph(f"Для иллюстрируемого режима шаг по пространству равен {number(sample['dx_m'], 5)} м, шаг по времени — {number(sample['dt_s'], 7)} с. Физическая скорость равна решёточной скорости, умноженной на Ū/Ūₗᵦ. Плотность масштабируется на фоновую ρ∞. Чтобы получить давление в паскалях, к p∞ добавляют решёточное отклонение (ρₗᵦ − 1)/3, умноженное на ρ∞(Ū/Ūₗᵦ)².")


def implementation(report, root):
    report.heading("4. Реализация и воспроизводимость", True)
    report.paragraph("Начальное поле заполняется равновесными населённостями для входной параболы и постоянной плотности. Скорость внутри маски цилиндра равна нулю. Переход от этого состояния к обтеканию конечного тела оставляет начальный участок временного ряда, который исключается из оценки частоты.")
    report.paragraph("Ядро использует две решётки населённостей. Сначала оно заполняет значения на граничных звеньях. Затем узел собирает входящие населённости от соседей, вычисляет плотность и скорость и записывает результат столкновения в другую решётку. Массивы меняются ролями после каждого шага. Внутренний цикл компилируется Numba.")
    source = (root / "lbm_core.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    eq = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "equilibrium")
    snippet = "\n".join(source.splitlines()[eq.body[1].lineno - 1:eq.end_lineno])
    report.paragraph("Листинг 1 — Расчёт равновесных населённостей в функции equilibrium модуля lbm_core.py", "Report caption")
    report.listing(snippet)
    report.table("Сохраняемые данные одного режима", ["Файл", "Содержание и интерпретация"], [
        ["signals.csv", "Шаг, безразмерное время t*, поперечная скорость датчика в решёточных единицах, коэффициенты сопротивления и подъёмной силы."],
        ["fields.npz", "Конечные поля плотности, обеих компонент и модуля скорости, давления и маска цилиндра. Первая ось массива задаёт y, вторая — x."],
        ["case.json", "Сетка, шаги, параметры режима, интервал измерений, диагностика плотности и расходов, оценка частоты при разрешённых колебаниях."],
        ["frames.npz", "Кадры завихренности и соответствующие моменты t* для визуализируемого режима."],
    ], [3.25, 12.95])
    report.paragraph("После установки зависимостей серия и её визуализация воспроизводятся из корня проекта двумя командами.")
    report.paragraph("python main.py study --out results\npython main.py render --input results --out docs/media", "Report code")


def measurement(report, sample):
    report.heading("5. Метод измерения вихревого следа", True)
    report.paragraph("Датчик расположен в ближайшем жидком узле к точке (4D, 2D), то есть на расстоянии двух диаметров вниз по течению от центра цилиндра. Уход вихря вверх или вниз меняет поперечную скорость v. Для сравнения режимов используется её отношение к средней входной скорости. Скорость на датчике и силы регистрируются с одинаковым шагом.")
    report.equation("Cᴅ = ", fraction("2Fₓ", "ρ∞Ū²D"), ",      Cʟ = ", fraction("2Fᵧ", "ρ∞Ū²D"))
    report.paragraph("В формулах (9) силы приведены к единице длины цилиндра. Для их вычисления суммируются импульсы, передаваемые звеньями жидкости на отражающую поверхность. Здесь сила сопротивления направлена вдоль потока, а подъёмная сила поперёк.")
    report.equation("St = ", fraction("fD", "Ū"), " = ", fraction("1", "T*"), ",      ζ = ", fraction("∂uᵧ", "∂x"), " − ", fraction("∂uₓ", "∂y"))
    report.paragraph("Частота f в (10) соответствует полному циклу, от срыва вихря с одной стороны цилиндра до следующего срыва с той же стороны. Период T* оценивается по восходящим пересечениям среднего уровня сигнала v/Ū после переходного участка. Моменты пересечения интерполируются линейно. Интервал между вихрями противоположного знака составляет приблизительно половину цикла.")
    report.paragraph("Частота публикуется при наличии как минимум трёх полных интервалов датчика и четырёх однонаправленных пересечений сигнала подъёмной силы. Относительный разброс интервалов должен быть не более 8 %, отношение меньшего СКО сигнала к большему в половинах окна — не менее 0,75, расхождение частот датчика и подъёмной силы — не более 8 %. Дополнительно СКО v/Ū должно достигать 0,001.")
    report.paragraph("Эти критерии ограничивают автоматическое обнаружение периодичности на конечном отрезке. Малые колебания вблизи перехода могут сохраняться дольше выбранного времени наблюдения. Оценка снизу по амплитуде защищает от обнаружения «периода» в численном шуме.")
    report.paragraph(f"В режиме, выбранном для анимации, измерительное окно начинается при t* = {number(sample['window_start'], 1)} и заканчивается при t* = {number(sample['t_end'], 1)}. Цвет поля для анимации задаёт безразмерная завихренность ζD/Ū с сохранением её знака.", "Report note")


def verification(report, summary):
    report.heading("6. Верификация и контроль баланса", True)
    val = summary["validation"]
    report.paragraph("Уравнения проверяются на состояниях, для которых ответ известен независимо от исследуемой вихревой дорожки. Моменты равновесия позволяют обнаружить ошибку знака в линейном члене или пропуск одной из девяти населённостей. Баланс масс и передачу импульса на граничных звеньях рассматривают отдельно.")
    report.subheading("Профиль Пуазейля в канале без цилиндра")
    steps = f"{val['poiseuille_steps']:,}".replace(",", "\u202f")
    report.paragraph(f"В дополнительном расчёте с удалённым препятствием задана парабола (7) и проведено {steps} шагов. В среднем сечении найден вектор продольных скоростей в центрах жидких ячеек. Его сравнение с параболой в тех же координатах проверяет совместную работу переноса, столкновения и стенок.")
    report.equation("ε₂ = ", fraction("‖uₓ − uаналит‖₂", "‖uаналит‖₂"))
    report.paragraph(f"Относительная ошибка профиля по формуле (11) составляет {number(100 * val['poiseuille_l2'], 4)} %. Канал инициализируется с развитым профилем. Такая постановка проверяет сохранение формы течения при эволюции и граничных условиях.")
    report.subheading("Масса и импульс")
    if val.get("closed_mass_rel") is not None and val.get("closed_momentum_error") is not None:
        report.paragraph(f"В отдельной проверке производственное ядро столкновений и переноса работает на периодической сетке 13 × 7. Начальные населённости получают малым возмущением равновесия с фиксированным зерном 228. За {val['closed_steps']} шагов максимальное относительное изменение полной массы равно {val['closed_mass_rel']:.2e}, максимальная норма изменения суммарного импульса в решёточных единицах — {val['closed_momentum_error']:.2e}.")
    else:
        report.paragraph("При локальном столкновении контролируются нулевой и первый моменты распределения. При отражении нормальный импульс меняет знак, а обмен с телом учитывается как сила.")
    max_flux = max(case["mass_flux_rel"] for case in summary["cases"])
    max_mach = max(case["max_mach"] for case in summary["cases"])
    report.paragraph(f"В канале с открытым входом и выходом в последнем кадре сравниваются массовые расходы Q = Σᵧρuₓ через оба сечения. Наибольшее по серии мгновенное отношение |Qвых − Qвх|/|Qвх| равно {number(100 * max_flux, 3)} %. Оно включает изменение запасённой в канале массы. Максимальное по конечным полям число Маха составляет {number(max_mach, 3)}.")
    report.subheading("Проверки программной реализации")
    report.paragraph("Набор pytest охватывает геометрию, сохранение моментов, согласованность расчёта одним или несколькими блоками и устойчивость входа на грубой сетке. Независимый сигнал с известной частотой проверяет извлечение полного периода. Отдельные проверки охватывают стационарный и нарастающий сигналы, а также ориентацию полей при визуализации.")


def regime_table(report, cases):
    report.heading("7. Серия расчётов по числу Рейнольдса", True)
    base_d = min(c["diameter"] for c in cases)
    base = sorted((c for c in cases if c["diameter"] == base_d), key=lambda c: c["re"])
    first = base[0]
    report.paragraph(f"В серию вошло {len(cases)} расчётов. На исходной сетке {first['nx']} × {first['ny']} исследовано {len(base)} режимов. В физических единицах менялась скорость на входе, положение цилиндра и граничные условия сохранялись. Средняя решёточная скорость равна {number(first['mean_speed'])}, а τ подбирается по выражению (5).")
    rows = []
    for c in sorted(cases, key=lambda item: (item["diameter"], item["re"])):
        rows.append([number(c["re"], 0), str(c["diameter"]), number(c["u_phys"], 2), number(c["tau"], 4),
                     number(c["probe_rms"], 5), number(c["cd_mean"], 3),
                     number(c["frequency_star"], 4) if c["frequency_star"] is not None else "—"])
    report.table("Динамика следа в серии расчётов", ["Re", "Dₗᵦ", "Ū, м/с", "τ", "СКО v/Ū", "⟨Cᴅ⟩", "St"], rows, [1.4, 1.65, 2.05, 2.5, 3.1, 2.8, 2.6])
    report.paragraph("СКО вычислено после вычитания среднего по окну. Прочерк в последнем столбце означает, что измерение не удовлетворило критериям раздела 5. Среднее сопротивление рассчитано по всем отсчётам этого окна.", "Report note")
    accepted = [c for c in base if c["frequency_star"] is not None]
    if accepted:
        values = ", ".join(str(int(c["re"])) for c in accepted)
        report.paragraph(f"На основной сетке периодический сигнал разрешён для Re = {values}. Длительность наблюдения и число испытанных режимов ограничивают локализацию перехода. Предел применимости измеренной частоты задают проверка по подъёмной силе и сравнение с более мелкой сеткой.")
    else:
        report.paragraph("Критерии периодичности на основной сетке не выполнены. По этой серии можно сравнивать амплитуды сигналов и средние силы. Для частоты нужны дополнительные расчёты.")
    report.subheading("Что определяет знак на карте вихрей")
    report.paragraph("Положительная завихренность соответствует локальному вращению против часовой стрелки при оси y, направленной вверх. Поперечная скорость на датчике показывает прохождение структур в одной точке, а карта завихренности показывает их положение во всём следе. При сравнении кадров важны общий масштаб цвета и одинаковая неподвижная область просмотра.")


def figures(report, media, sample):
    re_text = number(sample["re"], 0)
    d_text = str(sample["diameter"])
    report.heading("8. Пространственная картина течения", True)
    report.figure(media / "flow.png", f"Завихренность в следе за цилиндром. Re = {re_text}, диаметр {d_text} шагов. На карте противоположным знакам вращения соответствуют два цвета.", max_height=8.0)
    report.figure(media / "fields.png", f"Конечные поля режима Re = {re_text} на сетке {sample['nx']} × {sample['ny']}. Стрелки показывают направление скорости, цветовые шкалы — модуль скорости, перепад давления, плотность и завихренность.", max_height=12.2)
    report.paragraph(f"В рассматриваемом конечном кадре безразмерная плотность в жидких ячейках лежит от {number(sample['density_min'], 5)} до {number(sample['density_max'], 5)}. Перепады давления связаны с этими отклонениями по уравнению состояния. При сравнении скоростей и давления маска исключает узлы твёрдого цилиндра.")
    report.heading("9. Временной сигнал и частота срыва", True)
    report.figure(media / "signals.png", "Временная динамика датчика и результаты исследования по серии. Безразмерное время нормировано на D/Ū.", max_height=11.6)
    fv = sample["frequency_star"]
    if fv is not None:
        f_hz = fv * sample["u_phys"] / 0.1
        report.paragraph(f"Для Re = {re_text} на сетке с Dₗᵦ = {d_text} зарегистрировано {sample['periods']} полных интервалов между восходящими пересечениями среднего уровня. По ним St = {number(fv, 5)}. В физических единицах средней скорости {number(sample['u_phys'], 2)} м/с соответствуют частота {number(f_hz, 3)} Гц и период {number(1 / f_hz, 3)} с.")
    else:
        report.paragraph("Для показанного режима устойчивый период по принятым критериям не выделен. Оценка частоты для него оставлена открытой.")
    report.paragraph("Частота зависит от того, по какому сигналу считать циклы. Индикатор v/Ū и подъёмная сила различают направления отклонения следа. В продольной силе два события противоположного знака за один цикл могут дать близкие максимумы. Оценка по одному лишь сопротивлению способна удвоить частоту.")


def convergence(report, summary, media):
    report.heading("10. Сопоставление с эталоном и влияние сетки", True)
    cases = summary["cases"]
    rows = []
    measures = ((20, "cd_mean", "⟨Cᴅ⟩", summary["reference_cd20"]),
                (100, "frequency_star", "St", summary["reference_st100"]))
    for re, key, label, reference in measures:
        for c in sorted((c for c in cases if c["re"] == re), key=lambda c: c["diameter"]):
            value = c[key]
            error = "—" if value is None else number(100 * abs(value-reference) / abs(reference), 2)
            rows.append([str(re), str(c["diameter"]), label, number(reference, 5),
                         number(value, 5) if value is not None else "—", error])
    report.table("Сравнение с DFG 2D-1 и 2D-2 [5, 6]", ["Re", "Dₗᵦ", "Величина", "Эталон", "Расчёт", "|δ|, %"], rows,
                 [1.3, 1.55, 3.0, 3.5, 3.5, 3.35])
    report.paragraph("Для Re = 20 используется стационарный коэффициент сопротивления эталона 2D-1. Для Re = 100 выбран опубликованный результат 2D-2 для уровня сетки 6 и шага k = 1/200. В обеих задачах Re и St определены через среднюю скорость входной параболы. Сопоставление с течением в неограниченном пространстве потребовало бы другой эталонной задачи.")
    for re, key, label, _ in measures:
        group = sorted((c for c in cases if c["re"] == re), key=lambda c: c["diameter"])
        if len(group) < 2 or any(c[key] is None for c in [group[0], group[-1]]):
            continue
        small, large = group[0], group[-1]
        delta = 100 * abs(large[key]-small[key]) / abs(large[key])
        report.paragraph(f"При Re = {re} переход от {small['diameter']} к {large['diameter']} узлам на диаметр изменяет {label} с {number(small[key], 5)} до {number(large[key], 5)}. Разность относительно значения на более мелкой сетке составляет {number(delta, 2)} %.")
    report.paragraph("Интерпретацию отклонений ограничивают положение эффективной границы на ступенчатом цилиндре, экстраполяция неравновесной части на выходе и слабая сжимаемость. При изменении диаметра в узлах изменяется также расположение звеньев на окружности. Наблюдаемые различия дают оценку сеточной чувствительности.")
    report.figure(media / "validation.png", "Контроль профиля Пуазейля и чувствительности оценки частоты к пространственному разрешению.", max_height=6.8)


def closing(report, summary):
    report.heading("11. Выводы и источники", True)
    cases = summary["cases"]
    c20 = max((c for c in cases if c["re"] == 20), key=lambda c: c["diameter"])
    c100 = max((c for c in cases if c["re"] == 100), key=lambda c: c["diameter"])
    f100 = c100["frequency_star"]
    report.paragraph(f"Построена модель D2Q9 для плоского канала с круглым цилиндром. Для Re = 20 на сетке с {c20['diameter']} узлами на диаметр получен средний коэффициент сопротивления {number(c20['cd_mean'], 4)} при эталонном значении {number(summary['reference_cd20'], 4)}. Относительное СКО поперечной скорости на датчике равно {number(c20['probe_rms'], 6)}.")
    if f100 is not None:
        delta = 100 * abs(f100-summary["reference_st100"]) / summary["reference_st100"]
        report.paragraph(f"При Re = 100 на сетке с {c100['diameter']} узлами на диаметр зарегистрировано периодическое течение со St = {number(f100, 4)}. Оценка расходится с ориентиром DFG на {number(delta, 2)} %. Колебания датчика и подъёмной силы дают согласованную частоту согласно принятому критерию. Поле завихренности позволяет связать один период сигнала с повторением рисунка следа.")
    else:
        report.paragraph(f"При Re = 100 на сетке с {c100['diameter']} узлами на диаметр заданные критерии не позволили установить устойчивую частоту. По этой реализации нельзя сообщить подтверждённое значение St для сравнения с DFG.")
    resolved = [c for c in cases if c["diameter"] == 20 and c["frequency_star"] is not None]
    if len(resolved) > 1:
        low, high = min(resolved, key=lambda c: c["re"]), max(resolved, key=lambda c: c["re"])
        freq_low, freq_high = [c["frequency_star"]*c["u_phys"]/0.1 for c in (low, high)]
        report.paragraph(f"В серии с Dₗᵦ = 20 при изменении Re от {number(low['re'], 0)} до {number(high['re'], 0)} частота выросла с {number(freq_low, 2)} до {number(freq_high, 2)} Гц. Частота в герцах учитывает как изменение безразмерного периода, так и рост скорости набегающего потока.")
    report.paragraph("Для уточнения области начала периодического срыва потребовались бы более длинные наблюдения и меньший шаг по Re. Модель применима к низкоскоростному двумерному течению.")
    report.subheading("Источники")
    report.paragraph("1. Учебный курс «Компьютерное моделирование». Лекция 4 «Решётчатый газ», § 4.3 и § 5.2. Рекомендации «О выполнении заданий по курсу», § 4–5.")
    for prefix, label, target in (
        ("2. Методические указания к домашнему заданию. ", "Модель решёточного газа LBM", COURSE),
        ("3. Qian Y. H., d’Humières D., Lallemand P. Europhysics Letters, 1992. ", "Lattice BGK Models for Navier–Stokes Equation", "https://doi.org/10.1209/0295-5075/17/6/001"),
        ("4. Zou Q., He X. Physics of Fluids, 1997. ", "On pressure and velocity boundary conditions for the lattice Boltzmann BGK model", "https://doi.org/10.1063/1.869307"),
        ("5. FeatFlow, TU Dortmund. ", "DFG flow around cylinder benchmark 2D-1, steady case (Re = 20)", REFERENCE_20),
        ("6. FeatFlow, TU Dortmund. ", "DFG flow around cylinder benchmark 2D-2, time-periodic case (Re = 100)", REFERENCE_100),
        ("7. Latt J., Chopard B. Mathematics and Computers in Simulation, 2006. ", "Lattice Boltzmann Method with regularized pre-collision distribution functions", "https://arxiv.org/abs/physics/0506157"),
        ("8. Guo Z., Zheng C., Shi B. Chinese Physics, 2002. ", "Non-equilibrium extrapolation method for velocity and pressure boundary conditions in the lattice Boltzmann method", "https://doi.org/10.1088/1009-1963/11/4/310"),
    ):
        link(report.paragraph(prefix), label, target)


def export_pdf(docx_path):
    """Repaginate and update the TOC in Word, or export via LibreOffice."""
    if os.name == "nt" and shutil.which("powershell"):
        command = """
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
$doc = $null
try {
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $doc = $word.Documents.Open($env:LBM_REPORT_DOCX)
    $null = $doc.Fields.Update()
    $doc.Repaginate()
    foreach ($toc in $doc.TablesOfContents) { $toc.Update() }
    $doc.Repaginate()
    foreach ($toc in $doc.TablesOfContents) { $toc.UpdatePageNumbers() }
    $doc.Save()
    $doc.ExportAsFixedFormat($env:LBM_REPORT_PDF, 17)
} finally {
    if ($null -ne $doc) { $doc.Close(0) }
    $word.Quit()
}
"""
        env = dict(os.environ, LBM_REPORT_DOCX=str(docx_path.resolve()),
                   LBM_REPORT_PDF=str(docx_path.with_suffix(".pdf").resolve()))
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
                       env=env, check=True)
    else:
        executable = shutil.which("soffice") or shutil.which("libreoffice")
        if executable is None:
            raise SystemExit("Для экспорта PDF нужен Microsoft Word или LibreOffice.")
        subprocess.run([executable, "--headless", "--convert-to", "pdf", "--outdir",
                        str(docx_path.parent), str(docx_path)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--summary", type=Path, default=ROOT / "results" / "summary.json")
    parser.add_argument("--media", type=Path, default=ROOT / "docs" / "media")
    parser.add_argument("--output", type=Path, default=ROOT / "report" / "Отчёт.docx")
    parser.add_argument("--repo-url", help="Адрес опубликованного репозитория для титульного листа.")
    parser.add_argument("--pdf", action="store_true", help="Экспортировать также PDF.")
    args = parser.parse_args()
    summary = json.loads(args.summary.read_text(encoding="utf-8"))
    sample = next(case for case in summary["cases"] if case["id"] == summary["showcase_id"])
    r = Report()
    cover(r, args.repo_url)
    introduction(r)
    theory(r)
    boundaries(r, sample)
    implementation(r, ROOT)
    measurement(r, sample)
    verification(r, summary)
    regime_table(r, summary["cases"])
    figures(r, args.media, sample)
    convergence(r, summary, args.media)
    closing(r, summary)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    r.doc.save(args.output)
    if args.pdf:
        export_pdf(args.output)
    print(args.output)


if __name__ == "__main__":
    main()
