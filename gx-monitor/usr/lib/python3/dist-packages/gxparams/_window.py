"""GX-style parameter lists and tables for offline FX5U and amplifier settings."""
from decimal import Decimal

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

from ._project import POSITION, Parameters, check_value


_SECTIONS = (
    ("CPU Parameter", ("0", "PID", "MemoryCard")),
    ("Module Parameter", ("EthernetPort", "InputAnswerTime", "AnalogInput", "AnalogOutput")),
    ("High Speed I/O", ("HighSpeedIO", "HighSpeedIO11001", "HighSpeedIO12001", "HighSpeedIO13001", POSITION, "HighSpeedIO22001")),
)
_TITLES = {
    "0": "CPU Parameter", "PID": "PID Control Setting", "MemoryCard": "Memory Card", "EthernetPort": "Ethernet Port",
    "AnalogInput": "Analog Input", "AnalogOutput": "Analog Output", "InputAnswerTime": "Input Response Time",
    "HighSpeedIO": "High Speed I/O", "HighSpeedIO11001": "General/Interrupt/Pulse Catch", "HighSpeedIO12001": "High Speed Counter",
    "HighSpeedIO13001": "Pulse Width Measurement", POSITION: "Positioning", "HighSpeedIO22001": "PWM",
}
_PID_GROUPS = {
    "mv": "Output Value (MV)", "kp": "Control Parameter", "cycle": "Operation Cycle",
    "output": "Control Output", "upper": "Output Limiter Function", "flag": "Temperature Rise Completion Judgement Function",
}
_TERMS = {
    "Max. Speed": "최고속도 (제한 속도)", "Bias Speed": "바이어스 속도", "Command Speed": "지령 속도",
    "Acceleration Time": "가속 시간", "Deceleration Time": "감속 시간", "Pulse Output Mode": "펄스 출력 모드",
    "Unit Setting": "단위 설정", "Positioning Address": "위치결정 주소", "OPR Direction": "원점 복귀 방향",
    "Position loop gain": "위치 루프 게인", "Speed loop gain": "속도 루프 게인", "Speed integral compensation": "속도 적분 보상",
    "Speed differential compensation": "속도 미분 보상", "IP Address": "IP 주소", "Subnet Mask": "서브넷 마스크",
}


def _term(field):
    name = field["name"]
    if name in _TERMS:
        return _TERMS[name]
    if "speed limit" in name.lower() or "spd. cmd." in name.lower():
        return "속도 제한"
    if "gain" in name.lower():
        return "게인"
    return ""


def _search_text(value):
    return "".join(value.casefold().split())


def _label(text, style):
    return Gtk.Label(label=text, xalign=0, css_classes=[style])


def _button(text, callback):
    button = Gtk.Button(label=text)
    button.connect("clicked", callback)
    return button


def _limits(field):
    kind = field["type"]
    if kind in ("Hex", "Dec"):
        return " / ".join(f"{low} ~ {high}" for low, high in field["limits"]) + ("  HEX" if kind == "Hex" else "")
    if field["locked"]:
        return "읽기 전용"
    if kind == "PIDAddress":
        return ", ".join(field["limits"])
    if kind in ("UInteger", "Integer", "TimeSpan", "PIDNumber"):
        low, high, step = field["limits"]
        return f"{Decimal(low) / field['scale']} ~ {Decimal(high) / field['scale']}"
    if "devices" in field:
        return ", ".join(f"{name}{low} ~ {name}{high}" for name, low, high, octal in field["devices"])
    if kind == "String":
        return f"{field['limits'][0]} ~ {field['limits'][1]}자"
    return ""


def _choice_factory():
    factory = Gtk.SignalListItemFactory()

    def setup(factory, item):
        item.set_child(Gtk.Label(xalign=0, ellipsize=3, max_width_chars=14, hexpand=True))

    def bind(factory, item):
        item.get_child().set_text(item.get_item().get_string())

    factory.connect("setup", setup)
    factory.connect("bind", bind)
    return factory


class ParameterWindow(Gtk.Window):
    def __init__(self, parent, add_watch):
        super().__init__(title="FX5UCPU  ·  파라미터 설정", transient_for=parent, modal=True, hide_on_close=True, destroy_with_parent=True, default_width=1220, default_height=790)
        self.add_css_class("parameters")
        self.data = Parameters()
        self.add_watch = add_watch
        self.values = {}
        self.address = None
        self.errors = {}
        self.file = None
        self.etag = None
        self.target = "FX5UCPU"
        self.page = POSITION
        self.group = 1
        self.selection = "1205"
        self.pid_number = 1
        self.controls = {}
        self.factory = _choice_factory()
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, margin_start=10, margin_end=10, margin_top=10, margin_bottom=10)
        self.set_child(outer)
        top = Gtk.Box(spacing=9)
        outer.append(top)
        top.append(_label("설정 대상", "pr-strong"))
        self.targets = ["FX5UCPU", *sorted(self.data.servo)]
        self.models = Gtk.DropDown.new_from_strings(self.targets)
        self.models.set_enable_search(True)
        self.models.connect("notify::selected", self.model_selected)
        top.append(self.models)
        self.pid_select = Gtk.DropDown.new_from_strings([f"PID 설정 {i}" for i in range(1, 17)])
        self.pid_select.connect("notify::selected", self.pid_selected)
        top.append(self.pid_select)
        self.file_label = Gtk.Label(xalign=0, hexpand=True, ellipsize=2, css_classes=["pr-file"])
        top.append(self.file_label)
        self.import_button = _button("GX3에서 표 가져오기", self.import_table)
        top.append(self.import_button)
        top.append(_button("열기", self.open_file))
        top.append(_button("저장", self.save))
        top.append(_button("다른 이름으로 저장", self.save_as))
        main = Gtk.Box(spacing=8, vexpand=True)
        outer.append(main)
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, width_request=252, css_classes=["pr-pane"])
        main.append(left)
        left.append(_label("설정 항목 목록", "pr-bar"))
        self.find = Gtk.SearchEntry(placeholder_text="항목명, 설명, 번호 검색", margin_start=6, margin_end=6, margin_top=6, margin_bottom=6)
        self.find.connect("search-changed", self.search)
        left.append(self.find)
        self.tree = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_bottom=6)
        self.tree_scroll = Gtk.ScrolledWindow(child=self.tree, vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        left.append(self.tree_scroll)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        main.append(right)
        pane = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["pr-pane"], vexpand=True)
        right.append(pane)
        self.heading = _label("", "pr-bar")
        pane.append(self.heading)
        self.sheet = Gtk.ScrolledWindow(vexpand=True, hexpand=True, css_classes=["pr-scroll"])
        self.header = Gtk.ScrolledWindow(hadjustment=self.sheet.get_hadjustment(), hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vscrollbar_policy=Gtk.PolicyType.NEVER)
        pane.append(self.header)
        pane.append(self.sheet)
        info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["pr-pane"])
        right.append(info)
        self.caption = Gtk.Label(xalign=0, ellipsize=3, css_classes=["pr-bar"])
        info.append(self.caption)
        self.explanation = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True, margin_start=9, margin_end=9, margin_top=6, margin_bottom=6)
        details = Gtk.Box(spacing=6)
        info.append(details)
        details.append(Gtk.ScrolledWindow(child=self.explanation, height_request=83, hscrollbar_policy=Gtk.PolicyType.NEVER, hexpand=True))
        self.monitor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5, valign=Gtk.Align.CENTER, margin_end=10)
        details.append(self.monitor)
        self.reading = Gtk.Label(selectable=True, css_classes=["pr-strong"])
        self.monitor.append(self.reading)
        self.watch_button = _button("모니터에 추가", self.monitor_selected)
        self.monitor.append(self.watch_button)
        actions = Gtk.Box(spacing=8)
        outer.append(actions)
        actions.append(_button("검사", self.check))
        actions.append(_button("기본값 복원", self.restore))
        self.status = Gtk.Label(hexpand=True, xalign=0, wrap=True, css_classes=["pr-message"], selectable=True)
        actions.append(self.status)
        apply = _button("적용", self.apply_draft)
        apply.add_css_class("suggested-action")
        actions.append(apply)
        actions.append(_button("닫기", lambda button: self.close()))
        self.message("설치본 기본값입니다. 적용과 저장은 로컬 작업에만 반영됩니다.")
        self.build_tree()
        self.render()

    @property
    def modified(self):
        return self.data.modified

    def message(self, text):
        self.status.set_text(text)

    def model_selected(self, widget, spec):
        self.target = self.targets[widget.get_selected()]
        self.find.set_text("")
        if self.target == "FX5UCPU":
            self.page, self.group, self.selection = POSITION, 1, "1205"
        else:
            self.page = self.target
            self.group = next(iter(self.data.servo[self.target]["groups"]))
            self.selection = None
        self.build_tree()
        self.render()
        self.message("설정표를 전환했습니다. 실물 모델과 단위를 확인하세요.  ·  미전송")

    def pid_selected(self, widget, spec):
        self.pid_number = widget.get_selected() + 1
        self.selection = None
        self.build_tree()
        self.render()

    def sections(self):
        if self.target != "FX5UCPU":
            yield self.target, [(self.target, key, f"{key}   {title}") for key, title in self.data.servo[self.target]["groups"].items()]
            return
        for section, names in _SECTIONS:
            links = []
            for page in names:
                unit = self.data.cpu[page]
                groups = dict.fromkeys(field["group"] for field in unit["fields"].values())
                for group in groups:
                    title = next(name for num, name in unit["groups"].values() if num == group)
                    if page == "PID":
                        title = ("PID  ·  기본 설정", "PID  ·  응용 설정")[group - 1]
                    elif page != "0" and (len(groups) == 1 or group == 1 and page not in ("HighSpeedIO", "AnalogInput", "AnalogOutput")):
                        title = _TITLES[page]
                    elif page not in ("0", "HighSpeedIO", POSITION):
                        title = f"{_TITLES[page]}  ·  {title}"
                    links.append((page, group, title))
            yield section, links

    def group_for(self, page, key):
        return key[:2] if page in self.data.servo else self.data.cpu[page]["fields"][key]["group"]

    def build_tree(self):
        self.links = {}
        self.tree = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, margin_bottom=6)
        self.tree_scroll.set_child(self.tree)
        query = _search_text(self.find.get_text())
        for section, items in self.sections():
            children = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            for page, group, title in items:
                hits = []
                if query:
                    for key, field in self.data.pages[page]["fields"].items():
                        if self.group_for(page, key) != group or field["type"] == "Title":
                            continue
                        if page == "PID" and field["loop"] != self.pid_number:
                            continue
                        detail = field["symbol"] if page in self.data.servo else field["help"]
                        if "gain" in field["name"].lower() and page == "PID":
                            detail += " pid gain pid 게인"
                        if "속도" in _term(field) and "제한" in _term(field):
                            detail += " 속도제한 제한속도"
                        if query in _search_text(" ".join((key, field["name"], detail, _term(field), title))):
                            hits.append(key)
                    if not hits:
                        continue
                label = title + (f"  ({len(hits)})" if hits else "")
                button = Gtk.Button(css_classes=["pr-link"])
                content = Gtk.Box(spacing=6)
                content.append(Gtk.Label(css_classes=["pr-indicator"]))
                content.append(Gtk.Label(label=label, xalign=0, ellipsize=3, max_width_chars=26))
                button.set_child(content)
                button.set_tooltip_text(label)
                button.connect("clicked", self.navigate, page, group, hits)
                self.links[page, group] = (button, hits)
                children.append(button)
            if children.get_first_child():
                heading = Gtk.Expander(label=section, child=children, expanded=bool(query) or (self.page, self.group) in [(p, g) for p, g, title in items])
                self.tree.append(heading)
        if not self.links:
            self.tree.append(Gtk.Label(label="일치하는 항목이 없습니다.", margin_top=10))
        self.mark_tree()

    def mark_tree(self):
        changed = {(p, self.group_for(p, k)) for p, k in self.data.changes}
        invalid = {(p, self.group_for(p, k)) for p, k in self.errors}
        for loc, (button, hits) in self.links.items():
            styles = ["pr-link"]
            if loc == (self.page, self.group):
                styles.append("current")
            symbol = button.get_child().get_first_child()
            symbol.set_text("×" if loc in invalid else "✓")
            symbol.set_visible(loc in invalid or loc in changed)
            if loc in invalid:
                styles.append("invalid")
            elif loc in changed:
                styles.append("altered")
            button.set_css_classes(styles)

    def search(self, entry):
        self.build_tree()
        if entry.get_text().strip() and self.links:
            page, group = next(iter(self.links))
            button, hits = self.links[page, group]
            self.navigate(button, page, group, hits)
        elif not entry.get_text().strip():
            self.render()

    def navigate(self, button, page, group, hits):
        self.page, self.group = page, group
        self.selection = hits[0] if hits else None
        self.render()

    def render(self):
        self.controls = {}
        self.fields = self.data.pages[self.page]["fields"]
        self.grid = Gtk.Grid(row_spacing=1, column_spacing=1, valign=Gtk.Align.START, css_classes=["pr-grid"])
        self.head_grid = Gtk.Grid(row_spacing=1, column_spacing=1, css_classes=["pr-grid"])
        self.header.set_child(self.head_grid)
        self.sheet.set_child(self.grid)
        self.pid_select.set_visible(self.page == "PID")
        self.sheet.get_vadjustment().set_value(0)
        self.sheet.get_hadjustment().set_value(0)
        self.is_servo = self.page in self.data.servo
        self.usage = self.data.assignments(self.group) if self.page == "HighSpeedIO" and self.group in (3, 4) else {}
        rows = [(key, field) for key, field in self.fields.items() if self.group_for(self.page, key) == self.group]
        if self.page == "PID":
            rows = [(key, f) for key, f in rows if f["loop"] == self.pid_number]
        if self.is_servo:
            category = self.data.servo[self.page]["groups"][self.group]
            self.heading.set_text(f"서보 파라미터     /     {self.page}     /     {self.group}  {category}")
            self.servo_grid(rows)
        else:
            category = next(name for num, name in self.data.cpu[self.page]["groups"].values() if num == self.group)
            self.heading.set_text(f"설정 항목     /     {_TITLES[self.page]}     /     {category}")
            if self.page == POSITION and self.group > 1 or self.page == "HighSpeedIO12001" and self.group in (2, 3):
                self.table_grid(rows)
            else:
                self.channel_grid(rows)
        editable = [field for key, field in rows if not field["locked"]]
        self.import_button.set_visible(bool(editable) and all("id" in field and field["type"] != "Device" for field in editable))
        self.update_state()
        self.mark_tree()
        self.dirty()
        if self.selection not in self.controls:
            self.selection = next(iter(self.controls))
        self.explain(self.selection)
        self.grid.add_tick_callback(self.scroll_selection)

    def scroll_selection(self, grid, clock):
        if self.grid is not grid:
            return False
        if not grid.get_height():
            return True
        widget = self.controls[self.selection][0]
        rect = widget.get_allocation()
        self.sheet.get_vadjustment().clamp_page(rect.y, rect.y + rect.height)
        self.sheet.get_hadjustment().clamp_page(rect.x, rect.x + rect.width)
        return False

    def headers(self, titles):
        self.columns = []
        for col, title in enumerate(titles):
            label = Gtk.Label(label=title, css_classes=["pr-head"], ellipsize=3, max_width_chars=20)
            label.set_tooltip_text(title)
            label.set_hexpand(not self.is_servo or col == 2)
            self.head_grid.attach(label, col, 0, 1, 1)
            group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
            group.add_widget(label)
            self.columns.append(group)

    def servo_grid(self, rows):
        self.headers(["번호", "기호", "항목", "설정값", "초기값", "단위", "설정 범위"])
        for row, (key, field) in enumerate(rows, 1):
            self.item(key, key, 0, row)
            self.item(field["symbol"], key, 1, row)
            self.item(field["name"], key, 2, row)
            self.cell(key, 3, row)
            self.item(field["initial"], key, 4, row)
            self.item(field["unit"], key, 5, row)
            self.item(_limits(field), key, 6, row)

    def table_grid(self, rows):
        columns = max(f["column"] for k, f in rows)
        self.headers([f["name"] for k, f in rows if f["column"]][:columns])
        row = 0
        for key, field in rows:
            if field["column"] == 0:
                self.item(field["name"], key, 0, row)
                self.cell(key, 1, row)
                row += 1
        for key, field in rows:
            column = field["column"]
            if not column:
                continue
            if column == 1:
                row += 1
            self.cell(key, column - 1, row)

    def channel_grid(self, rows):
        columns = max(f["column"] for k, f in rows)
        prefix = "축 " if self.page == POSITION else "CH "
        labels = [prefix + str(i + 1) for i in range(columns)] if columns > 1 else ["설정"]
        if self.page == "PID":
            labels = ["설정값", "디바이스 간접 지정"]
        if columns == 16:
            prefix = "Y" if self.page == "HighSpeedIO" and self.group == 4 else "X"
            labels = [f"{prefix}{pin:o}" for pin in range(columns)]
        self.headers(["항목"] + labels)
        row = 0
        previous = 0
        for key, field in rows:
            index = field["column"]
            if field["type"] == "Title":
                row += 1
                self.grid.attach(_label(field["name"], "pr-subtitle"), 0, row, columns + 1, 1)
                previous = 0
                continue
            if self.page == "PID" and index == 1 and field["node"].split(".")[1] in _PID_GROUPS:
                row += 1
                self.grid.attach(_label(_PID_GROUPS[field["node"].split(".")[1]], "pr-subtitle"), 0, row, columns + 1, 1)
            if index <= previous or not previous:
                row += 1
                self.item(field["name"], key, 0, row)
            previous = index
            self.cell(key, max(1, index), row)

    def item(self, name, key, col, row):
        label = Gtk.Label(label=name, xalign=0, ellipsize=3, css_classes=["pr-item"])
        if self.is_servo:
            label.set_width_chars((5, 8, 30, 0, 9, 8, 17)[col])
            label.set_hexpand(col == 2)
        else:
            label.set_width_chars(24)
            label.set_hexpand(True)
        label.set_tooltip_text(name)
        self.capture(label, key)
        self.columns[col].add_widget(label)
        self.grid.attach(label, col, row, 1, 1)

    def capture(self, widget, key):
        gesture = Gtk.GestureClick()
        gesture.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        gesture.connect("pressed", lambda *args: self.explain(key))
        widget.add_controller(gesture)

    def cell(self, key, column, row):
        field = self.fields[key]
        value = self.usage[key] if key in self.usage else self.data.value(self.page, key)
        box = Gtk.Box(spacing=2, hexpand=not self.is_servo, css_classes=["pr-cell"])
        self.columns[column].add_widget(box)
        self.grid.attach(box, column, row, 1, 1)
        if field["type"].endswith("Link"):
            if self.page == "HighSpeedIO":
                widget = _button("상세 설정  ›", lambda b: self.link("HighSpeedIO" + key))
            else:
                widget = _label("별도 편집기 미지원", "pr-read")
        elif field["locked"]:
            widget = _label(field["choices"][value] if field["type"].startswith("Combo") else value, "pr-read")
        elif field["type"].startswith("Combo"):
            options = field["choices"]
            widget = Gtk.DropDown.new_from_strings(list(options.values()))
            widget.set_factory(self.factory)
            widget.set_selected(list(options).index(value))
            widget.connect("notify::selected", self.pick, key)
        else:
            widget = Gtk.Entry(text=value, width_chars=9, max_width_chars=13, has_frame=False)
            widget.connect("changed", self.type_value, key)
        widget.set_hexpand(True)
        box.append(widget)
        suffix = Gtk.Label(css_classes=["pr-suffix"])
        box.append(suffix)
        self.controls[key] = (box, widget, suffix)
        self.capture(box, key)
        focus = Gtk.EventControllerFocus()
        focus.connect("enter", lambda controller: self.explain(key))
        widget.add_controller(focus)

    def link(self, page):
        self.find.set_text("")
        self.page, self.group, self.selection = page, 1, None
        self.build_tree()
        self.render()

    def type_value(self, entry, key):
        self.data.change(self.page, key, entry.get_text())
        self.edited(key, False)

    def pick(self, dropdown, prop, key):
        value = list(self.fields[key]["choices"])[dropdown.get_selected()]
        self.data.change(self.page, key, value)
        self.edited(key, True)

    def edited(self, key, update):
        old = self.errors
        if old:
            self.errors = self.data.problems()
        if update:
            self.update_state()
        else:
            self.paint(key)
            for page, other in old.keys() | self.errors.keys():
                if page == self.page and other in self.controls and other != key:
                    self.paint(other)
        self.message(f"검사 오류 {len(self.errors)}개  ·  빨간 항목을 확인하세요." if self.errors else "로컬 편집 중  ·  변경하려는 항목의 단위와 적용 조건을 확인하세요.")
        self.explain(key)
        self.dirty()
        self.mark_tree()

    def update_state(self):
        self.disabled, self.units = self.data.state(self.page)
        for key in self.controls:
            self.paint(key)

    def paint(self, key):
        field = self.data.field(self.page, key)
        box, widget, suffix = self.controls[key]
        enabled = key not in self.disabled and (not field["locked"] or self.page == "HighSpeedIO" and field["type"] == "OpenLink")
        widget.set_sensitive(enabled)
        classes = ["pr-cell"]
        if not enabled:
            classes.append("inactive")
        if key in self.usage and field["type"] == "String":
            classes.append("overlap" if self.usage[key] == "!" else "occupied")
        value = self.usage[key] if key in self.usage else self.data.value(self.page, key)
        if (self.page, key) in self.data.changes:
            classes.append("custom")
        if (self.page, key) in self.data.changes or "conditional" in field:
            try:
                check_value(field, value)
            except ValueError:
                classes.append("invalid")
        if (self.page, key) in self.errors and "invalid" not in classes:
            classes.append("invalid")
        if key == self.selection:
            classes.append("chosen")
        if self.find.get_text().strip() and (self.page, self.group) in self.links and key in self.links[self.page, self.group][1]:
            classes.append("match")
        box.set_css_classes(classes)
        if self.page == POSITION and key in ("1109", "1110"):
            value = self.data.output(int(key) - 1109)
            widget.handler_block_by_func(self.pick)
            widget.set_selected(list(field["choices"]).index(value))
            widget.handler_unblock_by_func(self.pick)
        if field["type"].startswith("Combo"):
            box.set_tooltip_text(field["choices"][value])
        unit = self.units[key] if key in self.units else field["unit"]
        suffix.set_visible(bool(unit) and not self.is_servo)
        suffix.set_text(unit)

    def explain(self, key):
        if self.selection in self.controls:
            self.controls[self.selection][0].remove_css_class("chosen")
        self.selection = key
        self.controls[key][0].add_css_class("chosen")
        field = self.data.field(self.page, key)
        term = _term(field)
        title = f"{key}  ·  {field['symbol']}" if self.is_servo else _TITLES[self.page]
        if self.page == POSITION and self.group == 1:
            title += f"  ·  축 {field['column']}"
        if self.page == "HighSpeedIO" and self.group > 2:
            pin = "X" if self.group == 3 else "Y"
            title += f"  ·  {pin}{field['column'] - 1:o}"
        if self.page == "PID":
            title += f"  ·  설정 {self.pid_number}"
        self.caption.set_text("설명     /     " + title + "     /     " + field["name"] + ("   ·   " + term if term else ""))
        unit = self.units[key] if key in self.units else field["unit"]
        initial = field["initial"]
        if field["type"].startswith("Combo"):
            initial = field["choices"][initial]
        lines = []
        if (self.page, key) in self.errors:
            lines.append("입력 오류  ·  " + self.errors[self.page, key])
        elif (self.page, key) in self.data.changes or "conditional" in field:
            try:
                check_value(field, self.data.value(self.page, key))
            except ValueError as error:
                lines.append(f"입력 오류  ·  {error}")
        if key in self.disabled:
            control = self.fields[self.disabled[key]]
            if self.is_servo:
                mode = control["choices"][self.data.value(self.page, self.disabled[key])]
                lines.append(f"{self.disabled[key]}  ·  {control['name']}  ·  {mode}에서 직접 편집할 수 없습니다.")
            else:
                lines.append(f"현재 {control['name']} 설정에서 사용할 수 없습니다.")
        if self.is_servo:
            lines.append(f"{self.page}   ·   {field['name']}   ·   {field['symbol']}")
            if field["caution"]:
                lines.append("운전 상태에 영향을 줄 수 있는 설정입니다. 앰프 매뉴얼에서 적용 조건을 확인하세요.")
            current = self.data.value(self.page, key).upper()
            for name, choices in field["details"]:
                for pattern, text in choices.items():
                    if len(pattern) == len(current) and all(a == "@" or a == b for a, b in zip(pattern, current)):
                        lines.append(f"{name}  ·  {text}")
                        break
        elif self.page == "HighSpeedIO" and self.group in (3, 4):
            lines.append("● 설정된 단자    ◇ 동작 조건에 따라 사용하는 단자    ! 중복된 출력")
            lines.append("오프라인 설정표의 할당입니다. 실제 단자 상태는 모니터에서 확인하세요.")
        else:
            lines.append(field["help"].replace("{0}", unit).replace("\r\n", "\n"))
        limits = _limits(field)
        if limits:
            lines.append("설정 범위    " + limits + " " + unit)
        if self.page == "PID":
            lines.append("FX5U 버전 1.280 이상  ·  GX Works3 1.090U 이상  ·  FX5 응용 매뉴얼 36.6절")
        if self.page != "HighSpeedIO" or self.group < 3:
            lines.append("초기값    " + (initial + " " + unit if initial else "미지정"))
        try:
            self.address = self.data.watch(self.page, key)
        except ValueError as error:
            self.address = None
            if not any(str(error) in line for line in lines):
                lines.append(f"주소 오류  ·  {error}")
        self.show_values(self.values)
        self.explanation.set_text("\n".join(lines))
        self.explanation.get_parent().get_vadjustment().set_value(0)

    def show_values(self, values):
        self.values = values
        self.monitor.set_visible(bool(self.address))
        if self.address:
            value = str(values[self.address]) if self.address in values else "—"
            self.reading.set_text(f"CPU 원시값    {value}")
            self.watch_button.set_label(f"＋  {self.address}  모니터")
            self.watch_button.set_sensitive(self.address not in values)

    def monitor_selected(self, button):
        try:
            self.add_watch(self.address)
            self.message(f"{self.address} 주소를 모니터 목록에 추가했습니다. 조회는 메인 창에서 시작합니다.")
        except ValueError as error:
            self.message(f"모니터 추가 오류  ·  {error}")

    def dirty(self):
        name = self.file.get_basename() if self.file else "새 파라미터"
        changed = len(self.data.changes)
        state = "  ·  미적용" if self.data.applied != self.data.changes else ""
        self.file_label.set_text(f"{name}{' *' if self.data.modified else ''}    ·    변경 {changed}개{state}    ·    로컬 편집 / 미전송")

    def show_key(self, page, key):
        self.target = "FX5UCPU" if page in self.data.cpu else page
        self.models.handler_block_by_func(self.model_selected)
        self.models.set_selected(self.targets.index(self.target))
        self.models.handler_unblock_by_func(self.model_selected)
        self.find.set_text("")
        self.page, self.group, self.selection = page, self.group_for(page, key), key
        if page == "PID":
            self.pid_number = self.data.cpu[page]["fields"][key]["loop"]
            self.pid_select.handler_block_by_func(self.pid_selected)
            self.pid_select.set_selected(self.pid_number - 1)
            self.pid_select.handler_unblock_by_func(self.pid_selected)
        self.build_tree()
        self.render()

    def check(self, button):
        self.errors = self.data.problems()
        if self.errors:
            page, key = next(iter(self.errors))
            self.show_key(page, key)
            self.message(f"오류 {len(self.errors)}개  ·  {self.fields[key]['name']}  ·  {self.errors[page, key]}")
            return False
        self.message("입력값 검사 통과  ·  설비 적합성과 전체 구성의 일치 여부는 별도로 확인하세요.")
        return True

    def apply_draft(self, button):
        if self.check(button):
            self.data.applied = self.data.changes.copy()
            self.dirty()
            self.message("로컬 작업에 적용했습니다. 보관하려면 저장하세요. PLC와 앰프에는 전송하지 않습니다.")

    def confirm(self, title, proceed):
        dialog = Gtk.AlertDialog(message=title, buttons=["취소", "계속"], cancel_button=0, default_button=0)

        def chosen(dialog, result):
            if dialog.choose_finish(result) == 1:
                proceed()

        dialog.choose(self, None, chosen)

    def restore(self, button):
        def reset():
            for key in self.controls:
                self.data.changes.pop((self.page, key), None)
            self.errors = self.data.problems()
            self.render()
            self.message("현재 설정표를 초기값으로 복원했습니다.")
        self.confirm("현재 설정표 전체를 초기값으로 복원할까요?", reset)

    def import_table(self, button):
        def choose():
            Gtk.FileDialog(title="현재 설정표를 읽을 FX5U GX3 프로젝트").open(self, None, self.imported)

        if any((self.page, key) in self.data.changes for key in self.controls):
            self.confirm("현재 설정표의 편집값을 GX3에서 가져온 값으로 바꿀까요?", choose)
        else:
            choose()

    def imported(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            if not file.get_basename().lower().endswith(".gx3"):
                raise ValueError("FX5U .gx3 파일을 선택하세요.")
            count = self.data.import_table(file.load_contents(None)[1], self.page, self.controls)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.message(f"가져오기 오류  ·  {error}")
            return
        except ValueError as error:
            self.message(f"가져오기 오류  ·  {error}")
            return
        self.errors = {}
        self.render()
        self.message(f"{file.get_basename()}  ·  현재 표의 편집 항목 {count}개를 가져왔습니다.  ·  원본 유지")

    def open_file(self, button):
        def choose():
            Gtk.FileDialog(title="GX Monitor 파라미터 열기").open(self, None, self.opened)

        if self.modified:
            self.confirm("저장하지 않은 파라미터 변경을 버리고 다른 파일을 열까요?", choose)
        else:
            choose()

    def opened(self, dialog, result):
        try:
            file = dialog.open_finish(result)
            _, data, etag = file.load_contents(None)
            self.data.load(data)
        except GLib.Error as error:
            if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                self.message(f"열기 오류  ·  {error}")
            return
        except ValueError as error:
            self.message(f"파라미터 파일 오류  ·  {error}")
            return
        self.file, self.etag = file, etag
        self.errors = {}
        if self.data.changes:
            self.show_key(*next(iter(self.data.changes)))
        else:
            self.show_key(POSITION, "1205")
        self.message("로컬 파라미터 파일을 열었습니다. PLC와 앰프는 변경되지 않았습니다.")

    def write(self, file):
        if not file.get_basename().lower().endswith(".gxparam"):
            raise ValueError("로컬 파라미터 파일의 확장자는 .gxparam입니다.")
        etag = self.etag if self.file and file.equal(self.file) else None
        _, self.etag = file.replace_contents(self.data.encode(), etag, False, Gio.FileCreateFlags.PRIVATE, None)
        self.file = file
        self.data.saved = self.data.changes.copy()
        self.data.applied = self.data.changes.copy()
        self.dirty()
        self.message("파라미터 파일을 저장했습니다.  ·  로컬 전용 / 미전송")

    def save(self, button):
        if not self.file:
            self.save_as(button)
            return
        if not self.check(button):
            return
        try:
            self.write(self.file)
        except (GLib.Error, ValueError) as error:
            self.message(f"저장 오류  ·  {error}")

    def save_as(self, button):
        if not self.check(button):
            return

        def selected(dialog, result):
            try:
                self.write(dialog.save_finish(result))
            except GLib.Error as error:
                if not error.matches(Gtk.dialog_error_quark(), Gtk.DialogError.DISMISSED):
                    self.message(f"저장 오류  ·  {error}")
            except ValueError as error:
                self.message(f"저장 오류  ·  {error}")

        Gtk.FileDialog(title="GX Monitor 파라미터 저장", initial_name="FX5U.gxparam").save(self, None, selected)
