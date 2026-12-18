"""Native tabbed ST editor and code navigation."""
import re
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("GtkSource", "5")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gio, GLib, Gtk, GtkSource, Pango

from gxst import GXProject, STError, XMLProgram, compile_source, device, export_program, parse


_ASSETS = "/usr/share/gx-monitor"


def _icon(name, size):
    return Gtk.Image(icon_name=f"gx-{name}-symbolic", pixel_size=size)


def _tool(icon, tooltip, size, label):
    button = Gtk.Button(tooltip_text=tooltip, css_classes=["code-tool"])
    button.update_property([Gtk.AccessibleProperty.LABEL], [tooltip])
    if label:
        content = Gtk.Box(spacing=4)
        content.append(_icon(icon, size))
        content.append(Gtk.Label(label=label))
        button.set_child(content)
    else:
        button.set_child(_icon(icon, size))
    return button


class Workspace(Gtk.Box):
    def __init__(self, window):
        super().__init__(css_classes=["workspace"], vexpand=True, hexpand=True)
        self.window = window
        self.values = {}
        Gtk.IconTheme.get_for_display(window.get_display()).add_search_path(_ASSETS + "/codicons")
        languages = GtkSource.LanguageManager()
        languages.prepend_search_path(_ASSETS)
        self.language = languages.get_language("st")
        schemes = GtkSource.StyleSchemeManager()
        schemes.prepend_search_path(_ASSETS)
        self.scheme = schemes.get_scheme("gx-dark")
        if self.language is None or self.scheme is None:
            raise RuntimeError("ST 언어 또는 편집기 색상 정의를 찾을 수 없습니다.")
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["code-rail"])
        self.append(rail)
        self.tabs = Gtk.Notebook(scrollable=True, hexpand=True, show_border=False)
        self.append(self.tabs)
        toolbar = Gtk.Box(spacing=1, css_classes=["code-tools"])
        self.tabs.set_action_widget(toolbar, Gtk.PackType.END)
        actions = [
            ("open", "열기", "<Control>o", "folder-opened", self.open_file),
            ("find", "찾기", "<Control>f", "search", self.activate),
            ("labels", "고정 주소 라벨", "<Control>l", "symbol-variable", self.activate),
            ("xml", "IEC 61131-10 XML 내보내기", "<Control>e", "export", self.activate),
            ("new", "새 ST 파일", "<Control>n", "new-file", self.activate),
            ("save", "저장", "<Control>s", "save", self.activate),
            ("check", "검사", "F4", "check", self.activate),
            ("build", "빌드", "F7", "tools", self.activate),
            ("replace", "바꾸기", "<Control>h", None, self.activate),
            ("line", "줄로 이동", "<Control>g", None, self.activate),
            ("close-tab", "탭 닫기", "<Control>w", None, self.activate),
            ("next-tab", "다음 탭", "<Control>Tab", None, self.activate),
            ("prev-tab", "이전 탭", "<Control><Shift>Tab", None, self.activate),
        ]
        for name, label, key, icon, callback in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            window.add_action(action)
            window.get_application().set_accels_for_action("win." + name, [key])
            if icon is None:
                continue
            side = name in ("open", "find", "labels", "xml")
            tooltip = label + "  " + key.upper().replace("<CONTROL>", "Ctrl+")
            button = _tool(icon, tooltip, 21 if side else 16, label if name in ("check", "build") else "")
            button.set_action_name("win." + name)
            (rail if side else toolbar).append(button)
        self.tabs.connect("switch-page", self.switched)
        self.show_document(Editor(self))

    @property
    def current(self):
        return self.tabs.get_nth_page(self.tabs.get_current_page())

    @property
    def modified(self):
        return any(self.tabs.get_nth_page(i).modified for i in range(self.tabs.get_n_pages()))

    def switched(self, tabs, page, index):
        page.show_values(self.values)
        GLib.idle_add(self.focus_page, page)

    def focus_page(self, page):
        if self.current is page:
            page.view.grab_focus()
        return False

    def show_values(self, values):
        self.values = values
        self.current.show_values(values)

    def show_document(self, page):
        for i in range(self.tabs.get_n_pages()):
            other = self.tabs.get_nth_page(i)
            same_file = page.file and other.file and page.file.equal(other.file)
            same_block = page.gxfile and other.gxfile and page.gxfile.equal(other.gxfile) and page.import_name == other.import_name
            if other is page or same_file or same_block:
                self.tabs.set_current_page(i)
                other.view.grab_focus()
                return
        previous = self.current
        idx = self.tabs.append_page(page, page.tab)
        self.tabs.set_tab_reorderable(page, True)
        self.tabs.set_current_page(idx)
        if previous and (page.file or page.gxfile) and previous.blank:
            self.tabs.remove_page(self.tabs.page_num(previous))

    def close_tab(self, page):
        def remove():
            self.tabs.remove_page(self.tabs.page_num(page))
            if self.tabs.get_n_pages() == 0:
                self.show_document(Editor(self))
        if page.modified:
            page.confirm_discard(remove, "이 탭의 소스와 라벨 변경을 버릴까요?")
        else:
            remove()

    def activate(self, action, parameter):
        page = self.current
        name = action.get_name()
        if name == "new":
            self.show_document(Editor(self))
        elif name == "close-tab":
            self.close_tab(page)
        elif name in ("prev-tab", "next-tab"):
            direction = 1 if name == "next-tab" else -1
            self.tabs.set_current_page((self.tabs.get_current_page() + direction) % self.tabs.get_n_pages())
        elif name in ("find", "replace", "line"):
            page.search.open(name)
        else:
            {"save": page.save, "labels": page.edit_labels, "xml": page.export_xml, "check": page.check, "build": page.check}[name](action, parameter)

    def open_file(self, action, parameter):
        Gtk.FileDialog(title="ST · IEC 61131-10 XML · FX5U GX3 열기").open(self.window, None, Editor(self).selected, False)


class _Search(Gtk.Box):
    def __init__(self, editor):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, visible=False, halign=Gtk.Align.END, valign=Gtk.Align.START, css_classes=["code-search"])
        self.editor = editor
        self.buffer = editor.buffer
        self.settings = GtkSource.SearchSettings(wrap_around=True, case_sensitive=False)
        self.context = GtkSource.SearchContext.new(self.buffer, self.settings)
        self.context.connect("notify::occurrences-count", self.count)
        row = Gtk.Box(spacing=3)
        self.append(row)
        self.expand = _tool("chevron-right", "바꾸기  Ctrl+H", 14, "")
        self.expand.connect("clicked", lambda button: self.open("find" if self.repl_row.get_visible() else "replace"))
        self.query = Gtk.Entry(placeholder_text="찾기", width_chars=17, hexpand=True)
        self.query.connect("changed", self.changed)
        self.query.connect("activate", self.next_match)
        self.matches = Gtk.Label(width_chars=7)
        self.up = _tool("arrow-up", "이전 항목  Shift+Enter", 16, "")
        self.down = _tool("arrow-down", "다음 항목  Enter", 16, "")
        self.up.connect("clicked", self.previous)
        self.down.connect("clicked", self.next_match)
        close = _tool("close", "닫기  Esc", 16, "")
        close.connect("clicked", self.dismiss)
        for widget in (self.expand, self.query, self.matches, self.up, self.down, close):
            row.append(widget)
        self.repl_row = Gtk.Box(spacing=3, margin_start=24, visible=False)
        self.append(self.repl_row)
        self.replacement = Gtk.Entry(placeholder_text="바꾸기", hexpand=True)
        self.replacement.connect("activate", self.replace)
        replace = _tool("replace", "하나 바꾸기", 16, "")
        replace.connect("clicked", self.replace)
        replace_all = _tool("replace-all", "모두 바꾸기", 16, "")
        replace_all.connect("clicked", self.replace_all)
        for widget in (self.replacement, replace, replace_all):
            self.repl_row.append(widget)
        keys = Gtk.EventControllerKey()
        keys.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        editor.add_controller(keys)

    def key(self, controller, key, code, state):
        if not self.get_visible():
            return False
        if key == Gdk.KEY_Escape:
            self.dismiss(None)
            return True
        if not self.line and (key == Gdk.KEY_F3 or key == Gdk.KEY_Return and state & Gdk.ModifierType.SHIFT_MASK):
            self.move(bool(state & Gdk.ModifierType.SHIFT_MASK), False)
            return True
        return False

    def open(self, mode):
        selected = self.buffer.get_selection_bounds()
        self.line = mode == "line"
        self.set_visible(True)
        for widget in (self.up, self.down, self.expand):
            widget.set_visible(not self.line)
        self.expand.set_child(_icon("chevron-down" if mode == "replace" else "chevron-right", 14))
        self.repl_row.set_visible(mode == "replace")
        self.query.set_placeholder_text("줄 번호 입력" if self.line else "찾기")
        if self.line:
            self.query.set_text("")
        elif selected and selected[0].get_line() == selected[1].get_line():
            self.query.set_text(self.buffer.get_text(*selected, True))
        self.changed(self.query)
        self.query.grab_focus()
        self.query.select_region(0, -1)

    def dismiss(self, button):
        self.set_visible(False)
        self.settings.set_search_text(None)
        self.editor.view.grab_focus()

    def changed(self, entry):
        word = entry.get_text()
        self.settings.set_search_text(None if self.line or not word else word)
        self.count(self.context, None)
        if not self.line and word:
            self.move(False, True)

    def count(self, context, spec):
        if not self.get_visible():
            return
        if self.line:
            self.matches.set_text(f"1–{self.buffer.get_line_count()}")
            return
        count = context.get_occurrences_count()
        selected = self.buffer.get_selection_bounds()
        index = context.get_occurrence_position(*selected) if selected else 0
        self.matches.set_text(f"{max(0, index)} / {count}" if count >= 0 else "…")

    def next_match(self, widget):
        if not self.line:
            self.move(False, False)
            return
        number = self.query.get_text().strip()
        if not re.fullmatch("[0-9]{1,9}", number) or not 1 <= int(number) <= self.buffer.get_line_count():
            self.matches.set_text("범위 오류")
            return
        point = self.buffer.get_start_iter()
        point.forward_lines(int(number) - 1)
        self.buffer.place_cursor(point)
        self.editor.view.scroll_to_mark(self.buffer.get_insert(), 0.1, True, 0, 0.5)
        self.dismiss(widget)

    def previous(self, button):
        self.move(True, False)

    def move(self, backwards, include):
        if not self.settings.get_search_text():
            return
        bounds = self.buffer.get_selection_bounds()
        start = bounds[0 if backwards or include else 1] if bounds else self.buffer.get_iter_at_mark(self.buffer.get_insert())
        search = self.context.backward if backwards else self.context.forward
        found, first, last, wrapped = search(start)
        if found:
            self.buffer.select_range(first, last)
            self.editor.view.scroll_to_mark(self.buffer.get_insert(), 0.1, True, 0.25, 0.5)
        self.count(self.context, None)

    def replace(self, button):
        bounds = self.buffer.get_selection_bounds()
        if not bounds or self.context.get_occurrence_position(*bounds) <= 0:
            self.move(False, True)
            bounds = self.buffer.get_selection_bounds()
        if bounds and self.context.get_occurrence_position(*bounds) > 0:
            offset = bounds[0].get_offset()
            replacement = self.replacement.get_text()
            self.context.replace(*bounds, replacement, -1)
            self.buffer.place_cursor(self.buffer.get_iter_at_offset(offset + len(replacement)))
            self.move(False, False)

    def replace_all(self, button):
        if self.settings.get_search_text():
            count = self.context.replace_all(self.replacement.get_text(), -1)
            self.editor.notice.set_text(f"{count}개 바꿈")


class Editor(Gtk.Box):
    def __init__(self, workspace):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["document"])
        self.workspace = workspace
        self.window = workspace.window
        self.file = None
        self.etag = None
        self.import_name = "main"
        self.project = None
        self.gxfile = None
        self.gxproject = None
        self.labels = {}
        self.labels_modified = False
        self.values = {}
        self.bom = False
        self.buffer = GtkSource.Buffer(language=workspace.language, style_scheme=workspace.scheme, highlight_matching_brackets=True)
        red = Gdk.RGBA()
        red.parse("#f14c4c")
        self.error_tag = self.buffer.create_tag(None, underline=Pango.Underline.ERROR, underline_rgba=red)
        self.tab = Gtk.Box(spacing=7, css_classes=["code-tab"])
        icon = _icon("file-code", 16)
        icon.add_css_class("tab-icon")
        self.tab.append(icon)
        self.title = Gtk.Label(label="새 ST 파일", xalign=0, width_chars=12, max_width_chars=18, ellipsize=2)
        self.tab.append(self.title)
        self.close_button = _tool("close", "탭 닫기  Ctrl+W", 14, "")
        self.close_button.connect("clicked", lambda button: workspace.close_tab(self))
        self.tab.append(self.close_button)
        self.trail = Gtk.Box(spacing=6, css_classes=["code-path"])
        self.folder = Gtk.Label(xalign=0, ellipsize=2, max_width_chars=24)
        self.trail.append(self.folder)
        self.trail.append(_icon("chevron-right", 13))
        self.trail.append(_icon("code", 15))
        self.filename = Gtk.Label(ellipsize=2, xalign=0, hexpand=True)
        self.trail.append(self.filename)
        self.append(self.trail)
        self.buffer.connect("modified-changed", self.update_title)
        self.gxbar = Gtk.Box(spacing=10, visible=False, css_classes=["code-gx"])
        self.gxinfo = Gtk.Label(xalign=0, wrap=True, hexpand=True)
        self.gxbar.append(self.gxinfo)
        copy_button = Gtk.Button(label="GX3 사본 저장", tooltip_text="선택한 ST 본문으로 새 작업 사본 만들기 · 원본 및 PLC 변경 없음")
        copy_button.connect("clicked", self.save_gx_copy)
        self.gxbar.append(copy_button)
        self.append(self.gxbar)
        overlay = Gtk.Overlay(vexpand=True, hexpand=True)
        self.append(overlay)
        center = Gtk.Box()
        overlay.set_child(center)
        view = GtkSource.View(buffer=self.buffer, show_line_numbers=True, auto_indent=True, monospace=True, tab_width=4, insert_spaces_instead_of_tabs=True)
        self.view = view
        view.add_css_class("source")
        view.set_highlight_current_line(True)
        view.set_smart_backspace(True)
        view.set_smart_home_end(GtkSource.SmartHomeEndType.BEFORE)
        view.set_pixels_above_lines(2)
        view.set_pixels_below_lines(2)
        view.set_top_margin(8)
        view.set_bottom_margin(24)
        view.set_left_margin(15)
        view.set_right_margin(12)
        center.append(Gtk.ScrolledWindow(child=view, hexpand=True, vexpand=True))
        self.map = GtkSource.Map(view=view, css_classes=["minimap"])
        center.append(self.map)
        self.search = _Search(self)
        overlay.add_overlay(self.search)
        footer = Gtk.Box(spacing=12, css_classes=["code-footer"])
        self.append(footer)
        self.notice = Gtk.Label(label="오프라인 편집", wrap=True, xalign=0, hexpand=True, selectable=True)
        footer.append(self.notice)
        self.position = Gtk.Label(label="1행  1열")
        footer.append(Gtk.Button(child=self.position, tooltip_text="줄로 이동  Ctrl+G", action_name="win.line", css_classes=["code-position"]))
        footer.append(Gtk.Label(label="공백 4"))
        footer.append(Gtk.Label(label="UTF-8"))
        footer.append(Gtk.Label(label="{ } ST"))
        self.buffer.connect("changed", self.edited)
        self.buffer.connect("notify::cursor-position", self.cursor_moved)
        self.update_title(self.buffer)

    @property
    def blank(self):
        return not self.file and not self.gxfile and not self.project and not self.modified and not self.buffer.get_char_count()

    def reset_error(self):
        self.buffer.remove_tag(self.error_tag, *self.buffer.get_bounds())
        self.notice.remove_css_class("fault-detail")

    def edited(self, buffer):
        self.reset_error()
        self.notice.set_text("오프라인 편집")

    def check(self, action, parameter):
        source = self.buffer.get_text(*self.buffer.get_bounds(), True)
        self.reset_error()
        try:
            if action.get_name() == "check":
                parse(source)
                self.notice.set_text("구문 검사 통과 · 자료형과 주소는 빌드 시 검사")
                return
            segment = compile_source(source, self.labels)
        except STError as error:
            self.show_error(error)
            return
        self.notice.set_text(f"FX5U 명령 구간 생성 · {segment.steps} 스텝 · 미전송")
        self.preview(segment)

    def show_error(self, error):
        point = self.buffer.get_iter_at_offset(error.offset)
        first = point.copy()
        last = point.copy()
        if last.is_end():
            first.backward_char()
        else:
            last.forward_char()
        self.buffer.apply_tag(self.error_tag, first, last)
        self.buffer.place_cursor(point)
        self.view.grab_focus()
        self.view.scroll_to_mark(self.buffer.get_insert(), 0.15, False, 0, 0)
        self.notice.add_css_class("fault-detail")
        self.notice.set_text(f"{point.get_line()+1}행 {point.get_line_offset()+1}열 · {error}")

    def preview(self, segment):
        dialog = Gtk.Window(title="FX5U 오프라인 빌드", transient_for=self.window, modal=True, default_width=600, default_height=500)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        dialog.set_child(box)
        box.append(Gtk.Label(label=f"FX5UCPU   /   {segment.steps} 스텝   ·   FX5 {len(segment.data)} B   ·   P-code {len(segment.pcode)} B", xalign=0, css_classes=["panel-title"]))
        box.append(Gtk.Label(label="오프라인 비교용입니다. 프로젝트 정보가 없어 PLC에 직접 전송할 수 없습니다.", wrap=True, xalign=0))
        if segment.extended:
            box.append(Gtk.Label(label="D/R/SD 2048~4095는 긴 주소 형식으로 기록합니다. GX와 명령 길이가 다를 수 있습니다.", wrap=True, xalign=0, css_classes=["fault-detail"]))
        view = Gtk.TextView(monospace=True, editable=False, cursor_visible=False, left_margin=12, top_margin=12)
        view.get_buffer().set_text("STEP    IL\n\n" + segment.listing)
        box.append(Gtk.ScrolledWindow(child=view, vexpand=True, has_frame=True))
        actions = Gtk.Box(spacing=8, halign=Gtk.Align.END)
        box.append(actions)

        def save_result(chooser, result, output):
            suffix, data = output
            try:
                file = chooser.save_finish(result)
                if not file.get_basename().endswith(suffix):
                    raise ValueError(f"{suffix} 확장자로 저장하세요.")
                file.replace_contents(data, None, False, Gio.FileCreateFlags.NONE, None)
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    Gtk.AlertDialog(message="저장 오류", detail=str(error)).show(dialog)
                return
            except ValueError as error:
                Gtk.AlertDialog(message=str(error)).show(dialog)
                return
            self.notice.set_text(f"{file.get_basename()} 저장 완료 · 미전송")

        def save_as(button, suffix, data):
            stem = Path(self.file.get_basename()).stem if self.file else self.import_name
            Gtk.FileDialog(title="오프라인 비교용 파일 저장", initial_name=stem + suffix).save(dialog, None, save_result, (suffix, data))

        for label, suffix, data in (("GX 중간 코드", ".pcode", segment.pcode), ("FX5 명령 구간", ".fx5code", segment.data)):
            button = Gtk.Button(label=f"{label} 저장  ({suffix})")
            button.connect("clicked", save_as, suffix, data)
            actions.append(button)
        actions.get_last_child().add_css_class("start")
        dialog.present()

    def cursor_moved(self, buffer, spec):
        cursor = buffer.get_iter_at_mark(buffer.get_insert())
        position = f"{cursor.get_line()+1}행  {cursor.get_line_offset()+1}열"
        token = self.current_token()
        address = self.labels[token] if token in self.labels else token
        if token == address and f"{address}:DINT" in self.values:
            position = f"{address}:DINT  {self.values[address + ':DINT']}    ·    {position}"
        elif address in self.values:
            value = self.values[address]
            shown = ("ON" if value else "OFF") if device(address).bit else str(value)
            position = f"{address}  {shown}    ·    {position}"
        self.position.set_text(position)
        self.search.count(self.search.context, None)

    def show_values(self, values):
        self.values = values
        self.cursor_moved(self.buffer, None)

    def current_token(self):
        cursor = self.buffer.get_iter_at_mark(self.buffer.get_insert())
        line = cursor.copy()
        line.set_line_offset(0)
        end = cursor.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        text = self.buffer.get_text(line, end, True)
        for token in re.finditer(r"\b\w+(?:\.[scnSCN])?\b", text):
            if token.start() <= cursor.get_line_offset() <= token.end():
                return token.group().upper()
        return ""

    def current_address(self):
        name = self.current_token()
        if not name:
            raise ValueError("ST 코드의 디바이스 주소에 커서를 놓으세요. 예) D100")
        if name in self.labels:
            if self.labels[name] is None:
                raise ValueError(f"{name} · 고정 디바이스에 연결된 BOOL/INT 라벨이 필요합니다.")
            return self.labels[name]
        return str(device(name))

    @property
    def modified(self):
        return self.labels_modified or self.buffer.get_modified()

    def update_title(self, buffer):
        name = self.file.get_basename() if self.file else self.import_name + (".xml" if self.project else ".st")
        self.title.set_text(name)
        self.close_button.set_child(_icon("circle-filled" if self.modified else "close", 14))
        self.close_button.set_tooltip_text("미저장 변경 · 탭 닫기" if self.modified else "탭 닫기  Ctrl+W")
        self.title.set_tooltip_text(self.file.get_parse_name() if self.file else name)
        self.filename.set_text(name)
        if self.file:
            self.folder.set_text(self.file.get_parent().get_basename())
        elif self.gxfile:
            self.folder.set_text(self.gxfile.get_basename())
        else:
            self.folder.set_text("Structured Text")

    def confirm_discard(self, proceed, message):
        dialog = Gtk.AlertDialog(message=message, buttons=["취소", "버리기"], cancel_button=0, default_button=0)

        def chosen(dialog, result):
            if dialog.choose_finish(result) == 1:
                proceed()

        dialog.choose(self.window, None, chosen)

    def set_source(self, source):
        self.buffer.begin_irreversible_action()
        self.buffer.set_text(source)
        self.buffer.end_irreversible_action()
        self.buffer.place_cursor(self.buffer.get_start_iter())
        self.labels_modified = False
        self.buffer.set_modified(False)
        self.update_title(self.buffer)

    def write_gx_copy(self, file):
        if not file.get_basename().lower().endswith(".gx3") or file.equal(self.gxfile):
            raise ValueError("원본과 다른 새 .gx3 파일 이름을 선택하세요.")
        _, original, _ = self.gxfile.load_contents(None)
        if original != self.gxproject.data:
            raise ValueError("열었던 GX3 원본이 변경되었습니다. 파일을 다시 열어 확인하세요.")
        source = self.buffer.get_text(*self.buffer.get_bounds(), True)
        data = self.gxproject.source_copy(self.import_name, source)
        stream = file.create(Gio.FileCreateFlags.PRIVATE, None)
        try:
            stream.write_all(data, None)
        finally:
            stream.close(None)
        if self.file is None:
            self.buffer.set_modified(False)
        self.reset_error()
        self.notice.set_text(f"{file.get_basename()} 소스 사본 저장 · 전체 재빌드 필요 · 미전송")

    def save_gx_copy(self, button):
        def write(dialog, result):
            try:
                self.write_gx_copy(dialog.save_finish(result))
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    Gtk.AlertDialog(message="새 GX3 사본을 저장하지 못했습니다.", detail=str(error)).show(self.window)
            except STError as error:
                self.show_error(error)
            except ValueError as error:
                Gtk.AlertDialog(message="GX3 사본 저장 오류", detail=str(error)).show(self.window)

        stem = Path(self.gxfile.get_basename()).stem
        Gtk.FileDialog(title="ST 소스만 변경한 GX3 사본 · 새 파일로 저장", initial_name=stem + "_source.gx3").save(self.window, None, write)

    def choose_gx(self, file, project):
        dialog = Gtk.Window(title="FX5U · ST 가져오기", transient_for=self.window, modal=True, default_width=590, default_height=330)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        dialog.set_child(box)
        box.append(Gtk.Label(label=file.get_basename(), ellipsize=2, css_classes=["panel-title"], xalign=0))
        count = sum(value is not None for value in project.labels.values())
        box.append(Gtk.Label(label=f"ST 본문 {len(project.sources)}개  ·  고정 주소 전역 BOOL/INT {count}개\n원본 GX3는 변경하지 않습니다. 자동 할당 라벨과 FB 정의는 가져오지 않습니다.", wrap=True, xalign=0))
        choices = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(Gtk.ScrolledWindow(child=choices, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER))

        def select(button, name, title):
            self.file, self.etag, self.project, self.bom = None, None, None, False
            self.import_name = name
            self.gxfile, self.gxproject = file, project
            self.gxinfo.set_text(f"{title}  ·  사본은 이전 변환 정보를 제외합니다.\nGX Works3에서 열기와 전체 재빌드 확인 필요")
            self.gxbar.set_visible(True)
            self.labels = project.labels
            self.set_source(project.sources[name])
            self.notice.set_text("Ctrl+S로 본문을 ST 파일로 저장합니다.")
            self.workspace.show_document(self)
            dialog.close()

        for name, source in project.sources.items():
            title = f"이전 빌드 이름  {project.build_titles[name]}" if name in project.build_titles else "이전 빌드 이름 미확인"
            heading = " ".join(source.split())[:68]
            text = Gtk.Label(label=f"{title}   ·   {name}   ·   {len(source.splitlines())}행\n{heading}", xalign=0, ellipsize=3)
            button = Gtk.Button(child=text)
            button.connect("clicked", select, name, title)
            choices.append(button)
        dialog.present()

    def load_source(self, file):
        _, contents, etag = file.load_contents(None)
        if file.get_basename().lower().endswith(".gx3"):
            self.choose_gx(file, GXProject(contents))
            return
        source = contents.decode("utf-8-sig")
        if "\0" in source:
            raise ValueError("UTF-8 ST 텍스트 파일을 선택하세요.")
        project = XMLProgram(source) if file.get_basename().lower().endswith(".xml") else None
        self.gxfile, self.gxproject = None, None
        self.gxbar.set_visible(False)
        self.project = project
        self.labels = project.labels if project else {}
        self.bom = contents.startswith(b"\xef\xbb\xbf")
        if project:
            source = project.source
        self.file, self.etag = file, etag
        self.set_source(source)
        self.workspace.show_document(self)

    def write_source(self, file):
        for i in range(self.workspace.tabs.get_n_pages()):
            other = self.workspace.tabs.get_nth_page(i)
            if other is not self and other.file and other.file.equal(file):
                raise ValueError("다른 탭에서 열려 있는 파일입니다.")
        source = self.buffer.get_text(*self.buffer.get_bounds(), True)
        if file.get_basename().lower().endswith(".gx3"):
            raise ValueError("원본 GX3 프로젝트는 덮어쓸 수 없습니다. ST 또는 XML로 저장하세요.")
        if self.project is None and file.get_basename().lower().endswith(".xml"):
            raise ValueError("XML 내보내기 버튼을 사용하세요.")
        if self.project and not file.get_basename().lower().endswith(".xml"):
            raise ValueError("라벨이 포함된 파일은 .xml 확장자로 저장하세요.")
        data = self.project.serialize(source) if self.project else source.encode("utf-8")
        if self.bom:
            data = b"\xef\xbb\xbf" + data
        _, etag = file.replace_contents(data, self.etag, False, Gio.FileCreateFlags.NONE, None)
        self.file, self.etag = file, etag
        self.labels_modified = False
        self.buffer.set_modified(False)
        self.update_title(self.buffer)

    def selected(self, dialog, result, saving):
        try:
            file = dialog.save_finish(result) if saving else dialog.open_finish(result)
            if saving:
                self.write_source(file)
            else:
                self.load_source(file)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                Gtk.AlertDialog(message="ST 파일 오류", detail=str(error)).show(self.window)
        except ValueError as error:
            Gtk.AlertDialog(message="ST 파일 오류", detail=str(error)).show(self.window)

    def edit_labels(self, action, parameter):
        dialog = Gtk.Window(title="고정 주소 라벨", transient_for=self.window, modal=True, default_width=500, default_height=480)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin_top=18, margin_bottom=18, margin_start=18, margin_end=18)
        dialog.set_child(box)
        if self.project is None:
            stem = Path(self.file.get_basename()).stem if self.file else self.import_name
            project_name = Gtk.Entry(text=stem, placeholder_text="프로그램 이름")
            box.append(Gtk.Label(label="프로그램 이름  ·  적용하면 ST 본문과 아래 라벨로 새 XML을 만듭니다.", wrap=True, xalign=0))
            box.append(project_name)
        box.append(Gtk.Label(label="한 줄에 하나씩 입력하세요. 예) Start = X10  또는  Qty = D100\n비트는 BOOL, 워드는 INT입니다. 행을 지우면 해당 라벨이 삭제됩니다.", xalign=0, wrap=True))
        view = Gtk.TextView(monospace=True, top_margin=8, left_margin=10)
        buf = view.get_buffer()
        buf.set_text("\n".join(f"{name} = {addr}" for name, addr in self.labels.items() if addr is not None))
        box.append(Gtk.ScrolledWindow(child=view, vexpand=True, has_frame=True))
        notice = Gtk.Label(xalign=0, wrap=True, css_classes=["fault-detail"])
        box.append(notice)
        apply = Gtk.Button(label="XML에 적용", halign=Gtk.Align.END, css_classes=["start"])
        box.append(apply)

        def accept(button):
            project = self.project
            try:
                if project is None:
                    source = self.buffer.get_text(*self.buffer.get_bounds(), True)
                    data = export_program(project_name.get_text(), source, {})
                    project = XMLProgram(data.decode("utf-8"))
                project.bind(buf.get_text(*buf.get_bounds(), True))
            except ValueError as error:
                notice.set_text(str(error))
                return
            if self.project is None:
                self.file, self.etag, self.bom = None, None, False
                self.import_name = project_name.get_text()
            self.gxfile, self.gxproject = None, None
            self.gxbar.set_visible(False)
            self.project, self.labels = project, project.labels
            self.labels_modified = True
            self.update_title(self.buffer)
            self.cursor_moved(self.buffer, None)
            self.notice.set_text("라벨 적용됨 · Ctrl+S로 XML 파일을 저장하세요.")
            dialog.close()

        apply.connect("clicked", accept)
        dialog.present()

    def export_xml(self, action, parameter):
        source = self.buffer.get_text(*self.buffer.get_bounds(), True)
        stem = Path(self.file.get_basename()).stem if self.file else self.import_name

        def write(dialog, result):
            try:
                file = dialog.save_finish(result)
                if not file.get_basename().lower().endswith(".xml"):
                    raise ValueError(".xml 확장자로 저장하세요.")
                if self.file and self.file.equal(file):
                    raise ValueError("현재 열려 있는 파일은 저장 버튼을 사용하세요.")
                data = self.project.serialize(source) if self.project else export_program(Path(file.get_basename()).stem, source, self.labels)
                file.replace_contents(data, None, False, Gio.FileCreateFlags.NONE, None)
                self.reset_error()
                self.notice.set_text(f"{file.get_basename()} 내보내기 완료")
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    Gtk.AlertDialog(message="XML 내보내기 오류", detail=str(error)).show(self.window)
            except ValueError as error:
                Gtk.AlertDialog(message=str(error)).show(self.window)

        Gtk.FileDialog(title="IEC 61131-10 XML 내보내기", initial_name=stem + ".xml").save(self.window, None, write)

    def save(self, action, parameter):
        if self.file is None:
            ext = ".xml" if self.project else ".st"
            Gtk.FileDialog(title="파일 저장", initial_name=self.import_name + ext).save(self.window, None, self.selected, True)
            return
        try:
            self.write_source(self.file)
        except (GLib.Error, ValueError) as error:
            Gtk.AlertDialog(message="ST 저장 오류", detail=str(error)).show(self.window)
