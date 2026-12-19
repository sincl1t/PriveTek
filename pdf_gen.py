"""Create a Cyrillic PDF; paths do not depend on the launch directory."""
from collections import Counter
from datetime import datetime
from pathlib import Path
from uuid import uuid4
from fpdf import FPDF
from fpdf.enums import MethodReturnValue
from report_insights import breach_count_lines, insights
from report_data import prepare, SOURCE_URLS, display_time, leakcheck_breach_summary
from report_overview import from_checks, summarize as snapshot_counts

BASE_DIR = Path(__file__).resolve().parent
NAVY = (27, 26, 82)
CYAN = (24, 187, 212)
INK = (40, 48, 66)
MUTED = (105, 116, 135)
PALE = (245, 248, 252)
LOGO_PATH = BASE_DIR / 'assets' / 'privetek-logo.png'
LEAKCHECK_CLASS_LABELS = {
    'address': 'Адрес',
    'city': 'Город',
    'company_name': 'Название компании',
    'country': 'Страна',
    'dob': 'Дата рождения',
    'email': 'Адрес электронной почты',
    'first_name': 'Имя',
    'full_name': 'Полное имя',
    'gender': 'Пол',
    'id': 'Идентификатор',
    'ip': 'IP-адрес',
    'ip1': 'IP-адрес',
    'ip2': 'IP-адрес',
    'last_name': 'Фамилия',
    'middle_name': 'Дополнительное имя',
    'name': 'Имя',
    'origin': 'Сайт, на котором использовались учётные данные',
    'password': 'Пароль',
    'phone': 'Номер телефона',
    'profile_name': 'Имя профиля',
    'qqmail': 'Адрес электронной почты QQ Mail',
    'region': 'Регион',
    'ssn': 'Номер социального страхования США',
    'state': 'Штат или область',
    'street': 'Улица',
    'title': 'Должность',
    'username': 'Имя пользователя',
    'zip': 'Почтовый индекс',
}
BREACH_CLASS_LABELS = {
    'Passwords': 'пароли', 'Email addresses': 'email', 'Phone numbers': 'телефоны',
    'Names': 'имена', 'Usernames': 'имена пользователей', 'IP addresses': 'IP-адреса',
    'Dates of birth': 'даты рождения', 'password': 'пароли', 'email': 'email',
    'username': 'имена пользователей', 'phone': 'телефоны', 'first_name': 'имена',
    'last_name': 'фамилии', 'address': 'адреса', 'ip': 'IP-адреса',
}


class BrandedPDF(FPDF):
    def header(self):
        if LOGO_PATH.is_file():
            # Embed the user's original transparent PNG without altering the artwork.
            self.image(str(LOGO_PATH), x=16, y=7, w=82)
        else:
            self.set_font('DejaVu', size=18)
            self.set_text_color(*NAVY)
            self.set_xy(18, 15)
            self.cell(82, 10, 'PriveTek')
        self.set_font('DejaVu', size=8)
        self.set_text_color(*MUTED)
        self.set_xy(120, 21)
        self.cell(72, 5, 'Отчёт о цифровом следе', align='R')
        self.set_draw_color(*CYAN)
        self.set_line_width(.65)
        self.line(18, 40, 192, 40)
        self.set_y(48)
        self.set_text_color(*INK)

    def footer(self):
        self.set_draw_color(225, 232, 240)
        self.set_line_width(.25)
        self.line(18, 279, 192, 279)
        self.set_font('DejaVu', size=8)
        self.set_text_color(*MUTED)
        self.set_xy(18, 282)
        self.cell(90, 5, 'PriveTek  |  Личный отчёт')
        self.cell(84, 5, f'Страница {self.page_no()} / {{nb}}', align='R')



def render_report(data) -> bytes:
    """Render a report without writing a plaintext file."""
    data = prepare(data)
    from finding_advice import decorate, for_analysis_item
    if isinstance(data.get('identity_resolution'), dict):
        data['identity_resolution'] = decorate(data['identity_resolution'])
    font_path = BASE_DIR / 'DejaVuSansCondensed.ttf'
    if not font_path.is_file():
        raise FileNotFoundError('Нет шрифта DejaVuSansCondensed.ttf рядом с pdf_gen.py')
    pdf = BrandedPDF()
    pdf.set_margins(18, 48, 18)
    pdf.set_auto_page_break(auto=True, margin=23)
    pdf.alias_nb_pages()
    pdf.set_title("PriveTek | Отчёт о цифровом следе")
    pdf.set_author("PriveTek")
    pdf.set_lang("ru-RU")
    pdf.add_font('DejaVu', fname=str(font_path))
    pdf.add_page()

    def paragraph(text, size=11, color=None, link=''):
        pdf.set_font('DejaVu', size=size)
        pdf.set_text_color(*(color or (NAVY if size >= 14 else INK)))
        pdf.multi_cell(0, 6 if size < 14 else 9, text=str(text), align='L',
                       new_x='LMARGIN', new_y='NEXT', link=link)

    def breach_row(breach, show_source=True):
        if pdf.will_page_break(35):
            pdf.add_page()
        paragraph(f"- {breach.get('name', '?')}")
        details = f"Дата утечки: {breach.get('date', 'дата неизвестна')}"
        if show_source:
            details += f". Источник сведений: {breach.get('source', 'HIBP')}."
        paragraph(details, 9)

    def section_title(title):
        paragraph(title, 14)
        pdf.ln(2)

    def next_step_lines(advice):
        if not isinstance(advice, dict):
            return []
        return [(advice['title'], 10, NAVY, '', 5.3),
                (advice['text'], 9, INK, '', 5)] + [
                    (f'{index}. {step}', 9, INK, '', 5)
                    for index, step in enumerate(advice['steps'], 1)]

    def height(text, width, size, leading):
        pdf.set_font('DejaVu', size=size)
        return pdf.multi_cell(width, leading, str(text), align='L', dry_run=True,
                              output=MethodReturnValue.HEIGHT)

    def panel(lines, accent=CYAN):
        # Measure the same wrapped text that will be drawn so cards never overlap.
        inner_width = pdf.epw - 10
        measured = [(text, size, color, link, leading,
                     height(text, inner_width, size, leading))
                    for text, size, color, link, leading in lines if text]
        total = 9 + sum(line[5] + 1.1 for line in measured)
        if total > pdf.h - pdf.t_margin - pdf.b_margin:
            # Unusually long provider text remains readable across normal page breaks.
            for text, size, color, link, _, _ in measured:
                paragraph(text, size, color, link)
            pdf.ln(3)
            return
        if pdf.will_page_break(total + 3):
            pdf.add_page()
        x, y = pdf.l_margin, pdf.get_y()
        pdf.set_fill_color(*PALE)
        pdf.rect(x, y, pdf.epw, total, style='F')
        pdf.set_fill_color(*accent)
        pdf.rect(x, y, 1.1, total, style='F')
        cursor = y + 4
        for text, size, color, link, leading, measured_height in measured:
            pdf.set_xy(x + 5, cursor)
            pdf.set_font('DejaVu', size=size)
            pdf.set_text_color(*color)
            pdf.multi_cell(inner_width, leading, str(text), align='L', link=link,
                           new_x='LMARGIN', new_y='NEXT')
            cursor += measured_height + 1.1
        pdf.set_xy(x, y + total + 3)

    paragraph('Ваш цифровой след', 22)
    pdf.ln(4)
    paragraph('Дата формирования: ' + datetime.now().astimezone().strftime('%d.%m.%Y %H:%M %Z'), 9, MUTED)
    if data.get('demo'):
        paragraph('ДЕМОНСТРАЦИОННЫЙ ОТЧЁТ. Все результаты вымышлены.', 9, MUTED)
    pdf.ln(5)
    counts = snapshot_counts(data.get('identity_resolution')) if data.get('identity_only') else from_checks(data.get('checks'))
    if counts is not None:
        _, actions = insights(data)
        if data.get('identity_only'):
            # Old snapshots may contain finding cards but no rules basis.
            saved_steps = [f"{item.get('source', 'Источник')}: {step}"
                for item in (data.get('identity_resolution') or {}).get('findings', [])
                for step in item.get('next_steps', {}).get('steps', [])]
            from analysis_layer import analyze
            if saved_steps and not analyze(data)['items']:
                actions = saved_steps
        if counts['omitted']:
            paragraph(f"Сводка по {counts['total'] - counts['omitted']} сохранённым проверкам из {counts['total']}. Остальные проверки смотрите в исходном PDF.", 10, MUTED)
        findings = [
            f"Проверки с находками: {counts['found']}. Возможные совпадения: {counts['possible']}.",
            f"Без находок: {counts['not_found']}.",
        ]
        if counts['found'] or counts['possible']:
            findings.extend(breach_count_lines(data))
        elif counts['not_found']:
            findings.append('В источниках с определённым ответом совпадений не найдено.')
        else:
            findings.append('Проверок с определённым результатом пока нет.')

        limits = [
            f"Недоступные проверки: {counts['unavailable']}. Неопределённые ответы: {counts['uncertain']}.",
            f"Пропущено: {counts['skipped']}. Отключено: {counts['disabled']}.",
        ]

        details_link = pdf.add_link()
        for title, body, accent in (
            ('Что нашли', findings, CYAN),
            ('Что не удалось проверить', limits, (205, 150, 51)),
            ('Что делать дальше', actions[:1], CYAN),
        ):
            panel([(title, 17, NAVY, '', 8.3)] +
                  [(line, 14, INK, '', 6.9) for line in body], accent)
        paragraph('Подробности и источники →', 14, (0, 100, 125), details_link)
        pdf.add_page()
        pdf.set_link(details_link, y=pdf.get_y(), page=pdf.page_no())
        if data.get('duplicates_removed'):
            paragraph(f"Одинаковых записей объединено: {data['duplicates_removed']}. Различающиеся результаты сохранены отдельно.", 9)
    from analysis_layer import analyze, lines as analysis_lines
    analysis = analyze(data)
    from ai_summary import display_ids
    selected_ids = display_ids(data.get('analysis_selection',(data.get('identity_resolution') or {}).get('analysis_selection')), analysis)
    if analysis['items'] or ('checks' in data and not data.get('identity_only')):
        if pdf.will_page_break(70):
            pdf.add_page()
        section_title('Приоритеты проверки')
        paragraph(analysis['notice'], 9, MUTED)
        order = {'high': 0, 'review': 1, 'informational': 2, 'excluded': 3}
        by_id = {item['fact_id']: item for item in analysis['items']}
        chosen = ([by_id[item_id] for item_id in selected_ids] if selected_ids is not None else
                  sorted(analysis['items'], key=lambda item: order[item['priority']])[:5])
        for index, line in enumerate(analysis_lines(analysis, selected_ids=selected_ids)):
            lines = [(line, 10, INK, '', 5.3)]
            # With an identity graph the full steps are shown once on each
            # finding card below; raw reports use the priority cards instead.
            if not data.get('identity_resolution') and index < len(chosen):
                lines.extend(next_step_lines(for_analysis_item(chosen[index])))
            panel(lines)
        paragraph('Модель помогла выбрать пункты для сводки; факты и приоритеты проверены правилами.' if selected_ids else 'Классификация и приоритеты рассчитаны по прозрачным правилам. Генеративная модель не использовалась.', 9, MUTED)
        pdf.ln(4)
    resolution = data.get('identity_resolution')
    if resolution:
        from identity_resolution import DECISION_LABELS
        section_title('Связи и принадлежность находок')
        paragraph(resolution['explanation'], 10)
        paragraph('Автоматически объединённых личностей: 0. Отметки относятся только к этой проверке.', 9, MUTED)
        for item in resolution['identifiers'] + resolution['findings']:
            if pdf.will_page_break(55):
                pdf.add_page()
            lines = [(item['title'], 11, NAVY, '', 6),
                     (DECISION_LABELS[item['decision']], 10, INK, '', 5.3)]
            if item.get('identifier_id'):
                labels = {node['id']: node['title'] for node in resolution['identifiers']}
                lines.append(('Основание: результат поиска по ' + labels.get(item['identifier_id'], 'идентификатору') + '. Общий владелец не доказан.', 9, MUTED, '', 5))
                lines.append(('Косвенный признак.' if item['evidence'] == 'indirect_signal' else 'Совпадение по данным источника; не проверка личности.', 9, MUTED, '', 5))
            if item.get('profile_url'):
                lines.append((item['profile_url'], 9, (0, 122, 150), item['profile_url'], 4.8))
            if item.get('identifier_id'):
                lines.extend(next_step_lines(item.get('next_steps')))
            panel(lines)
        if resolution.get('omitted'):
            paragraph('Часть находок не включена в карточку из-за ограничения размера; смотрите полный список проверок.', 9)
        pdf.ln(4)
    sections = [
        ('public_avatars', 'Публичные аватары по email'),
        ('email_breach', 'Утечки данных по email'),
        ('email_registrations', 'Регистрации email на сайтах'),
        ('phone_registrations', 'Регистрации телефона на сайтах'),
        ('username_profiles', 'Публичные профили по username'),
    ]
    if data.get('identity_only'):
        sections = []
    labels = {'found': 'Найдены сведения', 'not_found': 'Находок в источнике нет',
              'possible': 'Возможная регистрация', 'unknown': 'Неопределённый результат',
              'unavailable': 'Проверка недоступна', 'skipped': 'Не проверялось',
              'disabled': 'Проверка отключена'}
    kinds = {'public_avatars': 'avatar', 'email_breach': 'breach', 'email_registrations': 'email', 'phone_registrations': 'phone', 'username_profiles': 'username'}
    for key, title in sections:
        if pdf.will_page_break(73):
            pdf.add_page()
        section_title(title)
        if 'checks' in data:
            entries = [c for c in data['checks'] if c['kind'] == kinds[key]]
            order = {'found': 0, 'possible': 1, 'not_found': 2, 'unknown': 3, 'unavailable': 4, 'skipped': 5, 'disabled': 6}
            entries.sort(key=lambda c: order.get(c.get('status'), 7))
            previous_group = None
            for check in entries:
                group = ('Находки и возможные совпадения' if check['status'] in ('found', 'possible') else
                         'Проверки без находок' if check['status'] == 'not_found' else 'Ограничения проверки')
                if pdf.will_page_break(48):
                    pdf.add_page()
                if group != previous_group:
                    paragraph(group, 9, MUTED)
                    pdf.ln(1)
                    previous_group = group
                status = check['status']
                accent = CYAN if status == 'found' else (205, 150, 51) if status == 'possible' else (182, 194, 208)
                lines = [(f"{check['source']}: {labels.get(status, 'Неопределённый результат')}", 11, NAVY, '', 6),
                         (check.get('reason', ''), 10, INK, '', 5.3)]
                if check.get('query_username'):
                    lines.append(('Проверялся username: ' + check['query_username'], 9, MUTED, '', 4.8))
                if check.get('profile_url'):
                    url = check['profile_url']
                    lines.append(('Профиль: ' + url, 9, (0, 122, 150), url, 4.8))
                if check['source'] in SOURCE_URLS:
                    url = SOURCE_URLS[check['source']]
                    lines.append(('Источник: ' + url, 8.5, MUTED, url, 4.6))
                if status not in ('skipped', 'disabled'):
                    lines.append(('Время проверки: ' + display_time(check.get('checked_at')), 8.5, MUTED, '', 4.6))
                panel(lines, accent)
            if not entries:
                paragraph('Нет сведений о выполнении проверки.')
            if key == 'email_breach':
                breaches = data.get(key) or []
                for breach in (row for row in breaches if row.get('source') != 'LeakCheck'):
                    breach_row(breach)
                    classes = breach.get('data_classes', [])
                    if classes:
                        paragraph('Данные в утечке: ' + ', '.join(BREACH_CLASS_LABELS.get(c, c) for c in classes), 10)
                leakcheck = leakcheck_breach_summary(data)
                if leakcheck is not None:
                    fields = leakcheck['data_classes']
                    category_labels = dict.fromkeys(LEAKCHECK_CLASS_LABELS[field] for field in fields
                                                    if field in LEAKCHECK_CLASS_LABELS)
                    if any(field not in LEAKCHECK_CLASS_LABELS for field in fields):
                        category_labels['Другая категория'] = None
                    category_line = ('Категории данных по всем совпадениям: ' + ' • '.join(category_labels)
                                     if category_labels else '')
                    category_height = height(category_line, pdf.epw, 10, 6) if category_line else 0
                    if pdf.will_page_break(6 + category_height + 35):
                        pdf.add_page()
                    paragraph('Источники утечек LeakCheck', 12, NAVY)
                    if category_line:
                        paragraph(category_line, 10)
                    for breach in (row for row in breaches if row.get('source') == 'LeakCheck'):
                        breach_row(breach, show_source=False)
            pdf.ln(4)
            continue
        items = data.get(key)
        if items is None:
            paragraph('Проверка не выполнена или недоступна.')
        elif not items:
            paragraph('Находок не получено. Это не гарантирует отсутствия данных.')
        else:
            for item in items:
                if key == 'email_breach':
                    paragraph(f"- {item.get('name', '?')} ({item.get('date', 'дата неизвестна')})")
                else:
                    paragraph('- ' + str(item.get('site') or item.get('domain') or 'Неизвестный сайт'))
        pdf.ln(5)
    if data.get('errors') and 'checks' not in data:
        paragraph('Предупреждения', 14)
        for error in data['errors']:
            paragraph('- ' + str(error))
        pdf.ln(5)
    if 'checks' in data and not data.get('identity_only'):
        advice_height = 35 + sum(7 * max(1, (len(action) + 89) // 90) for action in actions)
        if pdf.will_page_break(min(advice_height, 240)):
            pdf.add_page()
        section_title('Что делать дальше')
        for action in actions:
            paragraph('- ' + action, 10)
        pdf.ln(4)
        paragraph('Источники утечек: Have I Been Pwned (https://haveibeenpwned.com/), Powered by LeakCheck (https://leakcheck.io/). Полнота баз не гарантируется.', 9)
    paragraph('Отчёт охватывает только подключённые источники. Ошибки и ограничения источников могут влиять на полноту результатов.', 10)
    return bytes(pdf.output())


def create_report(data, output_dir=None):
    """File export for local demos and audit tools only."""
    content = render_report(data)
    directory = Path(output_dir) if output_dir is not None else BASE_DIR / 'reports'
    directory.mkdir(parents=True, exist_ok=True)
    pdf_path = directory / f'report_{uuid4().hex}.pdf'
    with pdf_path.open('xb') as stream:
        stream.write(content)
    return str(pdf_path)
